"""Persist one task across runs. LangGraph workers never own the SQLite writer."""

import json
import operator
import sqlite3
from contextlib import closing, nullcontext
from hashlib import sha256
from time import perf_counter
from typing import Annotated, TypedDict
from uuid import uuid4

from langgraph.graph import START, END, StateGraph
from langgraph.types import Send

from . import plan_tools
from .context import BudgetExceeded
from .decision import Paused
from .local import MODEL, local_model
from .library import threshold_version
from .planner import TARGETS, compile_plan, fingerprints, normalize, select_goals


class Batch(TypedDict):
    items: list
    results: Annotated[list, operator.add]


def invoke(item):
    start = perf_counter()
    result = {"name": item["name"]}
    try:
        obs = plan_tools.perform(item["node"], item["source"], item["values"])
        result.update(data=obs.data, output=obs.brief, status="done")
    except Exception as error:
        # Do not persist arbitrary service errors that could include input data.
        reason = type(error).__name__
        if type(error) is ValueError and item["node"].transport == "local":
            reason = str(error)[:150]
        result.update(output={"error": reason}, status="blocked")
    result["tool_ms"] = round((perf_counter() - start) * 1000, 2)
    return {"results": [result]}


def workers():
    graph = StateGraph(Batch)
    graph.add_node("tool", invoke)
    graph.add_conditional_edges(START, lambda b: [Send("tool", item) for item in b["items"]])
    graph.add_edge("tool", END)
    return graph.compile()


def connect(folder):
    db = sqlite3.connect(folder / "plan.sqlite")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS task(id INTEGER PRIMARY KEY, snapshot TEXT);
        CREATE TABLE IF NOT EXISTS inputs(name TEXT PRIMARY KEY, data BLOB);
        CREATE TABLE IF NOT EXISTS results(key TEXT PRIMARY KEY, data TEXT);
    """)
    return db


def read(db):
    row = db.execute("SELECT snapshot FROM task WHERE id=1").fetchone()
    return json.loads(row[0]) if row else None


def save(db, state):
    db.execute("INSERT OR REPLACE INTO task VALUES(1,?)", (json.dumps(state, ensure_ascii=False),))


def public(state):
    return {k: v for k, v in state.items() if k != "steps"}


def progress(folder):
    if not (folder / "plan.sqlite").is_file():
        return {}
    with closing(sqlite3.connect((folder / "plan.sqlite").resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='task'").fetchone():
            return {}
        state = read(db)
    return {"plan": public(state), "steps": state["steps"]} if state else {}


def snapshot(db, state, inputs):
    for name, data in inputs.items():
        if not isinstance(data, bytes) or len(data) > 5_000_000:
            raise ValueError("单个输入快照需要在 5 MB 以内。")
        state["sources"][name] = sha256(data).hexdigest()
        db.execute("INSERT OR REPLACE INTO inputs VALUES(?,?)", (name, data))


def value(db, key):
    return json.loads(db.execute("SELECT data FROM results WHERE key=?", (key,)).fetchone()[0])


def refresh(db, state, reason=None):
    """Recompile from current evidence. Never use a previous input's region list or error count."""
    answers = {s["key"]: s for s in state["steps"] if s["status"] == "done"}
    goals = list(state["goals"])
    threshold = state["issues_at"]
    if threshold and "quality" not in goals:
        goals.append("quality")
    base = compile_plan(goals, mcp=state["mcp"])
    base_keys = fingerprints(base, state["sources"])
    regions = []
    if "regions" in goals and base_keys["sales"] in answers:
        regions = sorted(value(db, base_keys["sales"])["cents_by_region"])
        if len(regions) > 128:
            raise BudgetExceeded("地区数量超过单任务展开上限 128。")
    if threshold and "issues" not in goals and base_keys["quality"] in answers:
        counts = answers[base_keys["quality"]]["output"]
        if counts["invalid"] + counts["duplicate"] >= threshold:
            goals.append("issues")
    nodes = compile_plan(goals, regions=regions, mcp=state["mcp"])
    required = {n.source for n in nodes.values() if n.source}
    state["missing_inputs"] = sorted(required.intersection(state.get("missing_sources", [])))
    if state["missing_inputs"]:
        state["status"] = "blocked"
    keys = fingerprints(nodes, state["sources"])
    previous = state.get("nodes", {})
    old_keys = {name: n["key"] for name, n in previous.items()}
    if reason or keys != old_keys:
        changes = [reason] if reason else []
        if len(regions) != state.get("region_count", 0):
            changes.append(f"按当前输入展开 {len(regions)} 个地区复核")
        if "issues" in goals and "issues" not in state["goals"] and "issues" not in previous:
            changes.append(f"排除记录达到 {threshold} 条，追加异常明细")
        state["revision"] += 1
        state["events"].append(dict(
            revision=state["revision"], run=state["run"], wave=state["wave"],
            reason="，".join(changes) or "根据新结果更新依赖",
            added=[n for n in nodes if n not in previous],
            invalidated=[n for n in previous if old_keys[n] != keys.get(n)],
            reused=[n for n in nodes if keys[n] in answers],
        ))
    state.update(targets=goals, region_count=len(regions), nodes={})
    for name, node in nodes.items():
        done = answers.get(keys[name])
        state["nodes"][name] = dict(tool=node.tool, transport=node.transport, needs=list(node.needs),
                                    key=keys[name], status="done" if done else "pending",
                                    call_id=done["call_id"] if done else None)
    return nodes


