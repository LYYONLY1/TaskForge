"""Validate version 1 evidence independently from the evaluator and its checksums."""

import re


def count(n, minimum=0):
    return type(n) is int and minimum <= n <= 2**53 - 1


def labels(items):
    return isinstance(items, list) and all(isinstance(x, str) for x in items)


def identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}", value)


def required_checks(case):
    """A passing trial must reach its intended terminal state, including deliberate stops."""
    suite, action = case["suite"], case["action"]
    needed = {"checkpoint.first", "approval.start", "model.live", "model.usage"}
    if case["task"] == "plan":
        needed.add("plan.goals")
    if action == "budget":
        return needed | {"budget.stopped", "budget.calls", "budget.no_files", "budget.terminal"}
    needed |= {"checkpoint.preserved", "approval.preview", "approval.no_files", "tools.unique_calls",
               "tools.path", "tools.failed", "facts.result", "facts.markdown", "facts.manifest"}
    if action == "repair":
        needed |= {"repair.blocked", "repair.sibling", "repair.kept"}
    else:
        needed.add("checkpoint.stop_at")
    if case["task"] == "plan":
        needed |= {"plan.dependencies", "tools.no_duplicates"}
    if suite == "recovery" and action in ("reject", "collision"):
        return needed | {"approval.rejected" if action == "reject" else "approval.conflict"}
    needed |= {"export.interrupted", "export.hashes", "export.preview", "export.chart"}
    if action == "tamper":
        return needed | {"approval.changed"}
    needed |= {"recovery.status", "recovery.no_rewrite", "recovery.idempotent"}
    needed.update({
        "compress": {"context.trimmed"}, "early": {"approval.early_denied"},
        "mcp": {"tools.transport"}, "fallback": {"tools.transport"}, "stale": {"revision.stale"},
        "threshold": {"memory.applied"}, "conflict": {"memory.newer_value", "memory.conflict"},
        "reflection": {"memory.model", "memory.evidence"},
    }.get(action, ()))
    if suite == "memory":
        needed.add("memory.recalled")
    if suite == "skill":
        if action == "insufficient":
            return needed | {"skill.no_candidate"}
        needed |= {"skill.single", "skill.pending", "skill.evidence", "skill.unapproved"}
        needed.update({"reject": {"skill.rejected"}, "scope": {"skill.wrong_task"},
                       "revoke": {"skill.revoked"}, "replay": {"skill.no_vote"}}.get(action, ()))
        if action in ("dynamic", "short", "replay"):
            needed |= {"skill.fresh_input", "skill.loader", "skill.no_model", "skill.review"}
            if case["task"] == "plan":
                needed |= {"skill.regions", "skill.conditional"}
    return needed


def validate_trial(row, case):
    checks, errors = row["checks"], row["errors"]
    if not (type(row["passed"]) is bool and count(row["calls"]) and count(row["elapsed_ms"])
            and labels(checks) and len(checks) == len(set(checks)) and all(map(identifier, checks))
            and isinstance(errors, dict) and all(identifier(e) and (e in checks or e.startswith("exception."))
                                                 for e in errors)
            and isinstance(row["usage"], list) and all(
                isinstance(pair, (tuple, list)) and len(pair) == 2 and all(
                    count(v, 1) if row["passed"] else v is None or count(v) for v in pair) for pair in row["usage"])
            and isinstance(row["trace"], list) and all(
                isinstance(t, dict) and isinstance(t["tool"], str) and isinstance(t.get("node", ""), str)
                and (t.get("proposed") is None or isinstance(t["proposed"], str)) for t in row["trace"])
            and isinstance(row.get("proposals", []), list) and all(
                isinstance(p, dict) and type(p["negative"]) is bool and labels(p["raw"])
                for p in row.get("proposals", []))):
        raise ValueError(f"样本字段或断言无效 {case['id']}。")
    if row["passed"] != (not errors) or (row["passed"] and (
            not row["calls"] or len(row["usage"]) != row["calls"] or not row["trace"]
            or (case["task"] == "plan" and not row.get("proposals"))
            or not required_checks(case).issubset(checks))):
        raise ValueError(f"判定与证据或必需断言不一致 {case['id']}。")
