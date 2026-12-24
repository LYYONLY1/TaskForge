"""Build validated jobs from a small catalogue. Never accept server paths from the browser."""

import json
from pathlib import Path

from .file_tools import FileWorkspace, snapshot
from .investigation import example
from .planner import SAMPLE_GOAL
from .tools import REGISTRY

EXAMPLES = Path("examples")
PRESETS = {
    "investigation": ("跨表工单调查", "查工单影响、负责人和累计耗时，先找负责人。", "工单、排班、团队与工时", 900),
    "files": ("文件问答", "两份运行记录的 seconds 合计是多少？只给出最终总秒数。", "bench-a.csv + bench-b.csv", 455),
    "plan": ("长任务规划", SAMPLE_GOAL, "branches.csv + service.txt", 900),
    **{name: (title, REGISTRY[name].question, REGISTRY[name].sample, 300 if name == "audit" else 900)
       for name, title in (("audit", "报表审计"), ("sales", "销售汇总"), ("logs", "日志分析"), ("ci", "CI 测试分析"))},
}


def file_source(items):
    if not isinstance(items, list) or len(items) > 8:
        raise ValueError("最多选择 8 份文件。")
    if not items:
        return snapshot([EXAMPLES / "files" / name for name in ("bench-a.csv", "bench-b.csv")])
    data, names = {}, set()
    for item in items:
        if not isinstance(item, dict) or set(item) != {"name", "text"}:
            raise ValueError("请上传文件内容。")
        name = item["name"]
        if not isinstance(name, str) or not isinstance(item["text"], str) or name.casefold() in names:
            raise ValueError("请检查文件名与内容，不能重名。")
        names.add(name.casefold())
        data[name] = item["text"]
    source = json.dumps(data, ensure_ascii=False).encode()
    if len(source) > 5_000_000:
        raise ValueError("输入快照超过 5 MB。")
    FileWorkspace(source)
    return source


def build_job(args, modes):
    kind, mode = args.get("kind"), args.get("mode")
    if not isinstance(kind, str) or kind not in PRESETS or mode not in modes:
        raise ValueError("当前环境不支持此任务或模型。")
    _, default, _, budget = PRESETS[kind]
    text = args.get("question", default)
    if not isinstance(text, str) or not text.strip() or len(text) > 256:
        raise ValueError("问题需包含 1～256 个字符。")
    if mode == "demo" and text != default:
        raise ValueError("固定流程只接受预设问题，请选择模型后编辑。")
    if mode == "codex" and kind not in REGISTRY:
        raise ValueError("Codex CLI 仅支持短任务。")
    if kind != "files" and args.get("files"):
        raise ValueError("只有文件问答接收上传数据。")
    target = args.get("budget", budget)
    if type(target) is not int or not 1 <= target <= 3520:
        raise ValueError("上下文软目标范围为 1～3520。")
    job = dict(question=text.strip(), mode=mode, task=kind, recall=args.get("recall") is True)
    if mode != "local" and job["recall"]:
        raise ValueError("记忆召回需要本地模型。")
    if args.get("skill"):
        if mode != "demo" or kind not in (*REGISTRY, "plan") or not isinstance(args["skill"], str):
            raise ValueError("技能需要使用对应任务的固定流程。")
        job["skill_name"] = args["skill"]
    if kind == "plan":
        return dict(job, source=(EXAMPLES / "branches.csv").read_bytes(), using_examples=True,
                    max_steps=64, log_source=(EXAMPLES / "service.txt").read_bytes())
    job.update(context_budget=target, compact=args.get("compact") is not False)
    if kind == "files":
        if mode != "local":
            raise ValueError("文件问答需要本地 Qwen。")
        return dict(job, task="agent", workspace="files", source=file_source(args.get("files", [])),
                    max_steps=16)
    if kind == "investigation":
        return dict(job, task="agent", source=example(), max_steps=16)
    return dict(job, max_steps=8, source=(EXAMPLES / REGISTRY[kind].sample).read_bytes())


def public_view(run):
    """Omit database internals, raw prompts, host paths, uploaded files and provider configuration."""
    result = {key: run[key] for key in ("task", "status", "question", "mode", "run_id", "reason", "preview",
                                          "files", "memory", "warning", "reflection", "publication") if key in run}
    fields = ("step", "tool", "status", "origin", "ms", "tool_ms", "output", "action", "forecast",
              "proposed", "transport", "choices", "wave", "node", "revision", "context", "usage", "file")
    result["steps"] = [{k: s[k] for k in fields if k in s} for s in run.get("steps", [])]
    if "plan" in run:
        result["plan"] = {k: run["plan"].get(k) for k in ("goals", "usage", "revision", "wave")}
    return result