def initialize(db, job, model):
    proposals, usage = [], None
    if job["mode"] == "local":
        with (nullcontext(model) if model is not None else local_model()) as chat:
            goals, proposals, usage = select_goals(chat, job["question"], job.get("memory"))
    else:
        goals = normalize(job.get("goals", list(TARGETS)))
    if job.get("issues_at") and any(
        p["negative"] and "issues" in (p["named"] or p["raw"]) for p in proposals
    ):
        raise ValueError("禁止提供异常明细与自动追加阈值冲突，请确认后重新规划。")
    state = dict(goals=goals, proposals=proposals, usage=usage, revision=0, run=0, wave=0,
                 model=MODEL if proposals else ("approved-replay" if job.get("skill") else "explicit"),
                 status="paused", events=[], steps=[],
                 sources={}, missing_sources=job.get("missing_sources", []),
                 using_examples=job.get("using_examples", False),
                 mcp=job.get("mcp", False), max_steps=job.get("max_steps", 64),
                 threshold_origin=job.get("threshold_origin", "explicit"),
                 threshold_version=job.get("threshold_version", 0),
                 issues_at=job.get("issues_at"))
    with db:
        snapshot(db, state, {"sales": job["source"], "logs": job["log_source"]})
        reason = "根据模型建议生成待确认计划" if proposals else "根据指定目标生成待确认计划"
        refresh(db, state, "根据已审核技能重新规划" if job.get("skill") else reason)
        save(db, state)
    return state


def revise(folder, revision, changes):
    if not changes or set(changes) - {"sales", "logs", "goals", "issues_at"}:
        raise ValueError("请指定要修改的目标、输入或阈值。")
    with closing(connect(folder)) as db, db:
        state = read(db)
        if not state or state["revision"] != revision:
            raise ValueError("计划版本已变化，请先查看 progress。")
        if "goals" in changes:
            state["goals"] = normalize(changes["goals"])
        if "issues_at" in changes:
            state["threshold_origin"] = "explicit"
            state["threshold_version"] = threshold_version(folder.parent)
            state["issues_at"] = changes["issues_at"]
            if state["issues_at"] is not None and state["issues_at"] < 1:
                raise ValueError("异常阈值必须为正整数。")
        inputs = {k: changes[k] for k in ("sales", "logs") if k in changes}
        if inputs and state.get("using_examples"):
            # Leaving demo mode invalidates the other fixture, including its cached results.
            state["using_examples"] = False
            state["missing_sources"] = sorted({"sales", "logs"} - inputs.keys())
            inputs.update({k: b"" for k in state["missing_sources"]})
        else:
            state["missing_sources"] = sorted(set(state.get("missing_sources", [])) - inputs.keys())
        snapshot(db, state, inputs)
        mark_interrupted(state)
        state.update(status="paused")
        refresh(db, state, "人工修订 " + "、".join(changes))
        save(db, state)


