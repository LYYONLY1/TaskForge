"""One SQLite graph thread per task, with a durable approval before publication."""

import hashlib
import os
import sqlite3
from contextvars import Context
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TypedDict

from filelock import FileLock
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from .context import BudgetExceeded
from .agent_loop import progress as agent_progress, run_agent
from .investigation import Investigation
from .file_tools import FileWorkspace
from .library import for_inference, recall, reflect, reflection, skill, threshold_version, validate_name
from .decision import Paused, run_analysis, saved_trace
from .plan_runtime import run_plan, progress, revise
from .planner import normalize
from .paths import check_run
from .tools import REGISTRY


class SimulatedStop(Exception):
    """A deliberate interruption between filesystem publication and graph commit."""


class Job(TypedDict, total=False):
    workspace: str
    guided: bool
    policy_version: int
    mode: str
    question: str
    source: bytes
    log_source: bytes
    missing_sources: list[str]
    using_examples: bool
    goals: list[str]
    issues_at: int | None
    threshold_origin: str
    threshold_version: int
    task: str
    mcp: bool
    context_budget: int
    english_details: bool
    verify_format: bool
    audit_detail_history: bool
    compact: bool
    max_steps: int
    token_limit: int
    memory: list
    memory_search: dict
    skill: dict
    figures: dict
    figure_digests: dict
    reason: str
    analysis: dict
    preview: str
    digest: str
    status: str
    approved: bool
    publication: str


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def review(state: Job) -> dict:
    decision = interrupt({"report": state["preview"], "sha256": state["digest"],
                          "figures": state.get("figure_digests", {})})
    if decision not in ("approve", "reject"):
        raise ValueError("审批动作无效。")
    return {"approved": decision == "approve", "status": "approved" if decision == "approve" else "rejected"}


def matches(path: Path, digest: str) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest() == digest


def link_once(path: Path, payload: bytes):
    # The final name appears atomically. Never overwrite a concurrent writer.
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        pending = Path(tmp.name)
        try:
            tmp.write(payload)
            tmp.flush()
            os.fsync(tmp.fileno())
        except BaseException:
            tmp.close()
            pending.unlink(missing_ok=True)
            raise
    try:
        os.link(pending, path)
    except FileExistsError:
        pass
    finally:
        pending.unlink(missing_ok=True)


def manifest(state):
    figures = state.get("figure_digests", {})
    if set(figures) - {"sales.svg"}:
        raise ValueError("导出文件不在允许名单内。")
    return {"report.md": state["digest"], **figures}


def publish(folder: Path, state: Job, stop_after_write: bool) -> dict:
    if not state.get("approved"):
        raise ValueError("尚未授权导出。")
    contents = {"report.md": state["preview"], **state.get("figures", {})}
    hashes = manifest(state)
    if {name: sha(data) for name, data in contents.items()} != hashes:
        return {"status": "manual_review", "publication": "preview_mismatch"}
    existing = set()
    conflict = {"status": "manual_review", "publication": "file_mismatch"}
    for name, digest in hashes.items():
        path = folder / name
        if path.exists() or path.is_symlink():
            if not matches(path, digest):
                return conflict
            existing.add(name)
    for name, digest in hashes.items():
        if name not in existing:
            link_once(folder / name, contents[name].encode("utf-8"))
        if not matches(folder / name, digest):
            return conflict
    if stop_after_write and len(existing) < len(hashes):
        raise SimulatedStop("文件已经写出，尚未登记完成状态。")
    return {"status": "completed", "publication": "verified_existing" if existing else "created"}


