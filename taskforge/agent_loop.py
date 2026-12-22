"""Bounded observe/decide/act/verify loop. Durable decisions precede read-only effects."""

import json
import sqlite3
from contextlib import ExitStack, closing
from time import perf_counter
from typing import Protocol
from uuid import uuid4

from . import agent_policy as policy
from .context import Budget, BudgetExceeded
from .decision import Paused
from .local import local_model

STALL_LIMIT = 3


class Workspace(Protocol):
    """Read-only capabilities provided by the host, never selected by importing model text."""

    digest: str
    seed: dict
    needs: list[str]
    alias: dict[str, str]
    catalog: dict
    instructions: str

    def describe(self) -> dict: ...
    def missing(self, facts) -> list[str]: ...
    def options(self, facts, tried) -> dict[str, list[str]]: ...
    def invoke(self, action, facts): ...
    def accept(self, action, observation, facts, call_id) -> tuple[str, dict]: ...
    def verify(self, facts) -> str: ...
    def report(self, facts) -> str: ...


def save(db, state):
    with db:
        db.execute("INSERT OR REPLACE INTO checkpoint VALUES (1, ?)", (json.dumps(state, ensure_ascii=False),))


def load(db):
    row = db.execute("SELECT payload FROM checkpoint WHERE id=1").fetchone()
    return json.loads(row[0]) if row else None


def summary(state):
    return dict(steps=state["steps"], agent={
        k: state[k] for k in ("status", "limit", "revision", "events", "forecast", "reason", "pending",
                              "missing", "evidence", "snapshot", "stalled", "tokens", "token_limit")})