def mark_interrupted(state):
    for step in state["steps"]:
        if step["status"] == "in_progress":
            step.update(status="interrupted", output={"error": "上轮未提交结果，允许重试只读工具"})


def dispatch(db, state, nodes, names, graph, guard):
    state["wave"] += 1
    items, pending, cache = [], {}, {}
    for name in names:
        node, record = nodes[name], state["nodes"][name]
        for dep in node.needs:
            if dep not in cache:
                cache[dep] = value(db, state["nodes"][dep]["key"])
        source = b""
        if node.source:
            row = db.execute("SELECT data FROM inputs WHERE name=?", (node.source,)).fetchone()
            if not row or not isinstance(row[0], bytes) or sha256(row[0]).hexdigest() != state["sources"][node.source]:
                raise ValueError(f"{node.source} 输入快照校验失败，请用 revise 重新提供输入。")
            source = row[0]
        items.append(dict(name=name, node=node, source=source, values={d: cache[d] for d in node.needs}))
        record.update(status="in_progress", call_id=uuid4().hex)
        step = dict(step=len(state["steps"]) + 1, node=name, run=state["run"], wave=state["wave"],
                    revision=state["revision"], origin="dependency", choices=[node.tool],
                    context={"stage": "full"}, usage=None, ms=0, **record)
        state["steps"].append(step)
        pending[name] = step
    with db:
        save(db, state)
    for event in graph.stream({"items": items}, stream_mode="updates", config={"max_concurrency": 4}):
        result = event["tool"]["results"][0]
        name = result.pop("name")
        data = result.pop("data", None)
        step = pending[name]
        step.update(result)
        state["nodes"][name].update(status=step["status"])
        if guard:
            guard()
        with db:
            if data is not None:
                db.execute("INSERT INTO results VALUES(?,?)", (step["key"], json.dumps(data, ensure_ascii=False)))
            save(db, state)
    return [s for s in pending.values() if s["status"] == "blocked"]


def run_plan(folder, job, *, pause_after=None, model=None, guard=None):
    with closing(connect(folder)) as db:
        state = read(db)
        if state is None:
            initialize(db, job, model)
            raise Paused
        if state.get("missing_inputs"):
            raise Paused
        mark_interrupted(state)
        state.update(run=state["run"] + 1, status="running")
        start = len(state["steps"])
        graph = workers()
        reason = None
        while True:
            try:
                nodes = refresh(db, state, reason)
            except BudgetExceeded:
                state.update(status="budget_exhausted")
                with db:
                    save(db, state)
                raise
            reason = None
            records = state["nodes"]
            if records["report"]["status"] == "done":
                state.update(status="prepared")
                with db:
                    save(db, state)
                report = value(db, records["report"]["key"])
                figures = value(db, records["chart"]["key"]) if "chart" in records else {}
                return (dict(tool="compose_report", result=report["result"], model=state["model"],
                             usage=state["usage"], steps=state["steps"], plan=public(state)),
                        report["markdown"], figures)
            limit = state["max_steps"] - len(state["steps"])
            if limit <= 0:
                state.update(status="budget_exhausted")
                with db:
                    save(db, state)
                raise BudgetExceeded("已达到计划累计工具调用上限。")
            if pause_after is not None:
                limit = min(limit, pause_after - (len(state["steps"]) - start))
                if limit <= 0:
                    state.update(status="paused")
                    with db:
                        save(db, state)
                    raise Paused
            ready = [n for n, r in records.items() if r["status"] == "pending"
                     and all(records[d]["status"] == "done" for d in r["needs"])]
            if not ready:
                raise ValueError("没有满足依赖的待执行节点。")
            if guard:
                guard()
            errors = dispatch(db, state, nodes, ready[:min(4, limit)], graph, guard)
            # Any failed branch without an equivalent local implementation needs intervention.
            if any(s["node"] != "chart" or s["transport"] != "mcp" for s in errors):
                state.update(status="blocked")
                with db:
                    save(db, state)
                raise Paused
            if errors:
                state["mcp"] = False
                reason = "MCP 绘图失败，改用本地绘图"
