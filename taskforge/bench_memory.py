"""Two separate experiments: memory relevance, then preview correctness with local Qwen."""

import argparse
from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from . import memory_search
from .bench import atomic, digest, encode, file_hash
from .bench_cases import logs, plan_case
from .bench_trial import Meter, rendered
from .library import note, recall, search
from .local import MODEL, WEIGHTS, local_model
from .workflow import execute

CASES = Path("evals/memory/cases.json")
METHODS = ("keyword", "bm25", "vector", "hybrid")
ARMS = ("off", "keyword", "hybrid")


def fixtures(split):
    spec = json.loads(CASES.read_text(encoding="utf-8"))
    if split == "challenge":
        spec.update(json.loads(CASES.with_name("challenge.json").read_text(encoding="utf-8")))
    return spec


def seed(root, spec):
    for name, keyword, value in spec["notes"]:
        note(root, name, value, task="plan", keyword=keyword)


def retrieve(root, question, method):
    if method == "keyword":
        return recall(root, "plan", question)
    out = search(root, "plan", question, method=method)
    if out["memory_search"]["used"] != method:
        raise RuntimeError("未能启动指定检索方法，停止实验。请检查 BGE 权重和可选依赖。")
    return out["memory"]


def ranking_trial(root, question):
    results = {arm: retrieve(root, question, arm) for arm in METHODS}
    results["eligible"] = [x for x in results["hybrid"] if memory_search.eligible(x)]
    return {arm: [x["name"] for x in items] for arm, items in results.items()}


def plan_trial(root, case, arm, chat):
    meter = Meter()
    model = chat.model_copy(update={"callbacks": [meter]})
    job = dict(task="plan", mode="local", source=case.source, log_source=logs(),
               question=case.question, recall=arm == "keyword", hybrid_memory=arm == "hybrid")
    try:
        first = execute(root, "run", "start", job=job, model=model)
        if arm == "hybrid" and first["memory_search"]["used"] != "hybrid":
            raise RuntimeError("向量服务未启用，不能计入混合组。")
        view = execute(root, "run", "resume")
        plan = first["plan"]
        result = dict(goals=plan["goals"], proposals=plan["proposals"],
                      recalled=[x["name"] for x in first["memory"]],
                      preview=view["status"] == "awaiting_approval",
                      facts=view.get("result") == case.gold, markdown=rendered(case, view.get("preview", "")),
                      unpublished=not any((root / "run" / name).exists() for name in ("report.md", "sales.svg")))
    except ValueError as exc:
        result = dict(error=type(exc).__name__, goals=[])
    if not meter.calls or meter.calls != len(meter.usage) or not all(a and b for a, b in meter.usage):
        raise RuntimeError("没有完整的模型用量，停止实验。")
    return dict(result, calls=meter.calls, usage=meter.usage)


def summarize(spec, split, rows, *, gated=True):
    ranked, plans = spec[split], spec["plan_" + split]
    expected = {("rank", i): item for i, item in enumerate(ranked)}
    expected.update({("plan", i): item for i, item in enumerate(plans)})
    methods = (*METHODS, "eligible") if gated else METHODS
    stats = {arm: Counter() for arm in methods}
    downstream = {arm: Counter() for arm in ARMS}
    names = {name for name, _, _ in spec["notes"]}
    for row in rows:
        kind, i = row["kind"], row["index"]
        if (kind, i) not in expected:
            raise ValueError("样本重复或不属于本组。")
        question, *labels = expected.pop((kind, i))
        if row["question"] != question or set(row["arms"]) != set(methods if kind == "rank" else ARMS):
            raise ValueError("问题或实验组不匹配。")
        gold = set(labels) - {None}
        for arm, output in row["arms"].items():
            if kind == "rank":
                if not isinstance(output, list) or len(output) != len(set(output)) or len(output) > 3 or set(output) - names:
                    raise ValueError("排名记录损坏。")
                hit = gold.intersection(output)
                s = stats[arm]
                s.update(relevant=len(gold), found=len(hit), retrieved=len(output),
                         exact=int(set(output) == gold), negatives=int(not gold),
                         false_positive=int(not gold and bool(output)), positives=int(bool(gold)),
                         top1=int(bool(output) and output[0] in gold))
            else:
                usage = output["usage"]
                if (type(output["calls"]) is not int or not usage or output["calls"] != len(usage)
                        or any(len(pair) != 2 or not all(type(n) is int and n > 0 for n in pair)
                               for pair in usage)):
                    raise ValueError("模型调用用量不完整。")
                valid = "error" not in output and set(output["goals"]) == gold and all(
                    output.get(k) is True for k in ("preview", "facts", "markdown", "unpublished"))
                downstream[arm].update(passed=int(valid), calls=len(usage), input_tokens=sum(a for a, _ in usage))
    if expected:
        raise ValueError("缺少样本，不能计算指标。")
    for s in stats.values():
        s["recall_at_3"] = round(s["found"] / s["relevant"], 4)
        s["precision"] = round(s["found"] / max(s["retrieved"], 1), 4)
    return dict(ranking_queries=len(ranked), plan_queries=len(plans), retrieval=stats, preview=downstream)


def measure(folder, split):
    spec = fixtures(split)
    meta = dict(split=split, cases=digest(spec), encoder=memory_search.MODEL, gated=True,
                inject_both=memory_search.INJECT_BOTH, inject_dense=memory_search.INJECT_DENSE,
                encoder_sha256=file_hash(memory_search.WEIGHTS / "model_optimized.onnx"),
                model=MODEL, model_sha256=file_hash(WEIGHTS), minimum=memory_search.MIN_SIMILARITY,
                gap=memory_search.TOP_GAP, rrf_k=memory_search.RRF_K,
                code={f: file_hash(Path(__file__).with_name(f + ".py")) for f in
                      ("bench_memory", "memory_search", "library", "planner", "experience", "workflow")})
    folder.mkdir(parents=True, exist_ok=False)
    atomic(folder / "manifest.json", encode(meta))
    rows = []

    def record(kind, i, question, arms):
        row = dict(kind=kind, index=i, question=question, arms=arms)
        rows.append(row)
        with (folder / "samples.jsonl").open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")

    with TemporaryDirectory() as tmp:
        seed(Path(tmp), spec)
        for i, (question, *_) in enumerate(spec[split]):
            record("rank", i, question, ranking_trial(Path(tmp), question))
    with local_model() as chat:
        for i, (question, *goals) in enumerate(spec["plan_" + split]):
            case = plan_case("plan", str(i), question, goals)
            arms = {}
            start = i % len(ARMS)
            for arm in ARMS[start:] + ARMS[:start]:
                with TemporaryDirectory() as tmp:
                    seed(Path(tmp), spec)
                    arms[arm] = plan_trial(Path(tmp), case, arm, chat)
            record("plan", i, question, arms)
    result = summarize(spec, split, rows)
    atomic(folder / "summary.json", encode(result))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="本地记忆检索与独立规划对照")
    parser.add_argument("--split", choices=("development", "holdout", "challenge"), required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(encode(measure(args.out, args.split)))
