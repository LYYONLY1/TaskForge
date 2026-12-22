"""Offline reporting. Aggregates always come from validated per-round evidence."""

from base64 import b64encode
from collections import Counter, defaultdict
from hashlib import sha256
from html import escape
import json
from math import ceil
from pathlib import Path

from .bench import atomic, encode, inspect_rows, read_results
from .bench_cases import GROUPS


def rates(rows):
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["id"]].append(row["passed"])
    passed = sum(row["passed"] for row in rows)
    stable = sum(all(g) for g in grouped.values())
    mixed = sum(any(g) and not all(g) for g in grouped.values())
    return dict(trials=len(rows), passed=passed, pass_pct=round(100 * passed / len(rows), 2),
                cases=len(grouped), stable=stable, stable_pct=round(100 * stable / len(grouped), 2),
                mixed=mixed, always_failed=len(grouped) - mixed - stable)


def summary(meta, rows):
    inspect_rows(meta, rows)
    spec = meta["contract"]
    errors = Counter(k for r in rows for k in r["errors"])
    observed = Counter(k for r in rows for k in r["checks"])
    elapsed = sorted(row["elapsed_ms"] for row in rows)
    usage = [tokens for r in rows for tokens in r["usage"]]
    by_case = defaultdict(list)
    for row in rows:
        by_case[row["id"]].append(row)
    counts = rates(rows)
    local_steps = [t for r in rows for t in r["trace"] if t.get("origin") == "local"]
    corrected = sum(t.get("proposed") != t["tool"] for t in local_steps)
    expected = {c["id"]: set(c["goals"]) for c in spec["cases"]}
    plans = [r for r in rows if "proposals" in r]
    raw_match = sum({goal for p in r["proposals"] if not p["negative"] for goal in p["raw"]}
                    == expected[r["id"]] for r in plans)
    return dict(**counts, model=spec["model"], repeats=spec["repeats"], contract=meta["digest"],
                runtime=meta["runtime"], failed=len(rows) - counts["passed"],
                distinct_questions=len({c["question"] for c in spec["cases"]}),
                local_steps=len(local_steps), corrected=corrected, plans=len(plans), raw_matches=raw_match,
                live_samples=sum(bool(r["usage"]) for r in rows),
                calls=sum(row["calls"] for row in rows), returned=len(usage),
                input_tokens=sum(a or 0 for a, _ in usage), output_tokens=sum(b or 0 for _, b in usage),
                elapsed_p50_ms=elapsed[ceil(len(rows) * .50) - 1], elapsed_p95_ms=elapsed[ceil(len(rows) * .95) - 1],
                checks={name: dict(checked=n, passed=n - errors[name]) for name, n in sorted(observed.items())},
                errors=dict(errors), failed_cases=sorted(k for k, g in by_case.items() if not all(r["passed"] for r in g)),
                groups={k: rates([r for r in rows if r["suite"] == k]) for k in GROUPS if any(
                    r["suite"] == k for r in rows)})


def compare(old, new):
    base, history = old
    current, rows = new
    before, after = summary(base, history), summary(current, rows)
    if base["digest"] != current["digest"]:
        raise ValueError("模型、轮次、场景、输入或判分规则不一致，拒绝比较。")
    for key in ("python", "packages"):
        if base[key] != current[key]:
            raise ValueError("运行环境不一致，拒绝比较。")
    previous = {(row["id"], row["repeat"]): row for row in history}
    improved, regressed = [], []
    for row in rows:
        key = (row["id"], row["repeat"])
        if previous[key]["passed"] != row["passed"]:
            (improved if row["passed"] else regressed).append(list(key))
    return dict(old_runtime=base["runtime"], new_runtime=current["runtime"],
                pass_delta=round(after["pass_pct"] - before["pass_pct"], 2),
                stable_delta=round(after["stable_pct"] - before["stable_pct"], 2),
                improved=sorted(improved), regressed=sorted(regressed))


