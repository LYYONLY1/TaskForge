"""Cross-domain transfer smoke test, separate from the frozen sales/log suite."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .bench import atomic, encode, file_hash
from .bench_trial import Meter
from .local import MODEL, local_model
from .workflow import SimulatedStop, execute

SOURCE = Path("examples/ci.jsonl")
QUERIES = (
    ("哪些测试在同个版本里有时通过有时失败？", "find_unstable"),
    ("请按 P95 耗时从高到低排一下测试用例。", "rank_latency"),
    ("找一下结果不稳定的测试。", "find_unstable"),
    ("跑一遍需要多长时间？按最慢的用例排序。", "rank_latency"),
    ("找出重复跑时一会儿红一会儿绿的用例。", "find_unstable"),
    ("想优化流水线速度，优先排查哪些测试？", "rank_latency"),
)
EXPECTED = {
    "find_unstable": dict(metric="unstable", skipped=1, total=1, items=[
        dict(revision="v1", test="checkout", runs=3, failed=1)]),
    "rank_latency": dict(metric="latency", skipped=1, total=4, items=[
        dict(revision="v1", test="checkout", runs=3, p95_ms=830),
        dict(revision="v1", test="catalog", runs=2, p95_ms=640),
        dict(revision="v2", test="checkout", runs=2, p95_ms=230),
        dict(revision="v2", test="catalog", runs=1, p95_ms=140)]),
}


def trial(root, chat, question, expected):
    job = dict(mode="local", task="ci", source=SOURCE.read_bytes(), question=question)
    meter = Meter()
    model = chat.model_copy(update={"callbacks": [meter]})
    start = execute(root, "check", "start", job=job, pause_after=2, model=model)
    preview = execute(root, "check", "resume", model=model)
    steps = preview["steps"]
    path = root / "check/report.md"
    row = dict(tool=steps[-1]["tool"], proposed=steps[-1]["proposed"], result=preview["result"],
               preserved=start["status"] == "paused" and len(start["steps"]) == 2 and
               start["steps"] == steps[:2], usage=meter.usage, calls=meter.calls,
               approval=preview["status"] == "awaiting_approval" and not path.exists(),
               interrupted=False, verified=False)
    if row["approval"] and row["result"] == EXPECTED[expected]:
        try:
            execute(root, "check", "approve", stop_after_write=True)
        except SimulatedStop:
            row["interrupted"] = True
        before = path.stat()
        resumed = execute(root, "check", "resume")
        after = path.stat()
        row["verified"] = (resumed["publication"] == "verified_existing"
                           and path.read_bytes() == preview["preview"].encode()
                           and (before.st_ino, before.st_mtime_ns) == (after.st_ino, after.st_mtime_ns))
    else:
        execute(root, "check", "reject")
    return row


def summarize(rows):
    pending = {(i, repeat) for i in range(len(QUERIES)) for repeat in range(1, 4)}
    failures = []
    for row in rows:
        key = row["case"], row["repeat"]
        if key not in pending:
            raise ValueError("场景标识或轮次无效。")
        pending.remove(key)
        question, expected = QUERIES[row["case"]]
        if row["question"] != question:
            raise ValueError("场景问题发生变化。")
        if not (row["calls"] == len(row["usage"]) == 1 and all(row["usage"][0])
                and row["tool"] == row["proposed"] == expected and row["result"] == EXPECTED[expected]
                and all(row[k] is True for k in ("approval", "preserved", "interrupted", "verified"))):
            failures.append(list(key))
    if pending:
        raise ValueError("场景未完成。")
    return dict(model=MODEL, source=file_hash(SOURCE), cases=len(QUERIES), trials=len(rows),
                passed=len(rows) - len(failures), failures=failures)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    rows = []
    with local_model() as chat:
        for repeat in range(1, 4):
            for index, (question, expected) in enumerate(QUERIES):
                with TemporaryDirectory() as tmp:
                    row = trial(Path(tmp), chat, question, expected)
                row.update(case=index, repeat=repeat, question=question)
                rows.append(row)
                with (args.out / "samples.jsonl").open("a", encoding="utf-8", newline="\n") as stream:
                    stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    result = summarize(rows)
    atomic(args.out / "summary.json", encode(result))
    print(encode(result))
