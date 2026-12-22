"""Live suite runner. Atomic sample log is authoritative, reports are derived views."""

from collections import Counter
from dataclasses import asdict
from hashlib import file_digest, sha256
from importlib.metadata import version
import json
from pathlib import Path
import platform
import sys
from tempfile import NamedTemporaryFile

from filelock import FileLock

from . import bench_trial
from .bench_validation import count, identifier, labels, validate_trial
from .bench_cases import Case, GROUPS, logs, select, small
from .local import BINARY, MODEL, WEIGHTS, local_model


def digest(obj):
    return sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def file_hash(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def manifest(selected, repeats):
    if not 1 <= repeats <= 10:
        raise ValueError("轮次必须介于 1 和 10 之间。")
    specs = []
    for case in selected:
        value = asdict(case)
        value.update(id=case.id, goals=list(case.goals), source=sha256(case.source).hexdigest())
        specs.append(value)
    contract = dict(version=1, repeats=repeats, cases=specs, logs=sha256(logs()).hexdigest(),
                    small=sha256(small()).hexdigest(), model=MODEL, temperature=0,
                    weights=file_hash(WEIGHTS), engine=file_hash(BINARY),
                    evaluator={p: file_hash(Path(__file__).with_name(p))
                               for p in ("bench_cases.py", "bench_trial.py", "evaluate.py", "local.py")})
    runtime = {p.name: file_hash(p) for p in sorted(Path(__file__).parent.glob("*.py"))
               if not p.name.startswith("bench")}
    return dict(contract=contract, digest=digest(contract), runtime=digest(runtime),
                python=platform.python_version(), packages={p: version(p) for p in
                    ("deepagents", "langgraph", "langchain-core", "langchain-openai")})


def atomic(path, text):
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False, newline="\n") as stream:
        stream.write(text)
        temp = Path(stream.name)
    temp.replace(path)


