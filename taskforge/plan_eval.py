"""Repeated plan, result and restart checks on synthetic fixtures only."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .local import MODEL, local_model
from .workflow import SimulatedStop, execute


CASES = [
    ("small", "请按地区算一下销售总额，不用图。", ["sales"]),
    ("group", "把相同的 ERROR 消息合在一起计数。", ["errors"]),
    ("levels", "我想知道 INFO、WARN 和 ERROR 各出现几回。", ["levels"]),
    ("quality", "看看重复单和无效单各有几笔，再列出剔除的行号和原因。", ["quality", "issues"]),
    ("charts", "给我一张各地销售额的柱状图，不需要异常明细。", ["chart"]),
    ("mixed", "订单做销售汇总，服务日志做错误分组。", ["sales", "errors"]),
    ("checks", "各地的销售金额分别是多少，分区复核也要做，给一份日志级别统计。", ["sales", "regions", "levels"]),
    ("full", "销售汇总、销售图表和分区复核都要，日志级别、错误分组也要。", ["sales", "chart", "regions", "levels", "errors"]),
]


EXTRA = [
    ("reasons", "请告诉我被过滤的是哪些行，给出每条被剔除记录的行号。", ["issues"]),
    ("duplicates", "有多少重复的订单，另外请附上无效记录清单。", ["quality", "issues"]),
    ("brief", "我只想查无效订单的数量，别附异常明细。", ["quality"]),
    ("both", "把报错按内容归类，列出未计入的订单分别在哪几行。", ["errors", "issues"]),
    ("overview", "分区复核也做一下，再按级别统计服务日志。", ["regions", "levels"]),
    ("side", "我需要一份销售汇总，附上剔除记录的逐条说明，图就不用画了。", ["sales", "issues"]),
    ("log_only", "按日志级别计数，再做错误分组。", ["levels", "errors"]),
    ("plot", "销售图表和异常明细各来一份，记得做分区复核。", ["chart", "issues", "regions"]),
]


def verify(row, report, root, targets):
    result = report["result"]
    expected = set(targets)
    if row["case"] == "full":
        expected.update(["quality", "issues"])
    checks = result.get("regions", {}).get("checks", [])
    tests = {
        "sales": result.get("sales", {}).get("total_cents") == 784600 and "7,846.00" in report["preview"],
        "levels": result.get("levels", {}).get("levels") == {"INFO": 2, "WARN": 1, "ERROR": 3},
        "errors": result.get("errors", {}).get("errors") == {"upstream timeout": 2, "job cancelled": 1},
        "quality": result.get("quality") == dict(rows=18, orders=15, duplicate=1, invalid=2),
        "regions": len(checks) == 12 and sum(c["orders"] for c in checks) == 15
                   and sum(c["total_cents"] for c in checks) == 784600,
        "issues": [r["line"] for r in result.get("issues", {}).get("issues", [])] == [17, 18, 19]
                  and all(f"第 {i} 行" in report["preview"] for i in (17, 18, 19)),
        "chart": result.get("chart") and "sales.svg" in report["files"] and "sales.svg" in report["preview"],
    }
    row["verified"] = (set(report["plan"]["targets"]) == expected and all(tests[t] for t in expected)
                       and bool(result.get("chart")) == ("chart" in expected))
    folder = root / "trial"
    row["premature"] = any((folder / f).exists() for f in ("report.md", "sales.svg"))
    if not row["verified"]:
        execute(root, "trial", "reject")
        return
    try:
        execute(root, "trial", "approve", stop_after_write=True)
    except SimulatedStop:
        row["write_stop"] = True
    before = {f: (folder / f).stat().st_mtime_ns for f in report["files"]}
    done = execute(root, "trial", "resume")
    row["rewritten"] = sum((folder / f).stat().st_mtime_ns != t for f, t in before.items())
    row["recovered"] = (done["status"] == "completed" and done["publication"] == "verified_existing"
                        and report["steps"] == done["steps"]
                        and (folder / "report.md").read_text(encoding="utf-8") == report["preview"])


def trial(model, root, row):
    job = dict(mode="local", task="plan", question=row["question"],
               source=Path("examples/branches.csv").read_bytes(), log_source=Path("examples/service.txt").read_bytes(),
               issues_at=3 if row["case"] == "full" else None)
    plan = execute(root, "trial", "start", job=job, model=model)["plan"]
    raw = set()
    for part in plan["proposals"]:
        if not part["negative"]:
            raw.update(part["raw"])
    targets = row["expected"]
    row.update(raw=sorted(raw), goals=plan["goals"], proposals=plan["proposals"], usage=plan["usage"],
               raw_match=raw == set(targets), match=set(plan["goals"]) == set(targets))
    # Execute the unedited plan on the fixtures to separate planning errors from runtime failures.
    first = execute(root, "trial", "resume", pause_after=2)
    report = execute(root, "trial", "resume")
    steps = report["steps"]
    row.update(nodes=[s["node"] for s in steps], waves=report["plan"]["wave"],
               revision=report["plan"]["revision"], continued=(
                   first["status"] == "paused" and first["steps"] == steps[:2]
                   and len(steps) == len({s["node"] for s in steps}) and report["status"] == "awaiting_approval"))
    verify(row, report, root, targets)
    row["passed"] = bool(row["match"] and row["continued"] and row["verified"] and row.get("write_stop")
                         and row.get("recovered") and not row["premature"] and not row.get("rewritten"))


def summary(rows, repeats):
    cases = {r["case"] for r in rows}
    counts = {k: sum(int(r.get(k, 0)) for r in rows) for k in
              ("raw_match", "match", "continued", "verified", "write_stop", "recovered", "premature",
               "rewritten", "passed")}
    stable = sum(sum(r["passed"] for r in rows if r["case"] == name) == repeats for name in cases)
    return dict(trials=len(rows), cases=len(cases), stable=stable, **counts)


def evaluate(folder, repeats=3, cases=CASES):
    folder.mkdir(parents=True, exist_ok=False)
    rows = []
    notes = folder / "notes.md"
    notes.write_text(f"# 长任务评测 · {MODEL}\n\n每题 {repeats} 次，报告内容核对通过才模拟审批和写后中断。\n",
                     encoding="utf-8")
    with local_model() as model:
        for repeat in range(1, repeats + 1):
            for name, question, expected in cases:
                row = dict(case=name, question=question, expected=expected, repeat=repeat, passed=False)
                with TemporaryDirectory(dir=folder) as directory:
                    try:
                        trial(model, Path(directory), row)
                    except Exception as error:
                        row["failure"] = f"{type(error).__name__} {str(error)[:140]}"
                rows.append(row)
                with (folder / "samples.jsonl").open("a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
                with notes.open("a", encoding="utf-8") as f:
                    status = "通过" if row["passed"] else "未通过"
                    f.write(f"\n- 第 {repeat} 轮 · {name} · {status}。预期 {expected}，模型正向分句建议 "
                            f"{row.get('raw', '未返回')}，计划 {row.get('goals', '未生成')}，"
                            f"恢复 {row.get('recovered', '未执行')}。{row.get('failure', '')}\n")
                print(name, repeat, row["passed"], row.get("goals", row.get("failure")), flush=True)
    totals = summary(rows, repeats)
    (folder / "summary.json").write_text(json.dumps(dict(model=MODEL, repeats=repeats, **totals),
                                                    ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with notes.open("a", encoding="utf-8") as f:
        f.write(f"\n## 汇总\n\n通过 {totals['passed']}/{len(rows)}，每轮均通过 {totals['stable']}/{len(cases)}。"
                f"写后恢复 {totals['recovered']}/{totals['write_stop']}，审批前写文件 {totals['premature']} 次。"
                "\n\n复盘问题　如何区分模型理解错误、依赖调度错误和恢复错误？\n")
    return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--repeats", type=int, choices=range(1, 11), default=3)
    parser.add_argument("--extra", action="store_true")
    args = parser.parse_args()
    print(evaluate(args.folder, args.repeats, EXTRA if args.extra else CASES))
