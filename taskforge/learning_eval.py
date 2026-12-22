"""Reproducible, isolated checks for learning. All approvals here concern synthetic fixtures."""

import argparse
import json
from pathlib import Path

from .journal import run_note
from .library import recall, skill
from .local import MODEL, local_model
from .planner import select_goals
from .replay import render
from .workflow import execute


CASES = [
    ("我只要按地区汇总金额。", ["sales"]),
    ("列出剔除记录的行号，图就不用画了。", ["issues"]),
    ("列出异常明细，不要图。", ["issues"]),
    ("请对每个地区分别核完账。", ["regions"]),
    ("统计订单质量，不需要异常明细。", ["quality"]),
    ("分区复核，日志级别。", ["regions", "levels"]),
    ("汇总各地的销售总额，附上剔除记录的行号。", ["sales", "issues"]),
    ("把相同的 ERROR 消息归到一起。", ["errors"]),
]


EXTRA = [
    ("我想按各地订单的总额做个汇总。", ["sales"]),
    ("把每个地区的流水跟汇总表再核对一遍。", ["regions"]),
    ("按地区画张销售额图就行，不需要分区复核。", ["chart"]),
    ("不用异常明细，只看各档日志分别有几条。", ["levels"]),
    ("请逐行注明被过滤掉的记录。", ["issues"]),
    ("做个分区复核，再按错误消息归类计数。", ["regions", "errors"]),
    ("统计无效记录有多少条，不想看每笔异常。", ["quality"]),
    ("先做销售汇总，然后给出日志级别统计。", ["sales", "levels"]),
]


def summarize(rows):
    paired = [r for r in rows if r["kind"] == "pair"]
    source = [r for r in rows if r["kind"] == "source"]
    replay = [r for r in rows if r["kind"] == "replay"]
    result = dict(model=MODEL, pairs=len(paired), questions=len(CASES),
                  reviewed_by_model=sum(r["method"] == "model" for r in source),
                  sources=len(source), replays=len(replay), replay_passed=sum(r["passed"] for r in replay))
    for arm in ("off", "on"):
        result[arm] = dict(
            matches=sum(r[arm]["match"] for r in paired),
            stable=sum(sum(r["case"] == i and r[arm]["match"] for r in paired) == 3 for i in range(len(CASES))),
            input_tokens=sum(r[arm]["tokens"] for r in paired))
    result["improved"] = sum(r["on"]["match"] and not r["off"]["match"] for r in paired)
    result["regressed"] = sum(r["off"]["match"] and not r["on"]["match"] for r in paired)
    return result


def pair(model, root, index, repeat, cases):
    question, expected = cases[index]
    memory = recall(root, "plan", question)
    row = dict(kind="pair", case=index, repeat=repeat, question=question, expected=expected,
               recalled=[m["name"] for m in memory])
    for arm in (("off", "on") if (index + repeat) % 2 else ("on", "off")):
        try:
            goals, proposals, usage = select_goals(model, question, memory if arm == "on" else None)
            row[arm] = dict(goals=goals, proposals=proposals, tokens=usage["input_tokens"],
                            match=set(expected) == set(goals))
        except ValueError as error:
            row[arm] = dict(match=False, tokens=0, error=str(error))
    return row


def evaluate(folder, cases=CASES):
    folder.mkdir(parents=True, exist_ok=False)
    root = folder / "runs"
    rows = []
    notes = folder / "notes.md"
    notes.write_text("# 记忆、反思与技能试验\n\n独立测试库，审批全部为合成输入的模拟操作。\n",
                     encoding="utf-8")

    def record(row, text):
        rows.append(row)
        with (folder / "samples.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps(row, ensure_ascii=False) + "\n")
        with notes.open("a", encoding="utf-8") as md:
            md.write(f"\n- {text}\n")
        print(text, flush=True)

    def trace(name, action):
        data = execute(root, name, "trace")
        run_note(folder / "journal", action, data)
        (folder / f"{name}.html").write_text(render(data), encoding="utf-8")

    job = dict(task="plan", mode="local", log_source=Path("examples/service.txt").read_bytes(),
               source=Path("examples/branches.csv").read_bytes(), issues_at=3,
               question="销售汇总，分区复核，日志级别。")
    with local_model() as model:
        for i in range(1, 4):
            name = f"source-{i}"
            execute(root, name, "start", job=job, model=model)
            result = execute(root, name, "resume")
            if (result.get("status") != "awaiting_approval" or result["plan"]["region_count"] != 12
                    or set(result["plan"]["goals"]) != {"sales", "regions", "levels"}
                    or "issues" not in result["result"] or result["result"]["sales"]["total_cents"] != 784600):
                raise ValueError("源任务校验未通过，不发布也不提取。")
            done = execute(root, name, "approve", reflect_model=True, reviewer=model)
            reflection = done["reflection"]
            trace(name, "approve")
            action = reflection["skill"]["action"]
            method = reflection["selector"]["method"]
            record(dict(kind="source", name=name, steps=len(result["steps"]), method=method,
                        usage=result["usage"], reflection=reflection),
                   f"{name} · 反思 {method} · 技能 {action}。")
        pending, = skill(root, "list")["skills"]
        key = pending["name"]
        if pending["status"] != "pending" or len(pending["sources"]) != 3:
            raise ValueError("候选状态或来源数量异常。")
        # Freeze this library across paired prompts. No test question is written back.
        for repeat in range(1, 4):
            for index, (question, _) in enumerate(cases):
                row = pair(model, root, index, repeat, cases)
                record(row, f"第 {repeat} 轮 · {question} 无记忆 {row['off']['match']}，有记忆 {row['on']['match']}。")

    approved = skill(root, "approve", key)
    (folder / "reviewed-skill.md").write_text(approved["markdown"], encoding="utf-8")
    for i in range(3):
        name = f"reuse-{i + 1}"
        source = Path("examples/sales.csv").read_bytes().replace(b"70.00", f"{70 + i}.00".encode())
        fresh = dict(task="plan", mode="demo", source=source, log_source=job["log_source"],
                     question="复用已审核流程", skill_name=key)
        execute(root, name, "start", job=fresh)
        partial = execute(root, name, "resume", pause_after=3)
        result = execute(root, name, "resume")
        passed = (result["status"] == "awaiting_approval" and result["usage"] is None
                  and result["skill"]["loader"] == "deepagents" and result["plan"]["region_count"] == 3
                  and result["steps"][:3] == partial["steps"] and "issues" not in result["result"]
                  and result["result"]["sales"]["total_cents"] == 102900 + 100 * i
                  and not (root / name / "report.md").exists())
        if passed:
            done = execute(root, name, "approve")
            passed = done["status"] == "completed" and done["reflection"]["skill"]["action"] == "skip_replay"
        trace(name, "replay")
        record(dict(kind="replay", name=name, steps=len(result["steps"]), passed=passed,
                    learned_from=key, region_count=result["plan"]["region_count"]),
               f"{name} · 新输入重新展开、恢复和审批校验 {passed}。")
    summary = summarize(rows)
    (folder / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    with notes.open("a", encoding="utf-8") as md:
        md.write(f"\n## 汇总\n\n{summary['pairs']} 对目标选择，未召回命中 {summary['off']['matches']}，"
                 f"召回后命中 {summary['on']['matches']}。改善 {summary['improved']}，退化 {summary['regressed']}。"
                 f"技能复用通过 {summary['replay_passed']}/{summary['replays']}。\n")
    return summary


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("folder", type=Path)
    cli.add_argument("--extra", action="store_true")
    args = cli.parse_args()
    print(evaluate(args.folder, EXTRA if args.extra else CASES))
