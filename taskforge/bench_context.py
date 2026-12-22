"""Controlled observation ablation. Seed one real read on the host, then hand control to Qwen."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from .bench import atomic, encode, digest, record
from .bench_files import Recorder, Replay, answers
from .local import MODEL, local_model
from .workflow import execute

CASES = (("small", 18, "MARK-V2"), ("medium", 36, "RIVER-81"),
         ("large", 58, "MOSS-C4"), ("overflow", 350, "VIOLET-25"))


class Prefix:
    """A fixed experimental input, not an inference. Excluded from all model counters."""

    def bind(self, **kwargs):
        return self

    def invoke(self, messages):
        return SimpleNamespace(content='{"decision":"查询","tool":"read_file","file":"F1"}', usage_metadata=None)


def sample(root, chat, case, compact, *, archived=None):
    name, count, key = case
    answer = f"14:38 {key} valve changed"
    lines = [f"12:00 Unit-{n:04d} ready for inspection" for n in range(count)]
    lines[count//2] = answer
    content = "\n".join(lines)
    job = dict(task="agent", workspace="files", mode="local", question=f"从记录中找包含 {key} 的完整一行。",
               source=json.dumps({"station.log": content}).encode(), max_steps=6, guided=False,
               compact=compact, context_budget=520)
    first = execute(root, "ctx", "start", job=job, model=Prefix(), pause_after=1)
    if first["status"] != "paused" or first["steps"][0]["output"].get("ref") != "R1":
        raise ValueError("未建立相同的长结果检查点。")
    meter = Recorder()
    model = Replay(archived) if archived is not None else chat.model_copy(update={"callbacks": [meter]})
    out = execute(root, "ctx", "resume", model=model)
    steps = out["steps"][1:]
    return dict(id=name, arm="compact" if compact else "full", repeat=1, bytes=len(content.encode()),
                snapshot=out["agent"]["snapshot"], status=out["status"], expected=answer,
                answers=answers(out.get("preview", "")), preserved=out["steps"][:1] == first["steps"],
                calls=len(steps) if archived else meter.calls,
                usage=archived["usage"] if archived else meter.usage,
                responses=archived["responses"] if archived else meter.messages,
                steps=[dict(action=s["tool"], code=s["output"]["code"],
                            inputs=s["output"].get("inputs", []), context=s["context"]) for s in steps])


def check(row):
    errors = []
    if not row["preserved"] or not row["calls"] == len(row["steps"]) == len(row["usage"]) == len(row["responses"]):
        errors.append("accounting")
    if row["id"] == "overflow" and row["arm"] == "full":
        if row["calls"] or row["status"] != "budget_exhausted":
            errors.append("input_limit")
    elif row["status"] != "awaiting_approval" or row["answers"] != [row["expected"]]:
        errors.append("answer")
    return errors


def summarize(rows):
    pending = {(c[0], arm) for c in CASES for arm in ("compact", "full")}
    pairs = {}
    for row in rows:
        key = row["id"], row["arm"]
        if (key not in pending or row["checksum"] != digest({k: v for k, v in row.items() if k != "checksum"})
                or row["errors"] != check(row)):
            raise ValueError("样本范围或内容不一致。")
        pending.remove(key)
        pairs.setdefault(key[0], {})[key[1]] = row
    if pending:
        raise ValueError("上下文对照不完整。")
    full, compact, paired = 0, 0, []
    for name, arms in pairs.items():
        a, b = arms["full"], arms["compact"]
        if a["snapshot"] != b["snapshot"]:
            raise ValueError("同一对的输入不一致。")
        if not a["calls"] or not b["calls"]:
            continue
        paired.append(name)
        # Compare the first real model request only, before model trajectories can diverge.
        full += a["usage"][0][0]
        compact += b["usage"][0][0]
    return dict(model=MODEL, fixed_prefix="read_file(F1)", pairs=paired, first_input_full=full,
                first_input_compact=compact, reduction_pct=round(100*(full-compact)/full, 2) if full else None,
                calls=sum(r["calls"] for r in rows),
                recall_with_original=sum(any(s["action"] == "recall" and s["inputs"] == ["R1"]
                                             for s in r["steps"]) for r in rows),
                failures=[[r["id"], r["arm"]] for r in rows if r["errors"]])


def verify(out):
    cases = {case[0]: case for case in CASES}
    rows = [json.loads(line) for line in (out / "samples.jsonl").read_text(encoding="utf-8").splitlines()]
    result = summarize(rows)
    for row in rows:
        with TemporaryDirectory() as folder:
            rebuilt = sample(Path(folder), None, cases[row["id"]], row["arm"] == "compact", archived=row)
        if any(row[key] != value for key, value in rebuilt.items()):
            raise ValueError("上下文投影或工具重放不一致。")
    if json.loads((out / "summary.json").read_text(encoding="utf-8")) != result:
        raise ValueError("对照组汇总不一致。")
    return result


def run(out):
    out.mkdir(parents=True, exist_ok=False)
    rows = []
    with local_model() as chat:
        for i, case in enumerate(CASES):
            for compact in ([False, True] if i % 2 == 0 else [True, False]):
                with TemporaryDirectory() as folder:
                    row = sample(Path(folder), chat, case, compact)
                row["errors"] = check(row)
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
    print(encode(run(args.out) if args.out else verify(args.verify)))
