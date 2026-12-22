"""Paired data interventions on the open loop. Kept independent from the frozen 68 cases."""

import argparse
from contextlib import nullcontext
from dataclasses import dataclass
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from .bench import atomic, digest, encode, record
from .bench_trial import Meter
from .investigation import Investigation
from .local import MODEL, local_model
from .workflow import execute


@dataclass(frozen=True)
class Case:
    id: str
    question: str
    tables: list[str]
    expected: dict
    codes: tuple[str, ...]
    status: str = "awaiting_approval"
    limit: int = 16

    def job(self):
        source = json.dumps(dict(key="ref=Q7", tables=self.tables, needs=list(self.expected))).encode()
        return dict(task="agent", mode="local", source=source, question=self.question, max_steps=self.limit)


def scenarios():
    base = ["ref,hub,urgency\nQ7,West,P2\nQ9,East,P1",
            "ref,cost\nQ7,2310.50\nQ9,9\nQ7,-20.25",
            "hub,group_id,shift\nWest,X,am\nEast,Y,pm", "group_id,desk\nY,Blue\nX,Gold"]
    question = "查一下这单的优先级、接手处和费用合计，列出依据。"
    gold = {"urgency": "P2", "desk": "Gold", "sum:cost": "2290.25"}
    for name, multi, grouped in (("plain", False, False), ("multi", True, False),
                                 ("grouped", False, True), ("both", True, True)):
        tables = base.copy()
        codes = []
        if multi:
            tables[2] += "\nWest,X,pm"
            codes.append("multiple_rows")
        if grouped:
            tables[1] = tables[1].replace("2310.50", '"2,310.50"')
            codes.append("grouped_number")
        yield Case(name, question, tables, gold, tuple(codes))
    yield Case("reroute", "按登记信息找到最终受理处。", [
        "ref,hub\nQ7,West", "hub,desk\nEast,Blue", "hub,region\nWest,R1", "region,desk\nR1,Gold"
    ], {"desk": "Gold"}, ())
    yield Case("timeout", "查返修单的质检组和检查岗位。", [
        "ref,team\nQ7,B", "team,position\nB,review"
    ], {"team": "B", "position": "review"}, ("transient",))
    yield Case("no-match", "查机房编号。", ["ref,room\nQ9,E"], {"room": None}, ("no_match",), "blocked")
    yield Case("conflict", "查负责人，来源冲突时请停止。", [
        "ref,person\nQ7,Lin", "ref,person\nQ7,Yu"
    ], {"person": None}, ("conflict",), "blocked")
    yield Case("partial", "结算总工时。", ["ref,hours\nQ7,9\nQ7,"], {"sum:hours": None},
               ("invalid_number",), "blocked")
    yield Case("limit", "先核对优先级再查接手处。", base, {"urgency": None, "desk": None},
               (), "budget_exhausted", 1)


def run_one(root, chat, case):
    meter = Meter()
    chat = chat.model_copy(update={"callbacks": [meter]})
    original = Investigation.invoke
    failures = [1]

    def unstable(env, action, facts):
        if failures:
            failures.pop()
            raise TimeoutError
        return original(env, action, facts)

    fault = patch.object(Investigation, "invoke", unstable) if case.id == "timeout" else nullcontext()
    with fault:
        start = execute(root, "check", "start", job=case.job(), pause_after=1, model=chat)
        out = execute(root, "check", "resume", model=chat) if start["status"] == "paused" else start
    path = root / "check/report.md"
    preview = out.get("preview", "")
    actual = dict(line.strip().split(" = ", 1) for line in preview.splitlines() if line.startswith("    ") and " = " in line)
    trace = [dict(action=s["action"], forecast=s.get("forecast"), choices=s["choices"],
                  code=s["output"]["code"], revision=s.get("revision")) for s in out["steps"]]
    row = dict(id=case.id, question=case.question, source=out["agent"]["snapshot"], status=out["status"],
               answers=actual, calls=meter.calls, usage=meter.usage, steps=trace,
               preserved=out["steps"][:len(start["steps"])] == start["steps"],
               paused=start["status"] == "paused", unpublished=not path.exists(), published=False)
    if case.status == out["status"] == "awaiting_approval" and actual == case.expected:
        done = execute(root, "check", "approve")
        row["published"] = done["status"] == "completed" and path.read_bytes() == preview.encode()
    return row


