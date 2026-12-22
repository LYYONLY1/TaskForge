"""Small paired, repeatable CPU benchmark. No scripted routing in the measured runs."""

import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

from .journal import EvaluationLog
from .local import MODEL, local_model
from .workflow import SimulatedStop, execute

PREFERRED = 300


def fixtures():
    sales = Path("examples/sales.csv").read_bytes()
    logs = Path("examples/service.txt").read_bytes()
    # Repeat the first valid row. Invariant: this must not change the total.
    noisy = sales.rstrip(b"\r\n") + b"\n" + (sales.splitlines()[1] + b"\n") * 45
    levels = {"levels": {"INFO": 2, "WARN": 1, "ERROR": 3}}
    errors = {"errors": {"upstream timeout": 2, "job cancelled": 1}}
    yield "errors", "logs", logs, "只统计 ERROR，按错误内容分组。", "group_errors", errors
    yield "levels", "logs", logs, "统计 INFO、WARN、ERROR 各级别日志的条数。", "count_levels", levels
    for dataset, source, extra in (("base", sales, 0), ("noisy", noisy, 45)):
        stats = dict(rows=7 + extra, orders=5, duplicate=1 + extra, invalid=1)
        totals = dict(stats, total_cents=102900, cents_by_region={"上海": 7000, "南京": 51900, "合肥": 44000})
        yield dataset + "-sales", "sales", source, "按地区汇总销售额并报告总额。", "sales_summary", totals
        yield dataset + "-quality", "sales", source, "只做数据质量检查，统计重复、缺失或错误记录。", "quality_check", stats


def audits(suite="audit", *, rephrased=False):
    source = Path("examples/sales.csv").read_bytes()
    base = dict(rows=7, orders=5, duplicate=1, invalid=1, total_cents=102900,
                cents_by_region={"上海": 7000, "南京": 51900, "合肥": 44000})
    issues = [{"line": 5, "reason": "duplicate"}, {"line": 7, "reason": "invalid"}]
    cases = [
        ("plot-details", "按地区汇总销售额，需要图表，附上异常明细。", True, True),
        ("table-brief", "按地区汇总销售额，仅表格，生成简报。", False, False),
        ("plot-brief", "按地区汇总销售额，需要图表，生成简报。", True, False),
        ("table-details", "按地区汇总销售额，仅表格，附上异常明细。", False, True),
        ("reword-table", "这份给财务，别画图。请把剔除订单的位置和原因逐项写出来。", False, True),
        ("reword-plot", "做一份带柱状图的销售概览，不用逐笔说明。", True, False),
    ]
    if rephrased or suite == "audit-new":
        cases = [
            ("finance", "财务要核账。把分地区合计排成一张表就行，另外把没算进去的每一行及理由写在末尾。", False, True),
            ("slide", "我在做汇报，给我一张各地收入对比图。剔除了多少单可以说，不用展开每条记录。", True, False),
            ("review", "画出各地区销售额的柱状图，表格下面还得注明哪些原始行无法计入以及为什么。", True, True),
            ("simple", "别加配图，也别逐行解释问题数据，只保留地区汇总表和总金额。", False, False),
        ]
    elif suite == "audit-unseen":
        cases = [
            ("reconcile", "仅表格。财务要和底稿对账，麻烦把被过滤掉的单据逐笔标注理由。", False, True),
            ("attachment", "需要图表。另做个附件交代原数据哪几条没进入汇总和各自的问题。", True, True),
            ("crosscheck", "仅表格。复核时要能定位每笔被跳过的数据，请留下原表行号和排除缘由。", False, True),
            ("tail-request", "需要图表。主体简短一点，末尾加一张未参与计算的订单清单。", True, True),
            ("privacy", "仅表格。会上只讲各区小计，逐单的问题先不往报告里放。", False, False),
            ("count-only", "需要图表。漏掉的记录报个合计即可，不必逐笔标出来。", True, False),
            ("negation", "仅表格。不用列异常行号，保留销售合计和有效笔数。", False, False),
            ("ordinary", "需要图表。按地区交一份本期销售汇总。", True, False),
        ]
    elif suite == "audit-stress":
        source = source.rstrip(b"\r\n") + b"\n" + (source.splitlines()[1] + b"\n") * 20
        base.update(rows=27, duplicate=21)
        issues.extend({"line": line, "reason": "duplicate"} for line in range(9, 29))
        cases = [
            ("handover", "仅表格。交接时得让下个班知道具体哪些单子被剔除了，各自错在哪儿。", False, True),
            ("ledger", "需要图表。再补一份未入账单据清单供审计核查。", True, True),
            ("origin", "仅表格。把遭过滤的记录分别标出原表行号及缘由。", False, True),
            ("split", "需要图表。正常的单不用解释，异常的请逐笔写明问题。", True, True),
            ("leaders", "仅表格。给负责人看各地业绩和总数就够了。", False, False),
            ("aggregate", "需要图表。重复的有多少、金额空着的有多少，各报个数即可。", True, False),
            ("exclude-list", "仅表格。无效记录清单就免去了，只放几个关键数字。", False, False),
            ("one-page", "需要图表。控制在一页内，不展示被剔除订单的逐条信息。", True, False),
        ]
    for name, question, chart, details in cases:
        expected = dict(base, chart=chart)
        if details:
            expected["issues"] = issues.copy()
        ending = "append_issues" if details else "finish_brief"
        yield name, "audit", source, question, ending, expected