def markdown(s, rows, delta):
    decisions = []
    if s["local_steps"]:
        decisions.append(f"短任务记录 {s['local_steps']} 次模型决策，执行前显式规则纠正 {s['corrected']} 次。")
    if s["plans"]:
        decisions.append(f"长任务排除否定分句后原始建议集合命中 {s['raw_matches']}/{s['plans']}。")
    lines = ["# TaskForge 统一评测", "",
             f"模型 {s['model']}。{s['cases']} 个场景，{s['distinct_questions']} 种文本，"
             f"每个场景 {s['repeats']} 轮。收到模型响应的样本 {s['live_samples']}/{s['trials']}。",
             "", "| 组别 | 样本通过 | 样本通过率 | 每轮均通过 | 稳定通过率 | 部分通过 | 全部失败 |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    for name, info in [*s["groups"].items(), ("total", s)]:
        lines.append(f"| {GROUPS.get(name, '合计')} | {info['passed']}/{info['trials']} | {info['pass_pct']}% | "
                     f"{info['stable']}/{info['cases']} | {info['stable_pct']}% | {info['mixed']} | {info['always_failed']} |")
    lines += ["", f"记录 {s['calls']} 次模型请求，收到 {s['returned']} 个响应。"
              f"输入 {s['input_tokens']:,}、输出 {s['output_tokens']:,} Token。"
              f"单个场景用时 P50 为 {s['elapsed_p50_ms']} ms，P95 为 {s['elapsed_p95_ms']} ms。",
              "", "样本通过要求本场景全部预期成立。预期阻塞、拒绝、预算停止时，正确停止可算通过。"
              "同一模型进程复用，任务目录和跨任务库隔离。部分前置任务和复用阶段使用显式目标或脚本。"
              "多次重复只检验固定样本。", "",
              "".join(decisions) + "上述决策与最终系统通过率分别统计。", "", "## 断言覆盖", "",
              "分母是实际执行该断言的样本数。提前结束的场景不会计入后续断言。", "",
              "| 断言 | 通过 / 执行 |", "|---|---:|"]
    lines += [f"| `{key}` | {v['passed']}/{v['checked']} |" for key, v in s["checks"].items()]
    lines += ["", "## 失败定位", ""]
    for row in rows:
        if not row["passed"]:
            lines.append(f"- [第 {row['repeat']} 轮 · {row['id']}](report.html#{row['id']})　"
                         f"{', '.join(row['errors'])}")
    if not s["failed"]:
        lines.append("本轮未记录失败。")
    if delta is not None:
        lines += ["", "## 同一契约下的配对差异", "",
                  f"样本通过率变化 {delta['pass_delta']:+} 个百分点，稳定通过率变化 {delta['stable_delta']:+} 个百分点。"
                  f"改善 {len(delta['improved'])} 个样本，退化 {len(delta['regressed'])} 个样本。",
                  "", "[配对记录](comparison.json)"]
    lines += ["", "[可筛选报告](report.html) · [场景定义](manifest.json) · [逐次证据](samples.jsonl) · [完整统计](summary.json)",
              "", f"评测契约 `{s['contract']}`。"]
    return "\n".join(lines) + "\n"


STYLE = """
*{box-sizing:border-box}body{margin:0;color:#203331;background:#f3f6f4;font:15px/1.6 "Segoe UI","Microsoft YaHei",sans-serif}
main{max-width:1120px;margin:auto;padding:32px 24px 60px}header,.line,summary,.bar,.filters{display:flex;align-items:center;gap:14px}
header{justify-content:space-between;margin:0 0 24px}header b{font-size:18px}a{color:#155c58}small,footer,.muted{color:#607475}
.hero{padding:26px 30px;background:#103e39;border-radius:18px;color:white}.hero small{color:#aed4c9;letter-spacing:1px}
h1{font-size:26px;margin:4px 0 20px}.metrics{display:grid;grid-template-columns:repeat(4,1fr);gap:18px;border-top:1px solid #ffffff38;padding-top:15px}
.metrics b{display:block;font:600 26px/1.6 Consolas,monospace}.metrics span{color:#cae7e1}
.cover{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin:18px 0 26px}
.group,details{background:white;border:1px solid #d9e3dd;border-radius:12px}.group{padding:14px 18px;text-align:left;color:inherit;font:inherit}
.group:hover,summary:hover{background:#edf7f3}.line{justify-content:space-between}.bar{gap:0;background:#e6eceb;height:6px;border-radius:6px;margin:10px 0}
.bar>div{height:100%;background:#1b8875;border-radius:6px}h2{font-size:19px;margin-bottom:6px}
.filters{position:sticky;top:0;background:#f3f6f4;flex-wrap:wrap;padding:12px 0}
select,input{font:inherit;border-radius:8px;border:1px solid #b9cac3;padding:8px 12px;background:white;max-width:100%;color:inherit}
input{flex:1;min-width:160px}button,summary{cursor:pointer}summary{list-style:none;padding:15px 18px;border-radius:11px}
summary::-webkit-details-marker{display:none}summary b{flex:1;overflow-wrap:anywhere}summary:after{content:"＋"}details[open] summary:after{content:"−"}
details{margin-bottom:9px;scroll-margin-top:110px}.tag,.badge{font-size:13px;border-radius:7px;padding:4px 8px;background:#dff4ed;color:#106954}
.bad{color:#962e22;background:#ffede8}.body{border-top:1px solid #dfebe5;padding:14px 20px}
code,pre{font:13px/1.6 Consolas,monospace;white-space:pre-wrap;overflow-wrap:anywhere}
pre{max-height:340px;overflow:auto;background:#f2f6f4;border-radius:8px;padding:12px}
footer{margin-top:22px}article+article{border-top:1px solid #d9e3dd;padding-top:12px;margin-top:16px}
@media(max-width:740px){main{padding:15px}.metrics,.cover{grid-template-columns:1fr 1fr}.filters{position:static;gap:5px}summary{flex-wrap:wrap;gap:6px}summary b{flex-basis:100%}header{flex-wrap:wrap}.hero{padding:18px}.metrics b{font-size:20px}}
"""
SCRIPT = """
const byId=id=>document.getElementById(id),items=[...document.querySelectorAll('details[data-query]')];
function applyFilters(){
 let count=0;
 for(const x of items){
   x.hidden=!!((byId('group').value&&x.dataset.group!==byId('group').value)||
    (byId('state').value&&x.dataset.state!==byId('state').value)||
    !x.dataset.query.toLowerCase().includes(byId('q').value.trim().toLowerCase()));
   if(!x.hidden) count++;
 }
 byId('count').textContent=count+' 个场景';
}
for(const k of ['group','state','q']) byId(k).addEventListener('input',applyFilters);
document.querySelectorAll('.group').forEach(x=>x.addEventListener('click',()=>{
 byId('group').value=x.dataset.group; byId('state').value=''; byId('q').value='';applyFilters();
 byId('filters').scrollIntoView();
}));
function locate(){const x=byId(location.hash.slice(1));if(x&&x.tagName==='DETAILS'){
 if(x.hidden){for(const k of ['group','state','q'])byId(k).value='';applyFilters();}
 x.open=true;x.scrollIntoView();}}
applyFilters();locate();window.addEventListener('hashchange',locate);
"""


def badge(text, good):
    return f'<span class="badge {"" if good else "bad"}">{escape(text)}</span>'


def show(data):
    return escape(json.dumps(data, ensure_ascii=False, indent=2))


def case_html(case, rows):
    total = len(rows)
    passed = sum(r["passed"] for r in rows)
    state = "stable" if passed == total else "mixed" if passed else "failed"
    details = ""
    for r in sorted(rows, key=lambda x: x["repeat"]):
        error = "" if not r["errors"] else f'<pre class="bad">{show(r["errors"])}</pre>'
        tools = " → ".join(t.get("node", t["tool"]) for t in r["trace"])
        trace = {k: r[k] for k in ("proposals", "events", "trace", "usage", "checks") if k in r}
        corrections = "".join(
            f'<p>模型建议 <code>{escape(t["proposed"])}</code>，显式要求校验后执行 '
            f'<code>{escape(t["tool"])}</code>。</p>'
            for t in r["trace"] if t.get("proposed") and t["proposed"] != t["tool"])
        details += (f'<article>{badge("通过" if r["passed"] else "未通过", r["passed"])}　'
                    f'第 {r["repeat"]:d} 轮 · {r["calls"]:d} 次模型请求 · {r["elapsed_ms"]:d} ms'
                    f'<p><code>{escape(tools)}</code></p>{corrections}{error}'
                    f'<details><summary>工具轨迹、用量与断言</summary><pre>{show(trace)}</pre></details></article>')
    ident = escape(case["id"])
    question = escape(case["question"])
    errors = escape(" ".join(k for r in rows for k in r["errors"]))
    return (f'<details id="{ident}" data-group="{escape(case["suite"])}" data-state="{state}" '
            f'data-query="{ident} {question} {errors}"><summary>{badge(f"{passed}/{total}", passed==total)}'
            f'<b>{question}</b><small>{ident}</small></summary><div class="body">'
            f'<p>期望目标　<code>{escape(" / ".join(case["goals"]))}</code>　场景动作　'
            f'<code>{escape(case["action"])}</code></p>{details}</div></details>')


def html(s, meta, rows, delta=None):
    script_hash = b64encode(sha256(SCRIPT.encode("utf-8")).digest()).decode("ascii")
    cards, options = "", ""
    for key, data in s["groups"].items():
        options += f'<option value="{key}">{GROUPS[key]}</option>'
        cards += (f'<button type="button" class="group" data-group="{key}"><div class="line"><b>{GROUPS[key]}</b>'
                  f'<span>{data["passed"]}/{data["trials"]}</span></div><div class="bar">'
                  f'<div style="width:{data["pass_pct"]}%"></div></div>'
                  f'<small>每轮均通过　{data["stable"]}/{data["cases"]} 个场景</small></button>')
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["id"]].append(row)
    cases = sorted(meta["contract"]["cases"], key=lambda c: c["id"] not in s["failed_cases"])
    items = "".join(case_html(c, grouped[c["id"]]) for c in cases)
    comparison = ""
    if delta is not None:
        changed = sorted({k for k, _ in delta["improved"] + delta["regressed"]})
        links = "、".join(f'<a href="#{escape(k)}">{escape(k)}</a>' for k in changed)
        comparison = (f'<p>对比基线　改善 <b>{len(delta["improved"])}</b> 次，退化 '
                      f'<b>{len(delta["regressed"])}</b> 次　{links}</p>')
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; base-uri 'none'; style-src 'unsafe-inline'; script-src 'sha256-{script_hash}'">
    <title>TaskForge · 评测报告</title><style>{STYLE}</style><main>
    <header><b>TaskForge　/　评测报告</b><small>{escape(s['model'])}　·　每场景 {s['repeats']} 轮</small></header>
    <section class="hero"><small>本地模型　/　隔离执行</small><h1>任务完成与重复稳定性</h1><div class="metrics">
    <div>样本通过率<b>{s['pass_pct']}%</b><span>{s['passed']} / {s['trials']} 次</span></div>
    <div>稳定通过率<b>{s['stable_pct']}%</b><span>{s['stable']} / {s['cases']} 个场景</span></div>
    <div>失败样本<b>{s['failed']}</b><span>{s['mixed']} 个场景部分通过</span></div>
    <div>模型调用<b>{s['calls']:d}</b><span>P95 耗时 {s['elapsed_p95_ms']:d} ms / 场景</span></div>
    </div></section><div class="cover">{cards}</div>
    {comparison}<h2>逐轮检查</h2><div class="muted">优先列出存在失败的场景。展开可对照预期、实际结果和工具调用。</div>
    <div class="filters" id="filters"><select id="group" aria-label="分组"><option value="">全部分组</option>{options}</select>
    <select id="state" aria-label="通过状态"><option value="">全部状态</option><option value="failed">每轮均失败</option>
    <option value="mixed">部分通过</option><option value="stable">每轮均通过</option></select>
    <input id="q" aria-label="搜索" placeholder="搜索问题、场景 ID 或失败断言"><small id="count"></small></div>
    {items}<footer>本报告含 {s['distinct_questions']} 种问题文本。相同问题可对应不同输入或故障。预期拒绝、阻塞等保护行为也按各自契约判分。
    <br>契约摘要　<code>{s['contract']}</code></footer></main><script>{SCRIPT}</script></html>"""


def publish(folder: Path, baseline=None):
    meta, rows = read_results(folder)
    s = summary(meta, rows)
    delta = compare(read_results(baseline), (meta, rows)) if baseline else None
    atomic(folder / "summary.json", encode(s))
    atomic(folder / "report.md", markdown(s, rows, delta))
    atomic(folder / "report.html", html(s, meta, rows, delta))
    if delta is not None:
        atomic(folder / "comparison.json", encode(delta))
    return {k: v for k, v in s.items() if k not in ("checks", "groups")} | {
        "report": str((folder / "report.html").resolve()), "comparison": delta}
