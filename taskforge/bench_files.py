"""Measure task answers separately from valid API calls. Only predefined synthetic probes."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from .bench import atomic, digest, encode, file_hash, record
from .bench_novel_cases import probes
from .bench_fresh_cases import fresh
from .bench_blind_cases import blind
from .bench_trial import Meter
from .local import MODEL, local_model
from .workflow import execute


class Recorder(Meter):
    def __init__(self):
        super().__init__()
        self.messages = []

    def on_llm_end(self, response, **kwargs):
        super().on_llm_end(response, **kwargs)
        self.messages.append(response.generations[0][0].message.content)


class Replay:
    """Only supply archived model outputs. No model weights, network or external files."""

    def __init__(self, row):
        self.messages = iter(zip(row["responses"], row["usage"], strict=True))

    def bind(self, **kw):
        return self

    def invoke(self, messages):
        try:
            raw, (a, b) = next(self.messages)
        except StopIteration:
            raise ValueError("缺少记录的模型输出。") from None
        return SimpleNamespace(content=raw, usage_metadata=dict(input_tokens=a, output_tokens=b, total_tokens=a+b))


def answers(preview):
    return [value.strip() for value in re.findall(r"^## R\d+\n\n(.*?)\n\n", preview, re.M | re.S)]


def trial(case, arm, chat, policy_version=3):
    job = dict(task="agent", workspace="files", mode="local", max_steps=8, guided=arm == "guided",
               question=case.question, source=json.dumps(case.files, ensure_ascii=False).encode(),
               policy_version=policy_version)
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        result = execute(root, "probe", "start", job=job, model=chat)
        unpublished = not (root / "probe/report.md").exists()
    steps = [dict(tool=s["tool"], choices=s["choices"], output=s["output"],
                  constraints=s["context"]["constraints"], stage=s["context"]["stage"],
                  offloaded=s["context"]["offloaded"]) for s in result["steps"]]
    return dict(id=case.name, arm=arm, category=case.category, question=case.question, source=sha256(job["source"]).hexdigest(),
                status=result["status"], reason=result.get("reason"), unpublished=unpublished,
                answers=answers(result.get("preview", "")), expected=list(case.answers), steps=steps)


def check(row):
    errors = []
    if not row["unpublished"]:
        errors.append("premature_write")
    if row["expected"]:
        if row["status"] != "awaiting_approval":
            errors.append("incomplete")
        elif sorted(row["answers"]) != sorted(row["expected"]):
            errors.append("wrong_answer")
    else:
        terms = re.findall(r"[A-Z]+-[0-9]+", row["question"])
        matched = False
        for s, raw in zip(row["steps"], row["responses"]):
            if s["tool"] == "search" and s["output"]["code"] == "no_match":
                matched |= json.loads(raw).get("query") in terms
        if (row["status"] != "blocked" or row["reason"] != "insufficient_evidence"
                or row["answers"] or not matched):
            errors.append("unverified_abstention")
    if (not row["steps"] or not len(row["usage"]) == len(row["responses"]) == len(row["steps"]) == row["calls"]
            or not all(a and b for a, b in row["usage"])):
        errors.append("meter")
    return errors


def suite_hash(factory):
    return file_hash(Path(__file__).with_name(factory.__module__.split(".")[-1] + ".py"))


def summarize(rows, factory=probes):
    result = dict(model=MODEL, suite=suite_hash(factory), arms={})
    for arm in ("unguided", "guided"):
        samples = [r for r in rows if r["arm"] == arm]
        failed = [r["id"] for r in samples if r["errors"]]
        steps = [s for r in samples for s in r["steps"]]
        result["arms"][arm] = dict(tasks=len(samples), passed=len(samples)-len(failed), failed=failed,
            calls=len(steps), multiple_tools=sum(len(set(s["choices"])-{"finish", "stop"}) > 1 for s in steps),
            constrained_tasks=sum(any(s["constraints"] for s in r["steps"]) for r in samples),
            correct_reports=sum(not r["errors"] and bool(r["expected"]) for r in samples),
            correct_abstentions=sum(not r["errors"] and not r["expected"] for r in samples),
            input_tokens=sum(a for r in samples for a, _ in r["usage"]),
            output_tokens=sum(b for r in samples for _, b in r["usage"]))
    return result


def verify(out):
    saved = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    factory = next((f for f in (probes, fresh, blind) if saved["suite"] == suite_hash(f)), None)
    if factory is None:
        raise ValueError("场景版本已改变。")
    pending = {(c.name, a): c for c in factory() for a in ("unguided", "guided")}
    rows = [json.loads(s) for s in (out / "samples.jsonl").read_text(encoding="utf-8").splitlines()]
    for row in rows:
        key = row["id"], row["arm"]
        if key not in pending or digest({k: v for k, v in row.items() if k != "checksum"}) != row["checksum"]:
            raise ValueError("样本重复、未知或发生变化。")
        replay = trial(pending.pop(key), row["arm"], Replay(row), row.get("policy_version", 1))
        if any(row[k] != v for k, v in replay.items()) or check(row) != row["errors"]:
            raise ValueError(f"重新执行工具时结果不一致 {key}。")
    result = summarize(rows, factory)
    if pending or saved != result:
        raise ValueError("样本缺失或汇总不符。")
    return result


def evaluate(out, factory=probes):
    out.mkdir(parents=True, exist_ok=False)
    rows = []
    with local_model() as chat:
        for index, case in enumerate(factory()):
            order = ("unguided", "guided") if index % 2 == 0 else ("guided", "unguided")
            for arm in order:
                meter = Recorder()
                row = trial(case, arm, chat.model_copy(update={"callbacks": [meter]}))
                row.update(calls=meter.calls, usage=meter.usage, responses=meter.messages, repeat=1, policy_version=3)
                row.update(errors=check(row))
                record(out, row, rows)
    atomic(out / "summary.json", encode(summarize(rows, factory)))
    return verify(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", type=Path)
    group.add_argument("--verify", type=Path)
    suite = parser.add_mutually_exclusive_group()
    suite.add_argument("--fresh", action="store_true", help="运行第二批新任务")
    suite.add_argument("--blind", action="store_true", help="运行最终留出任务")
    args = parser.parse_args()
    factory = blind if args.blind else (fresh if args.fresh else probes)
    print(encode(evaluate(args.out, factory) if args.out else verify(args.verify)))