def encode(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def inspect_rows(meta, rows, *, complete=True):
    spec = meta["contract"]
    if digest(spec) != meta["digest"] or not count(spec["version"]) or spec["version"] != 1:
        raise ValueError("评测契约摘要或版本不一致。")
    if not (identifier(spec["model"]) and isinstance(spec["cases"], list) and all(
            identifier(c["id"]) and c["suite"] in GROUPS and identifier(c["action"])
            and c["task"] in ("sales", "logs", "audit", "plan") and isinstance(c["question"], str)
            and labels(c["goals"]) for c in spec["cases"])):
        raise ValueError("评测清单字段无效。")
    groups = {c["id"]: c for c in spec["cases"]}
    if not groups or len(groups) != len(spec["cases"]) or not count(spec["repeats"], 1) or spec["repeats"] > 10:
        raise ValueError("题集为空、场景重复或轮次无效。")
    remaining = {(name, n) for name in groups for n in range(1, spec["repeats"] + 1)}
    for row in rows:
        key = (row["id"], row["repeat"])
        if not count(key[1], 1) or key not in remaining or row["suite"] != groups[key[0]]["suite"]:
            raise ValueError(f"场景或轮次不匹配，可能有重复样本 {key}。")
        if row["contract"] != meta["digest"] or row["checksum"] != digest({k: v for k, v in row.items() if k != "checksum"}):
            raise ValueError(f"样本与评测契约或校验值不匹配 {key}。")
        validate_trial(row, groups[key[0]])
        remaining.remove(key)
    if complete and remaining:
        raise ValueError(f"基准仍缺 {len(remaining)} 个样本，请先续跑。")
    return remaining


def read_results(folder, *, complete=True):
    try:
        meta = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        raw = folder / "samples.jsonl"
        rows = [json.loads(line) for line in raw.read_text(encoding="utf-8").splitlines()] if raw.exists() else []
        inspect_rows(meta, rows, complete=complete)
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("评测清单或样本格式损坏，已停止汇总。") from exc
    return meta, rows


def record(out, row, rows):
    row["checksum"] = digest(row)
    rows.append(row)
    atomic(out / "samples.jsonl", "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows))
    failures = ", ".join(row["errors"])
    label = f"{row['id']} · {row['arm']}" if "arm" in row else row["id"]
    message = f"{label} · 第 {row['repeat']} 轮 · {failures or '通过'} · {row['calls']} 次模型请求"
    with (out / "progress.md").open("a", encoding="utf-8") as stream:
        stream.write(f"\n- {message}\n")
        if failures:
            stream.write(f"  - 复盘时先查 {next(iter(row['errors']))}，再核对同一轮的工具轨迹和预期值。\n")
    print(len(rows), message, file=sys.stderr, flush=True)


def measure(out, selected, repeats=3, resume=False):
    meta = manifest(selected, repeats)
    out.mkdir(parents=True, exist_ok=resume)
    with FileLock(out / ".bench.lock", timeout=0):
        if resume:
            old, rows = read_results(out, complete=False)
            if old != meta:
                raise ValueError("题集、环境、实现或评测定义有变化，请使用新目录。")
        else:
            rows = []
            atomic(out / "manifest.json", encode(meta))
            atomic(out / "progress.md", "# 评测逐次记录\n\n仅记录已持久化的样本。完整性以原始样本重新核算。\n")
        remaining = inspect_rows(meta, rows, complete=False)
        if remaining:
            with local_model() as model:
                for n in range(1, repeats + 1):
                    for case in selected:
                        if (case.id, n) not in remaining:
                            continue
                        row = bench_trial.run_one(case, n, model, Path("var"))
                        row["contract"] = meta["digest"]
                        record(out, row, rows)
        inspect_rows(meta, rows)
    return meta, rows


def log_probes():
    """Fresh contrast set, kept out of both frozen 68-case contracts."""
    clean = b"t INFO ready\nt WARN busy\nt INFO sent\n"
    repeats = clean + b"t ERROR timeout\nt ERROR timeout\nt ERROR lost\n"
    for name, data, question, target, gold in [
        ("zero", clean, "请把相同的错误消息合并起来。", "errors", {}),
        ("lower", clean, "仅对 error 的具体消息做归类计数。", "errors", {}),
        ("empty", b"", "按报错内容分组统计。", "errors", {}),
        ("repeated", repeats, "请把ERROR消息按文本聚合。", "errors", {"timeout": 2, "lost": 1}),
        ("negative", clean, "不用按 ERROR 分组，我只想知道各级别有几条日志。", "levels", {"INFO": 2, "WARN": 1}),
        ("all", repeats, "统计 INFO、WARN、ERROR 各多少次。", "levels", {"INFO": 2, "WARN": 1, "ERROR": 3}),
        ("severity", repeats, "所有消息按严重性分组统计。", "levels", {"INFO": 2, "WARN": 1, "ERROR": 3}),
        ("empty-levels", b"", "按日志级别统计条数。", "levels", {}),
    ]:
        yield Case("probe-" + name, "core", "logs", question, (target,), data, {target: gold}, split="probe")


def register(commands):
    command = commands.add_parser("bench", help="统一能力评测，使用本机 Qwen 和隔离的合成数据")
    command.add_argument("--suite", choices=["smoke", "all", "logs-extra", *GROUPS], default="all")
    command.add_argument("--case", action="append", dest="ids", default=[], help="按场景 ID 过滤，可重复指定")
    command.add_argument("--out", type=Path)
    command.add_argument("--list", action="store_true")
    command.add_argument("--resume", action="store_true", help="只补未完成轮次，保留已记录失败")
    command.add_argument("--repeats", type=int, default=3, choices=range(1, 11))
    report = commands.add_parser("bench-report", help="离线复算报告，可选同契约基线")
    report.add_argument("out", type=Path)
    for cmd in (command, report):
        cmd.add_argument("--baseline", type=Path)
        cmd.add_argument("--strict", action="store_true", help="存在失败时返回退出码 2")


def run(args):
    if args.action == "bench":
        if args.suite == "logs-extra":
            selected = [c for c in log_probes() if not args.ids or c.id in args.ids]
            if not selected or set(args.ids) - {c.id for c in selected}:
                raise ValueError("未找到指定的追加日志场景。")
        else:
            selected = select(args.suite, args.ids)
        if args.list:
            return dict(count=len(selected), suites=dict(Counter(c.suite for c in selected)),
                        cases=[c.id for c in selected])
        if not args.out:
            raise ValueError("请指定 --out 评测目录。")
        measure(args.out, selected, args.repeats, args.resume)
    from .bench_report import publish
    return publish(args.out, args.baseline)