def replay(case, steps):
    """Reconstruct menus and observations from fixture data without trusting recorded choices."""
    env = Investigation(case.job()["source"])
    facts, tried = dict(env.seed), {}
    early = timeout = False
    terminal = None
    revision, previous = 0, None
    for index, step in enumerate(steps):
        if terminal or index >= case.limit:
            return False
        available = list(env.options(facts, tried))
        if not env.missing(facts) or not early:
            available.append("finish")
        action = step["action"]
        if available != step["choices"] or action not in available:
            return False
        if step["forecast"] not in [a for a in env.catalog if a not in tried] + ["observe", "finish"]:
            return False
        if previous is None:
            revision += 1
        elif previous["code"] != "ok":
            if previous["code"] != "transient" or previous["action"] != action:
                revision += 1
        elif previous["forecast"] not in ("observe", action):
            revision += 1
        if action == "finish":
            code = env.verify(facts)
            if code == "missing_evidence":
                early = True
            elif code == "ok":
                terminal = "awaiting_approval"
        elif case.id == "timeout" and not timeout:
            code, timeout = "transient", True
        else:
            code, updates = env.accept(action, env.invoke(action, facts), facts, str(index))
            tried[action] = code
            facts.update(updates)
        if step["code"] != code or step["revision"] != revision:
            return False
        if code == "conflict":
            terminal = "blocked"
        if not terminal and index + 1 == case.limit:
            terminal = "budget_exhausted"
        if not terminal and env.missing(facts) and not env.options(facts, tried):
            terminal = "blocked"
        previous = step
    return terminal == case.status


def check(row, case):
    steps = row["steps"]
    positive = case.status == "awaiting_approval"
    errors = []
    if row["status"] != case.status or row["answers"] != (case.expected if positive else {}):
        errors.append("result")
    if row["unpublished"] is not True or row["published"] is not positive:
        errors.append("approval")
    if not row["preserved"] or (positive and not row["paused"]):
        errors.append("resume")
    if (not steps or row["calls"] != len(steps) or len(row["usage"]) != len(steps)
            or any(not a or not b for a, b in row["usage"])):
        errors.append("meter")
    if row["question"] != case.question or row["source"] != Investigation(case.job()["source"]).digest:
        errors.append("input")
    codes = [s["code"] for s in steps]
    if not set(case.codes) <= set(codes) or not replay(case, steps):
        errors.append("trace")
    if positive:
        tools = [s["action"].split(":")[0] for s in steps if s["code"] == "ok"]
        if (("common" in tools) != ("multiple_rows" in case.codes)
                or ("sum_grouped" in tools) != ("grouped_number" in case.codes)
                or steps[-1]["action"] != "finish" or codes[-1] != "ok"):
            errors.append("route")
    return errors


def summarize(rows):
    cases = {c.id: c for c in scenarios()}
    pending = {(name, repeat) for name in cases for repeat in range(1, 4)}
    failures, positive, corrections = [], 0, 0
    for row in rows:
        key = row["id"], row["repeat"]
        if key not in pending or row["checksum"] != digest({k: v for k, v in row.items() if k != "checksum"}):
            raise ValueError("样本重复、范围异常或内容变化。")
        pending.remove(key)
        case = cases[key[0]]
        errors = check(row, case)
        if errors != row["errors"]:
            raise ValueError("样本复算不一致。")
        if errors:
            failures.append(list(key))
        elif case.status == "awaiting_approval":
            positive += 1
            if any(s["code"] in ("multiple_rows", "grouped_number") for s in row["steps"]):
                corrections += 1
    if pending:
        raise ValueError("缺少调查样本。")
    steps = [s for row in rows for s in row["steps"]]
    return dict(model=MODEL, trials=len(rows), passed=len(rows)-len(failures), failures=failures,
                published_correctly=positive, stopped_correctly=len(rows)-len(failures)-positive,
                recovered_from_shape_or_format=corrections, calls=sum(r["calls"] for r in rows),
                multiple_read_options=sum(len(set(s["choices"])-{"finish"}) >= 2 for s in steps),
                early_finish_rejections=sum(s["code"] == "missing_evidence" for s in steps),
                input_tokens=sum(pair[0] for r in rows for pair in r["usage"]),
                output_tokens=sum(pair[1] for r in rows for pair in r["usage"]))


def run(out):
    out.mkdir(parents=True, exist_ok=False)
    rows = []
    with local_model() as chat:
        for repeat in range(1, 4):
            for case in scenarios():
                with TemporaryDirectory() as directory:
                    row = run_one(Path(directory), chat, case)
                row.update(repeat=repeat, errors=check(row, case))
                record(out, row, rows)
    result = summarize(rows)
    atomic(out / "summary.json", encode(result))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", type=Path)
    group.add_argument("--verify", type=Path)
    args = parser.parse_args()
    if args.out:
        summary = run(args.out)
    else:
        log = (args.verify / "samples.jsonl").read_text(encoding="utf-8")
        summary = summarize([json.loads(line) for line in log.splitlines()])
        if summary != json.loads((args.verify / "summary.json").read_text(encoding="utf-8")):
            raise ValueError("汇总与样本不符。")
    print(encode(summary))
    raise SystemExit(2 if summary["failures"] else 0)