def build_graph(folder: Path, saver, stop_after_write: bool, pause_after, model, guard):
    def prepare(state: Job):
        # The tool loop owns its checkpoint namespace independently of the approval graph.
        try:
            if state.get("task") == "agent":
                workspace = FileWorkspace if state.get("workspace") == "files" else Investigation
                analysis, preview, figures = Context().run(
                    run_agent, folder, state, workspace(state["source"]),
                    pause_after=pause_after, model=model, guard=guard,
                )
            elif state.get("task") == "plan":
                analysis, preview, figures = Context().run(
                    run_plan, folder, state, pause_after=pause_after, model=model, guard=guard,
                )
            else:
                analysis, preview, figures = Context().run(
                    run_analysis, folder, state, pause_after=pause_after, model=model,
                )
        except BudgetExceeded as exc:
            return {"status": "budget_exhausted", "reason": str(exc)}
        if guard:
            guard()
        return {
            "analysis": analysis, "preview": preview, "status": "awaiting_approval",
            "digest": sha(preview), "figures": figures,
            "figure_digests": {name: sha(data) for name, data in figures.items()},
        }

    def export(state: Job):
        return publish(folder, state, stop_after_write)

    graph = StateGraph(Job)
    graph.add_node("prepare", prepare)
    graph.add_node("review", review)
    graph.add_node("export", export)
    graph.add_edge(START, "prepare")
    graph.add_conditional_edges("prepare", lambda state: "review" if state.get("analysis") else END)
    graph.add_conditional_edges("review", lambda state: "export" if state["approved"] else END)
    graph.add_edge("export", END)
    return graph.compile(checkpointer=saver)


def describe(folder: Path, snapshot) -> dict:
    state = snapshot.values
    report = folder / "report.md"
    summary = {"run_id": folder.name, "status": state.get("status", "pending"),
               "next": list(snapshot.next), "mode": state["mode"], "question": state["question"]}
    summary.update(task=state.get("task", "sales"), memory=state.get("memory", []), skill=state.get("skill"))
    if "memory_search" in state:
        summary["memory_search"] = state["memory_search"]
    if "analysis" in state:
        summary.update(state["analysis"])
        summary["sha256"] = state["digest"]
        summary["files"] = manifest(state)
    else:
        if state.get("task") == "agent":
            summary["steps"] = []
            summary.update(agent_progress(folder))
            if reason := summary.get("agent", {}).get("reason"):
                summary["reason"] = reason
        elif state.get("task") == "plan":
            summary["steps"] = []
            summary.update(progress(folder))
            if missing := summary.get("plan", {}).get("missing_inputs"):
                flags = " ".join("--input" if name == "sales" else "--log-input" for name in missing)
                summary["reason"] = f"缺少输入，请用 revise 补充 {flags}。"
        else:
            summary["steps"] = saved_trace(folder, state)
        if "reason" in state:
            summary["reason"] = state["reason"]
        elif snapshot.next:
            stage = summary.get("agent", summary.get("plan", {})).get("status")
            summary["status"] = "blocked" if stage == "blocked" else "paused"
            if stage == "running":
                summary["status"] = "interrupted"
            if any(t.error and "Paused(" not in t.error for t in snapshot.tasks):
                summary["status"] = "interrupted"
    if summary["status"] == "awaiting_approval":
        summary["preview"] = state["preview"]
    if "publication" in state:
        summary["publication"] = state["publication"]
    if summary["status"] == "completed":
        if all(matches(folder / name, digest) for name, digest in manifest(state).items()):
            summary["report"] = str(report)
        else:
            summary.update(status="manual_review", publication="file_changed_or_missing")
    return summary


def learn(root, outcome, use_model, model):
    if outcome["status"] == "completed":
        try:
            outcome["reflection"] = reflect(root, outcome, use_model=use_model, model=model)
        except (sqlite3.Error, ValueError, OSError, KeyError, TypeError) as error:
            # A failed optional memory write must never cause another publication.
            outcome["warning"] = f"已完成导出，反思未写入（{type(error).__name__}）。可用 reflect 重试。"
    return outcome


