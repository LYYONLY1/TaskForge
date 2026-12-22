"""Self-contained, read-only trace. No scripts, network resources, raw data or prompts."""

import json
from html import escape

LABELS = {
    "read_file": ("读取文本快照", "大结果独立保存在 SQLite，后续可以按编号回查。"),
    "read_line": ("按行号读取", "只读取已授权文本中的一行。"),
    "search": ("搜索原文", "按关键词作字面匹配，返回完整行。"),
    "get_json": ("读取 JSON 字段", "路径受本次文件中的字段约束。"),
    "count_rows": ("统计匹配记录", "按列等值筛选后计数。"),
    "sum_column": ("列求和", "仅允许在数值列上逐行做十进制求和。"),
    "calculate": ("引用结果计算", "操作数必须来自已保存的数值结果。"),
    "recall": ("按编号回查原文", "核对原始结果摘要，再在完整内容中搜索。"),
    "stop": ("停止取证", "未形成可交付答案。"),
    "lookup": ("单行查询", "精确匹配键，多条记录需要改用其他工具。"),
    "common": ("取多行一致字段", "仅保留所有匹配行中相同且非空的字段。"),
    "sum": ("精确求和", "逐行核对格式，缺失与异常值不计作零。"),
    "sum_grouped": ("核对千分位并求和", "检查分组合法性，使用十进制数重新求和。"),
    "finish": ("申请验收", "检查交付项与已关联表的冲突。通过后仍需审批。"),
    "decision": ("决策未执行", "决策中断、重复或不在当前可用操作中。"),
    "inspect_ci": ("读取测试记录", "校验版本、执行编号、测试名、状态和毫秒数。"),
    "group_ci": ("按版本分组", "同一版本、同一测试的执行才可互相比较。"),
    "find_unstable": ("定位波动", "同一组至少一次通过、一次失败。"),
    "rank_latency": ("耗时排名", "每组取最近秩 P95，最多展示 20 组。"),
    "inspect_csv": ("读取订单", "检查列名和数据行数。后续步骤读取同一份输入快照。"),
    "clean_orders": ("清洗与去重", "以订单号去重，金额统一成整数分。同一订单出现不同金额时会停止。"),
    "quality_check": ("检查质量", "统计剔除原因。本路径无需计算地区销售额。"),
    "sales_summary": ("统计销售额", "用清洗结果按地区累加。金额由 Python 计算。"),
    "draw_chart": ("绘制地区图表", "只传递地区汇总值。图表暂存在检查点，审批后才导出。"),
    "inspect_log": ("读取日志", "检查每一行的时间、级别和消息字段。"),
    "count_levels": ("统计等级", "对所有级别计数，保留 INFO、WARN 和 ERROR。"),
    "group_errors": ("合并同类错误", "仅统计 ERROR，按相同消息分组。"),
    "table_only": ("仅保留表格", "本次输出不含图表。"),
    "append_issues": ("附上异常明细", "从检查点取回排除记录，列出行号和原因，最多 48 条。"),
    "finish_brief": ("生成简报", "保留汇总数字，省略逐行明细。"),
    "check_region": ("复核单个地区", "根据有效订单重新计算该地区金额，与汇总交叉核对。"),
    "reconcile": ("核对分区结果", "核对所有地区订单数与总额。"),
    "excluded_rows": ("提取异常明细", "取回剔除记录，最多列出前 48 条。"),
    "compose_report": ("合并报告", "只合并当前计划所需的输出，等待审批。"),
}
ORIGINS = {"dependency": "流程依赖", "skill": "已审核技能", "demo": "固定演示",
           "local": "本地模型", "codex": "Codex CLI"}
STATES = {"started": "输入已保存", "awaiting_approval": "等待人工确认", "approved": "已批准导出",
          "completed": "完成", "rejected": "已拒绝", "paused": "已暂停", "manual_review": "需人工核查",
          "budget_exhausted": "达到预算", "interrupted": "执行中断", "blocked": "工具阻塞",
          "done": "已完成", "pending": "等待执行", "in_progress": "执行中"}