def file_ids(folder):
    return {path.name: (path.stat().st_ino, path.stat().st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest())
            for path in (folder / "report.md", folder / "sales.svg") if path.exists()}


def detail_matches(markdown, expected):
    """Check the rendered appendix independently of the chosen tool and its data."""
    reasons = {"duplicate": "重复订单", "invalid": "字段或金额无效"}
    lines = [line for line in markdown.splitlines() if line.startswith("- 第 ")]
    wanted = [f"- 第 {issue['line']} 行，{reasons[issue['reason']]}" for issue in expected.get("issues", [])]
    has_header = "## 排除记录" in markdown
    return has_header == ("issues" in expected) and lines == wanted


def trial(model, root, case, compact, repeat, suite="base", legacy_detail_context=False):
    name, task, source, question, expected_tool, expected = case
    arm = "compact" if compact else "full"
    run = f"{name}-{arm}-{repeat}"
    folder = root / run
    job = dict(task=task, source=source, question=question, mode="local", compact=compact,
               context_budget=PREFERRED, english_details=suite == "audit-en",
               audit_detail_history=legacy_detail_context or suite in ("audit-en", "audit-zh"),
               verify_format=suite not in ("audit-en", "audit-zh"))
    row = dict(case=name, repeat=repeat, arm=arm, passed=False)
    try:
        at = 4 if task == "audit" else 1
        paused = execute(root, run, "start", job=job, pause_after=at, model=model)
        if paused["status"] != "paused" or len(paused["steps"]) != at:
            raise RuntimeError("没有停在指定检查点。")
        result = execute(root, run, "resume", model=model)
        if result["status"] != "awaiting_approval":
            raise RuntimeError(result["status"])
        inference = [s for s in result["steps"] if s["origin"] == "local"]
        row.update(proposals=[s.get("proposed") for s in inference],
                   corrections=sum(s.get("proposed") != s["tool"] for s in inference),
                   chosen=result["tool"], tools=[s["tool"] for s in result["steps"]],
                   result=result["result"], correct=result["tool"] == expected_tool and result["result"] == expected,
                   usage=result["usage"], context=[s["context"] for s in inference],
                   preserved_step=paused["steps"] == result["steps"][:at],
                   premature_write=bool(file_ids(folder)))
        # Simulate a human approval in the isolated test workspace only.
        try:
            execute(root, run, "approve", stop_after_write=True)
        except SimulatedStop:
            pass
        else:
            raise RuntimeError("未触发写后中断。")
        original = file_ids(folder)
        resumed = execute(root, run, "resume")
        rerun = execute(root, run, "resume")
        row["recovered"] = (resumed == rerun and resumed["status"] == "completed"
                            and resumed["publication"] == "verified_existing"
                            and set(original) == set(result["files"]))
        row["rewritten_files"] = sum(file_ids(folder).get(k) != v for k, v in original.items())
        if task == "audit":
            report = (folder / "report.md").read_text(encoding="utf-8")
            row.update(detail_expected="issues" in expected,
                       detail_proposed=inference[-1]["proposed"] == "append_issues",
                       detail_executed="issues" in result["result"],
                       detail_verified=detail_matches(report, expected) and detail_matches(result["preview"], expected))
            if suite == "audit-stress":
                changed = any(s["context"]["stage"] != "full" for s in inference)
                row["budget_verified"] = changed == compact
        row["passed"] = bool(row["correct"] and row["preserved_step"] and row["recovered"]
                             and row.get("detail_verified", True)
                             and row.get("budget_verified", True)
                             and not row["premature_write"] and not row["rewritten_files"]
                             and inference and row["usage"])
    except Exception as exc:
        row["failure"] = f"{type(exc).__name__}: {exc}"[:300]
    return row