def execute(root: Path, run_id: str, action: str, *, job: Job | None = None,
            stop_after_write=False, pause_after=None, model=None, switch_mode=None, guard=None,
            revision=None, changes=None, reflect_model=False, reviewer=None):
    validate_name(run_id)
    directory = root / run_id
    check_run(directory)
    database = directory / "state.sqlite"
    if action in ("start", "park"):
        if not job or job.get("mode") not in ("local", "demo", "codex"):
            raise ValueError("请提供有效的运行配置。")
        if not isinstance(job.get("source"), bytes) or len(job["source"]) > 5_000_000:
            raise ValueError("输入快照需要在 5 MB 以内。")
        if not job.get("question", "").strip():
            raise ValueError("请提供任务问题。")
        planning = job.get("task") == "plan"
        investigating = job.get("task") == "agent"
        limit = 128 if planning else (40 if investigating else 20)
        if not 1 <= job.get("max_steps", 8) <= limit or not 1 <= job.get("context_budget", 900) <= 3520:
            raise ValueError(f"轮次范围为 1～{limit}，上下文软预算范围为 1～3520。")
        allowed = {"source", "mode", "task", "question", "mcp", "max_steps", "hybrid_memory"}
        if investigating:
            allowed = {"source", "mode", "task", "question", "max_steps", "token_limit", "recall",
                       "context_budget", "compact"}
            if (type(job.get("token_limit", 1)) is not int or job.get("token_limit", 1) < 1
                    or ("token_limit" in job and job["mode"] != "local")):
                raise ValueError("累计 Token 阈值只适用于 local 且必须为正整数。")
            if job["mode"] == "codex" or len(job["question"]) > 256:
                raise ValueError("调查模式支持 demo 和 local，问题最多 256 字符。")
            if job.get("workspace") == "files":
                if job["mode"] != "local":
                    raise ValueError("自然语言文件任务需要 local 模式。")
                allowed.update({"workspace", "guided", "policy_version"})
                if job.get("policy_version", 3) not in (1, 2, 3):
                    raise ValueError("文件工具约束版本无效。")
                FileWorkspace(job["source"])
            else:
                Investigation(job["source"])
        elif planning:
            allowed.update({"log_source", "goals", "issues_at", "skill_name", "recall", "reuse_threshold",
                            "missing_sources", "using_examples"})
            if set(job.get("missing_sources", ())) - {"sales", "logs"}:
                raise ValueError("输入类型无效。")
            if job["mode"] == "codex" or (job["mode"] == "local" and "goals" in job):
                raise ValueError("规划支持本地模型或显式目标，请选择其中一种。")
            if not isinstance(job.get("log_source"), bytes) or len(job["log_source"]) > 5_000_000:
                raise ValueError("日志快照需要在 5 MB 以内。")
            if "goals" in job:
                normalize(job["goals"])
            if job.get("issues_at") is not None and job["issues_at"] < 1:
                raise ValueError("异常阈值必须为正整数。")
        else:
            allowed.update({"compact", "context_budget", "recall", "skill_name", "english_details",
                            "verify_format", "audit_detail_history"})
        if set(job) - allowed:
            raise ValueError("任务包含不允许从外部设置的字段。")
        job = dict(job)
        task = job.get("task", "sales")
        if task not in ("plan", "agent") and task not in REGISTRY:
            raise ValueError("任务类型无效。")
        if not planning and job.get("mcp") and not REGISTRY[task].chart:
            raise ValueError("此任务不支持 MCP 绘图。")
        reuse = job.pop("reuse_threshold", False)
        hybrid = job.pop("hybrid_memory", False)
        if job.pop("recall", False) or reuse or hybrid:
            if (job["mode"] != "local" and not planning) or job.get("skill_name"):
                raise ValueError("记忆只在本地推理时使用。")
            if hybrid:
                if job["mode"] != "local":
                    raise ValueError("混合记忆只在本地推理时使用。")
                job.update(for_inference(root, task, job["question"], threshold=reuse))
            else:
                job["memory"] = recall(root, task, job["question"], threshold=reuse)
            if reuse:
                if "issues_at" in job:
                    raise ValueError("请在新阈值与历史阈值之间选择一种。")
                job["issues_at"] = next((m["parameter"] for m in job["memory"] if m.get("topic") == "threshold"), None)
                if not job["issues_at"]:
                    raise ValueError("没有可复用的异常阈值，请手动指定。")
        if name := job.pop("skill_name", None):
            if planning and ("goals" in job or "issues_at" in job or job["mode"] != "demo"):
                raise ValueError("动态技能已定义目标和阈值，不可叠加其他规划选项。")
            job["skill"] = skill(root, "load", name, task=task)
            if planning:
                recipe = job["skill"]["recipe"]
                job.update(goals=recipe["goals"], issues_at=recipe["issues_at"])
            job["question"] = f"执行已审核的流程 {name}，针对本次输入重新计算。"
        if planning:
            job["threshold_origin"] = "skill" if job.get("skill") else ("memory" if reuse else "explicit")
            job["threshold_version"] = threshold_version(root)
        try:
            directory.mkdir(parents=True)
        except FileExistsError:
            raise ValueError(f"任务 {run_id} 已存在，请查看 status 或更换任务 ID。") from None
    elif not database.is_file():
        raise ValueError("未找到任务。")
    if action == "progress":
        if data := agent_progress(directory):
            return {"run_id": run_id, "status": data["agent"]["status"], "agent": data["agent"]}
        data = progress(directory)
        if not data:
            raise ValueError("当前任务没有已保存的长任务计划。")
        return {"run_id": run_id, "status": data["plan"]["status"], "plan": data["plan"]}
    config = {"configurable": {"thread_id": run_id}}
    with FileLock(directory / "run.lock", timeout=3), SqliteSaver.from_conn_string(str(database)) as saver:
        graph = build_graph(directory, saver, stop_after_write, pause_after, model, guard)
        state = graph.get_state(config)
        if action in ("start", "park"):
            payload = job
        elif not state.values:
            raise ValueError("该任务尚未保存初始状态。")
        elif action == "reflect":
            outcome = describe(directory, state)
            if outcome["status"] != "completed":
                raise ValueError("只对已经完成并通过导出核验的任务进行反思。")
            return learn(root, outcome, reflect_model, reviewer)
        elif action in ("status", "trace"):
            summary = describe(directory, state)
            if summary["status"] == "completed" and (root / ".library.sqlite").exists():
                try:
                    summary["reflection"] = reflection(root, run_id)
                except sqlite3.Error:
                    summary["warning"] = "无法读取反思记录，报告仍可核验。"
            if action == "trace":
                history = list(graph.get_state_history(config))
                summary["checkpoints"] = [
                    {"time": s.created_at, "status": s.values.get("status", "started"), "next": list(s.next)}
                    for s in reversed(history) if s.values
                ]
            return summary
        elif action == "revise":
            if state.values.get("task") != "plan" or state.next != ("prepare",):
                raise ValueError("只能修改尚未生成待审批报告的长任务。")
            if state.values.get("skill") and set(changes or {}) - {"sales", "logs"}:
                raise ValueError("技能执行只允许更换输入。修改目标或阈值请创建新计划。")
            revise(directory, revision, changes)
            return describe(directory, state)
        elif action in ("approve", "reject"):
            if state.next != ("review",) or not state.interrupts:
                raise ValueError("当前没有待审批的报告。")
            payload = Command(resume=action)
        elif action == "work":
            if guard is None:
                raise ValueError("未持有租约。")
            guard()
            if state.next != ("prepare",):
                return describe(directory, state)
            payload = None
        elif action == "resume":
            if switch_mode is not None and state.values.get("task") == "agent":
                raise ValueError("调查任务请沿用已保存的决策方式，恢复时省略 --mode。")
            if switch_mode is not None and state.values.get("task") == "plan":
                raise ValueError("已保存的规划无需切换模型，请直接恢复或修订目标。")
            if switch_mode is not None and switch_mode != state.values["mode"]:
                if switch_mode not in ("local", "codex"):
                    raise ValueError("恢复时只能切换为 local 或 codex。")
                if state.next != ("prepare",) or state.values.get("skill"):
                    raise ValueError("当前没有可切换模型的分析步骤，已审批或已完成的任务不能修改。")
                steps = saved_trace(directory, state.values)
                if any(s["origin"] != "dependency" for s in steps) and state.values.get("task") != "audit":
                    raise ValueError("模型已完成选择，原样恢复即可。")
                graph.update_state(config, {"mode": switch_mode}, as_node=START)
            if state.interrupts or not state.next:
                return learn(root, describe(directory, state), reflect_model, reviewer)
            payload = None
        else:
            raise ValueError("未知动作。")
        try:
            graph.invoke(payload, config, durability="sync",
                         interrupt_before=["prepare"] if action == "park" else None)
        except Paused:
            pass
        outcome = describe(directory, graph.get_state(config))
        return learn(root, outcome, reflect_model, reviewer)