STYLE = """
*{box-sizing:border-box}body{margin:0;background:#f1f4f1;color:#193630;font:15px/1.7 "Segoe UI","Microsoft YaHei",sans-serif}
main{max-width:1020px;padding:30px 24px 64px;margin:auto}header,summary,.flex{display:flex;align-items:center;gap:16px}
header{justify-content:space-between;padding-bottom:23px}b{font-weight:650}.mark{display:inline-grid;place-items:center;background:#135b4d;color:white;border-radius:8px;width:36px;height:36px;margin-right:10px}
.hero{background:#123b34;color:#ecfff5;padding:26px 32px;border-radius:19px}.hero small{color:#9bd4c3;letter-spacing:2px}
h1{font-size:29px;line-height:1.3;margin:12px 0 22px}.metrics{display:grid;grid-template-columns:repeat(3,1fr);gap:15px;border-top:1px solid #ffffff35;padding-top:17px}
.metrics span{display:block;color:#b5d9cd;font-size:13px}.metrics b{font:600 23px/1.6 Consolas,monospace}
.grid{display:grid;grid-template-columns:2.05fr 1fr;gap:24px}h2{font-size:18px;margin:25px 0 13px}
aside>section,details{background:white;border:1px solid #dae3dd;border-radius:13px;margin-bottom:10px}
details[open]{border:1px solid #77ad98}summary{cursor:pointer;padding:16px;list-style:none}summary::-webkit-details-marker{display:none}
summary:hover{background:#f8fcfa;border-radius:13px}summary span:first-child{font:600 14px Consolas;color:#24755e}
summary small{margin-left:auto;color:#437469}summary:after{content:"＋"}details[open] summary:after{content:"−"}
.inside{padding:0 20px 20px}p{margin:8px 0 14px}code,pre{font:13px/1.65 Consolas,monospace;overflow-wrap:anywhere;white-space:pre-wrap}
pre{padding:14px;background:#f2f6f3;border-radius:8px;margin-bottom:8px}small,footer{color:#59736a}
aside>section{padding:19px 20px}.event{padding:0 0 18px 15px;border-left:2px solid #dbeae4;position:relative}.event:before{position:absolute;content:"";left:-5px;top:8px;border-radius:5px;background:#24795f;width:8px;height:8px}
.event:last-child{padding-bottom:0}.event small{display:block}.badge{background:#dcf1e7;padding:3px 9px;border-radius:7px;color:#145748}
footer{font-size:13px;margin-top:25px}.wide{overflow-wrap:anywhere}.note{padding:15px;background:#faf3dc;border-radius:10px}
@media(max-width:700px){main{padding:18px 12px}.grid{grid-template-columns:1fr;gap:0}.hero{padding:22px 17px}h1{font-size:23px}.metrics b{font-size:18px}summary{gap:8px}header{flex-wrap:wrap}}
"""


def card(step, opened):
    label, hint = LABELS.get(step["tool"], (step["tool"], ""))
    usage = step["usage"] or {}
    context = step["context"]
    candidates = " / ".join(step["choices"])
    output = json.dumps(step.get("output", "等待工具结果"), ensure_ascii=False, indent=2)
    origin = ORIGINS[step["origin"]]
    tokens = ""
    if "kept_results" in context:
        if step["tool"] == "lookup":
            label, hint = "等值查表", "多行匹配要求返回值相同，关联键可以来自上一条结果。"
        if step["tool"] == "finish":
            label, hint = "提交引用", "只接受已有短结果编号，提交后仍由人核对语义。"
        refs = escape("、".join(context["offloaded"])) or "无"
        tokens += (f'<p>可回查结果 {context["kept_results"]} 项　·　压缩正文 {refs}　·　'
                   f'省略较早操作 {context["omitted_turns"]} 轮</p>')
        if context.get("constraints"):
            tokens += f'<p>问题约束　<code>{escape(" / ".join(context["constraints"]))}</code></p>'
    if "action" in step:
        tokens += f'<p><code>{escape(step["action"])}</code>　·　{escape(step["output"]["code"])}'
        if "forecast" in step:
            tokens += f'　·　暂定下一步 <code>{escape(step["forecast"])}</code>'
        if step.get("file"):
            tokens += f'　·　<code>{escape(step["file"])}</code>'
        tokens += "</p>"
        if step["status"] == "failed":
            label += " · 未通过"
    if "wave" in step:
        tokens = (f'<p>第 {escape(str(step["run"]))} 轮 · 批次 {escape(str(step["wave"]))} · 计划 v{escape(str(step["revision"]))}  '
                  f'<code>{escape(step["node"])}</code>　{escape(STATES[step["status"]])}</p>')
        origin = f'批次 {escape(str(step["wave"]))} · {escape(step["node"])}'
    if step.get("required"):
        tokens += (f'<p>模型建议 <code>{escape(step["proposed"])}</code>，'
                   f'明确的格式要求对应 <code>{escape(step["required"])}</code>。</p>')
    if usage:
        tokens += f'<p>实测输入 {escape(str(usage.get("input_tokens", "—")))} Token，输出 {escape(str(usage.get("output_tokens", "—")))} Token。</p>'
    if step["origin"] == "local":
        tokens += (f'<small>上下文估算 {escape(str(context["before_estimate"]))} → {escape(str(context["after_estimate"]))}'
                   f' · {escape(context["stage"])}</small>')
    return f"""<details {"open" if opened else ""}><summary><span>{step["step"]:02d}</span>
    <b>{escape(label)}</b><small>{origin}</small></summary>
    <div class="inside"><code>{escape(step["tool"])}</code><p>{escape(hint)}</p>
    <small>可用工具　{escape(candidates)}</small><br>
    <small>决策 {escape(str(step["ms"]))} ms　·　工具 {escape(str(step.get("tool_ms", "—")))} ms　·　{escape(str(step.get("transport","—")))}</small>
    {tokens}<pre>{escape(output)}</pre><small class="wide">调用 ID　{escape(step["call_id"])}</small>
    </div></details>"""