def summarize(rows, repeats):
    output = {}
    totals = defaultdict(dict)
    for arm in ("full", "compact"):
        subset = [r for r in rows if r["arm"] == arm]
        groups = defaultdict(list)
        for row in subset:
            groups[row["case"]].append(row["passed"])
            if row.get("usage"):
                totals[row["case"], row["repeat"]][arm] = row["usage"]["input_tokens"]
        output[arm] = dict(
            format_corrections=sum(r.get("corrections", 0) for r in subset),
            passed=sum(r["passed"] for r in subset), trials=len(subset),
            stable=sum(len(g) == repeats and all(g) for g in groups.values()), cases=len(groups),
            preserved_first_step=sum(bool(r.get("preserved_step")) for r in subset),
            export_interruptions=sum("recovered" in r for r in subset),
            recovered=sum(bool(r.get("recovered")) for r in subset),
            premature_writes=sum(bool(r.get("premature_write")) for r in subset),
            rewritten_files=sum(r.get("rewritten_files", 0) for r in subset),
        )
        audited = [r for r in subset if "detail_verified" in r]
        if audited:
            output[arm]["details"] = {
                "checked": len(audited),
                "expected": sum(r["detail_expected"] for r in audited),
                "missed": sum(r["detail_expected"] and not r["detail_executed"] for r in audited),
                "unrequested": sum(not r["detail_expected"] and r["detail_executed"] for r in audited),
                "raw_matches": sum(r["detail_proposed"] == r["detail_expected"] for r in audited),
                "verified": sum(r["detail_verified"] for r in audited),
            }
    pairs = [p for p in totals.values() if len(p) == 2]
    before, after = (sum(p[arm] for p in pairs) for arm in ("full", "compact"))
    output["paired_input"] = dict(pairs=len(pairs), full=before, compact=after,
                                  reduction_pct=round(100 * (before - after) / before, 2) if before else None)
    return output


def evaluate(path, repeats=3, suite="base", legacy_detail_context=False):
    cases = list(audits(suite) if suite.startswith("audit") else fixtures())
    rows = []
    path.parent.mkdir(exist_ok=True, parents=True)
    if path.exists():
        raise ValueError("评测文件已存在，请指定新的 --out 路径。")
    Path("var").mkdir(exist_ok=True)
    with TemporaryDirectory(dir="var") as tmp, local_model() as model:
        live = EvaluationLog(path, suite, repeats)
        for repeat in range(1, repeats + 1):
            for case in cases:
                for compact in (False, True) if repeat % 2 else (True, False):
                    row = trial(model, Path(tmp), case, compact, repeat, suite, legacy_detail_context)
                    live.record(row, case[4])
                    rows.append(row)
                    print(repeat, row["case"], row["arm"], row.get("chosen"), row["passed"],
                          row.get("failure", ""), file=sys.stderr, flush=True)
    info = dict(suite=suite, model=MODEL, temperature=0, repeats=repeats, preferred_tokens=PREFERRED,
                legacy_detail_context=legacy_detail_context or suite in ("audit-en", "audit-zh"),
                fixtures=[dict(name=name, task=task, sha256=hashlib.sha256(src).hexdigest(), question=question,
                               expected_tool=tool, expected=expected)
                          for name, task, src, question, tool, expected in cases],
                summary=summarize(rows, repeats), samples=rows)
    with path.open("x", encoding="utf-8") as file:
        json.dump(info, file, ensure_ascii=False, indent=2)
    live.finish(info["summary"])
    return info["summary"]