def progress(directory):
    path = directory / "agent.sqlite"
    if not path.is_file():
        return {}
    with closing(sqlite3.connect(path)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='checkpoint'").fetchone():
            return {}
        state = load(db)
        return summary(state) if state else {}


def begin(env, limit, token_limit):
    return dict(status="running", snapshot=env.digest, limit=limit, steps=[], tried={}, facts=dict(env.seed),
                early_finish=False, stalled=0, revision=0, events=[], forecast="observe", pending=None,
                tokens=0, token_limit=token_limit, transient={},
                reason=None, missing=[env.alias[k] for k in env.needs], evidence={})


def record_plan(state, action, forecast):
    """Change a forecast only after a valid fresh decision. Never execute a forecast directly."""
    previous = state["forecast"]
    last = state["steps"][-1] if state["steps"] else None
    if not last:
        cause = "initial"
    elif last["output"]["code"] == "transient" and last["action"] == action:
        cause = None  # A retry of the same read is not a new plan.
    elif last["output"]["code"] != "ok":
        cause = last["output"]["code"]
    elif previous not in ("observe", action):
        cause = "changed_forecast"
    else:
        cause = None
    if cause:
        state["revision"] += 1
        state["events"].append(dict(revision=state["revision"], step=len(state["steps"]) + 1,
                                    cause=cause, previous=previous, action=action, forecast=forecast,
                                    reused=sorted(set(state["evidence"].values()))))
    state["forecast"] = forecast


def finalize_step(state, step, code, **details):
    if step["origin"] == "local":
        usage = step["usage"] or {}
        # A response lost in flight must not turn into free retries after a restart.
        cost = usage.get("total_tokens") or (usage.get("input_tokens", 0) + usage.get("output_tokens", 0))
        step["charged"] = cost or Budget().window
        state["tokens"] += step["charged"]
    step.update(status="done" if code == "ok" else "failed", output=dict(code=code, **details))
    state["steps"].append(step)
    state["pending"] = None


def commit_action(env, state, pending):
    action = pending["action"]
    if action == "finish":
        code = env.verify(state["facts"])
        if code == "missing_evidence":
            state["early_finish"] = True
        elif code == "ok":
            state.update(status="prepared", forecast="observe")
        details = dict(missing=state["missing"])
    else:
        start = perf_counter()
        try:
            observation = env.invoke(action, state["facts"])
        except (TimeoutError, ConnectionError):
            # Give this exact read one more chance. A new turn may pick a different route.
            previous = state["transient"].get(action, 0)
            state["transient"][action] = previous + 1
            if previous:
                state["tried"][action] = "unavailable"
            finalize_step(state, pending, "unavailable" if previous else "transient")
            return
        code, updates = env.accept(action, observation, state["facts"], pending["call_id"])
        state["tried"][action] = code
        state["facts"].update(updates)
        state["missing"] = [env.alias[k] for k in env.missing(state["facts"])]
        added = [env.alias[k] for k in updates]
        state["evidence"].update(dict.fromkeys(added, pending["call_id"]))
        pending["tool_ms"] = round((perf_counter() - start) * 1000, 2)
        details = dict(rows=len(observation.rows), added=added, missing=state["missing"])
    if code == "conflict":
        state.update(status="blocked", reason="conflict")
    finalize_step(state, pending, code, **details)


def choose(env, state, db, job, options, chat):
    messages, schema, context = policy.request(env, state, job["question"], options, job.get("memory", ()))
    choices = schema["properties"]["action"]["enum"]
    # Charge a round before sending the model request, even across abrupt process exits.
    step = dict(step=len(state["steps"]) + 1, origin=job["mode"], call_id=uuid4().hex,
                action="unresolved", tool="decision", choices=choices, status="deciding",
                ms=0, context=context, usage=None, transport="local")
    state["pending"] = step
    save(db, state)
    start = perf_counter()
    if job["mode"] == "local":
        action, forecast, usage = policy.decide(chat, messages, schema)
    else:
        action, forecast, usage = policy.demo(env, state["facts"], options)
    step.update(ms=round((perf_counter() - start) * 1000, 2), usage=usage)
    if action not in choices or forecast not in schema["properties"]["then"]["enum"]:
        # Keep arbitrary model text (including unknown tools) out of the trace.
        code = "invalid_decision"
        if action in state["tried"] or (action == "finish" and action not in choices):
            code = "duplicate"
            step["action"] = action
        finalize_step(state, step, code)
        state["stalled"] += 1
    else:
        record_plan(state, action, forecast)
        step.update(tool=action.split(":")[0], action=action, forecast=forecast, status="pending",
                    revision=state["revision"])
        state["stalled"] = 0
    save(db, state)


def run_agent(folder, job, env: Workspace, *, pause_after=None, model=None, guard=None):
    with ExitStack() as stack:
        db = stack.enter_context(closing(sqlite3.connect(folder / "agent.sqlite")))
        db.execute("CREATE TABLE IF NOT EXISTS checkpoint(id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
        state = load(db) or begin(env, job.get("max_steps", 16), job.get("token_limit"))
        if state["snapshot"] != env.digest:
            raise ValueError("输入快照已变化，拒绝沿用已有证据。")
        if state["pending"] and state["pending"]["status"] == "deciding":
            finalize_step(state, state["pending"], "decision_interrupted")
            state["stalled"] += 1
        if state["status"] == "paused":
            state["status"] = "running"
        save(db, state)
        start = len(state["steps"])
        while state["status"] == "running":
            if guard:
                guard()
            if state["pending"]:
                # A crash after invoking can replay this read. Only the committed observation counts.
                commit_action(env, state, state["pending"])
                save(db, state)
                continue
            if state["stalled"] >= STALL_LIMIT:
                state.update(status="blocked", reason="stalled")
                break
            if len(state["steps"]) >= state["limit"]:
                state.update(status="budget_exhausted", reason="round_limit")
                break
            if state["token_limit"] and state["tokens"] >= state["token_limit"]:
                state.update(status="budget_exhausted", reason="token_limit")
                break
            options = env.options(state["facts"], state["tried"])
            if state["missing"] and not options:
                state.update(status="blocked", reason="no_evidence_path")
                break
            if pause_after is not None and len(state["steps"]) - start >= pause_after:
                state.update(status="paused")
                break
            if job["mode"] == "local" and model is None:
                model = stack.enter_context(local_model())
            try:
                choose(env, state, db, job, options, model)
            except BudgetExceeded:
                state.update(status="budget_exhausted", reason="context_limit")
                break
        save(db, state)
        if state["status"] == "budget_exhausted":
            raise BudgetExceeded(f"调查预算耗尽（{state['reason']}）。")
        if state["status"] != "prepared":
            raise Paused
        return {**summary(state), "tool": "finish"}, env.report(state["facts"]), {}