def plan_panel(plan):
    if not plan:
        return ""
    from .planner import TARGETS
    events = ""
    for event in plan["events"]:
        events += (f'<div class="event"><b>v{escape(str(event["revision"]))}</b>　{escape(event["reason"])}'
                   f'<small>新增 {len(event["added"])} · 失效 {len(event["invalidated"])}'
                   f' · 沿用 {len(event["reused"])} 个完成结果</small></div>')
    rows = "".join(f'<p><code>{escape(name)}</code>　{STATES[node["status"]]}'
                   f'<br><small>依赖　{escape("、".join(node["needs"])) or "输入快照"}</small></p>'
                   for name, node in plan["nodes"].items())
    targets = "、".join(TARGETS[g] for g in plan["targets"])
    raw = "".join(f'<p>分句 {i}　{"排除" if part["negative"] else "请求"} · '
                  f'建议 {escape("、".join(part["raw"])) or "空"} · '
                  f'显式约束 {escape("、".join(part["named"])) or "无"}</p>'
                  for i, part in enumerate(plan["proposals"], 1))
    return (f'<h2>任务计划 · {escape(str(plan["run"]))} 轮 · {escape(str(plan["wave"]))} 批</h2><aside><section>'
            f'<p><b>{targets}</b></p>{events}</section></aside>'
            f'<details><summary>规划依据与当前依赖<small>{len(plan["nodes"])} 个节点</small></summary>'
            f'<div class="inside"><b>{escape(plan["model"])}</b>{raw}{rows}</div></details>')


def agent_panel(run):
    if "agent" not in run:
        return ""
    data = run["agent"]
    if data.get("workspace") == "files":
        steps = run["steps"]
        rows = ""
        for step in steps:
            note = step["output"]
            src = note.get("inputs") or note.get("refs") or [step.get("file") or "—"]
            value = note.get("ref", note["code"])
            rows += (f'<div class="event"><b>{step["step"]} · {escape(step["tool"])}</b>　'
                     f'<code>{escape(" + ".join(src))} → {escape(value)}</code></div>')
        count = sum(len(set(s["choices"])-{"finish","stop"}) > 1 for s in steps)
        compact = sum(s["context"]["stage"] != "full" for s in steps)
        return (f'<h2>文件与证据来源</h2><aside><section><p>已使用 {len(steps)} / {data["limit"]} 轮，'
                f'{count} 轮可选多种查询工具，{compact} 轮触发压缩。</p>{rows}'
                '<small>F 代表输入文件，R 代表已核验摘要的工具结果。正文仅保存在本地。</small></section></aside>')
    reasons = {"initial": "首次选择", "changed_forecast": "调整暂定动作", "multiple_rows": "单行查询命中多行",
               "grouped_number": "发现数字分组符", "missing_evidence": "验收发现缺项", "invalid_number": "数值无效",
               "transient": "只读工具暂时失败", "no_match": "没有匹配行", "no_consensus": "多行缺乏共同值",
               "no_new_fact": "没有新证据", "invalid_decision": "动作不合法", "duplicate": "重复调用",
               "decision_interrupted": "上一轮决策中断", "unavailable": "工具重试耗尽"}
    events = ""
    for item in data["events"]:
        reason = reasons.get(item["cause"], item["cause"])
        previous = item["previous"] if item["previous"] != "observe" else "待观察"
        events += (f'<div class="event"><b>v{item["revision"]} · 第 {item["step"]} 轮</b>　'
                   f'{escape(reason)}　<code>{escape(previous)} → {escape(item["action"])}</code>'
                   f'<small>沿用 {len(item["reused"])} 次已提交的取证结果</small></div>')
    choices = sum(len(set(s["choices"]) - {"finish"}) > 1 for s in run["steps"])
    return (f'<h2>逐轮决策与计划修订</h2><aside><section><p>已使用 {len(run["steps"])} / {data["limit"]} 轮，'
            f'其中 {choices} 轮有多个取证动作可选。箭头左侧为上轮暂定动作，右侧为本轮实际选择。</p>{events}</section></aside>')


def learning_panel(run):
    lines = []
    if info := run.get("memory_search"):
        used = {"hybrid": "BM25 + 本地 BGE", "keyword": "关键词回退", "empty": "无可检索记录"}
        lines.append(f"<p>记忆检索　{used[info['used']]} · {info['candidates']:d} 条候选"
                     f" · 过滤 {info.get('withheld', 0):d} 条低置信匹配</p>")
    if run.get("memory"):
        lines.append(f"<p>召回 {len(run['memory'])} 条，已固定本轮快照。</p>")
    if skill := run.get("skill"):
        lines.append(f"<p>复用已审核技能 <code>{escape(skill['name'])}</code>，重新计算本次输入。</p>")
    if item := run.get("reflection"):
        selector = item["selector"]
        method = {"rules": "证据规则", "model": "本地模型优先选择", "fallback": "回退到证据规则",
                  "skip": "未发现可复用经验"}[selector["method"]]
        lines.append(f"<p>{method}　{escape(selector.get('selected', ''))}</p>")
        for change in item["changes"]:
            op = {"create": "创建", "update": "更新", "reinforce": "再次验证", "skip": "停用中",
                  "conflict": "保留新版本"}[change["action"]]
            lines.append(f'<p>{op}　<code>{escape(change["name"])}</code> v{escape(str(change["version"]))}'
                         f'<br><small>证据调用　{escape(change["evidence"][:10])}…</small></p>')
        mining = item["skill"]
        action = {"propose": "生成待审核候选", "known": "已有相同流程", "collect": "累计独立完成记录",
                  "skip_dynamic": "调查路径依赖当前数据，跳过固定技能提取",
                  "skip_replay": "技能重放不参与提取"}[mining["action"]]
        name = escape(str(mining.get("name", mining.get("count", ""))))
        lines.append(f"<p>{action}　<code>{name}</code></p>")
    return "<h2>跨任务学习</h2><section>" + "".join(lines) + "</section>" if lines else ""


def render(run):
    steps = run.get("steps", [])
    decisions = [s for s in steps if s["origin"] in ("local", "codex")]
    total = sum((step["usage"] or {}).get("input_tokens", 0) for step in steps)
    plan = run.get("plan", {})
    total += (plan.get("usage") or {}).get("input_tokens", 0)
    cards = "".join(card(s, s in decisions or (not decisions and n == 0)) for n, s in enumerate(steps))
    events = "".join(
        f'<div class="event">{escape(STATES.get(item["status"], item["status"]))}'
        f'<small>{escape(item["time"][11:19])} UTC</small></div>' for item in run["checkpoints"])
    receipt = ""
    if run.get("publication") == "verified_existing":
        receipt = "恢复时核验了已存在的文件，保留匹配的内容。"
    elif run.get("status") == "completed":
        receipt = "导出结果与批准的内容一致。"
    elif run.get("status") == "manual_review":
        receipt = "文件不符或缺失，需要人工核查。"
    hashes = "".join(f'<p><b>{escape(name)}</b><br><code>{escape(digest[:24])}…</code></p>'
                     for name, digest in run.get("files", {}).items())
    name = escape(run["run_id"])
    state = escape(STATES.get(run["status"], run["status"]))
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
    <title>执行回放 · {name}</title><style>{STYLE}</style>
    <main><header><b><span class="mark">TF</span>TaskForge　/　执行回放</b><span class="badge">{state}</span></header>
    <section class="hero"><small>RUN　/　{escape(run["task"]).upper()}</small><h1 class="wide">{name}</h1>
    <div class="metrics"><div><span>完成步骤</span><b>{sum(s['status']=='done' for s in steps)}</b></div>
    <div><span>{"模型规划分句" if plan else "模型决策"}</span><b>{len(decisions)+len(plan.get("proposals", []))}</b></div>
    <div><span>输入 Token</span><b>{total or '—'}</b></div></div></section>
    <div class="grid"><article>{plan_panel(plan)}{agent_panel(run)}<h2>工具执行记录</h2>{cards or "本次没有可回放的工具记录。"}</article>
    <aside><h2>任务检查点</h2><section>{events}</section><h2>导出核验</h2>
    <section><small>预览内容的 SHA-256 前缀</small>{hashes or "<p>尚无预览</p>"}
    <p>{receipt}</p></section>{learning_panel(run)}</aside></div>
    <footer>本地只读快照。点击步骤查看选择、用时和结果摘要。核验状态以生成回放时为准。</footer>
    </main></html>"""
