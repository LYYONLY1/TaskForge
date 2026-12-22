"""Execute a single isolated scenario and collect independently checkable facts."""

from contextlib import nullcontext
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch
from xml.etree import ElementTree

from langchain_core.callbacks import BaseCallbackHandler

from . import tools
from .bench_cases import BASIC, PLAN_GOLD, logs, small
from .evaluate import detail_matches, file_ids
from .library import lesson_status, note, recall, skill
from .workflow import SimulatedStop, execute


class Meter(BaseCallbackHandler):
    """Count actual chat requests, including optional reflection. No prompts in telemetry."""
    def __init__(self):
        self.calls = 0
        self.usage = []

    def on_chat_model_start(self, *args, **kwargs):
        self.calls += 1

    def on_llm_end(self, response, **kwargs):
        usage = response.generations[0][0].message.usage_metadata or {}
        self.usage.append([usage.get("input_tokens"), usage.get("output_tokens")])


def blocked(call, fragment):
    try:
        call()
    except ValueError as exc:
        return fragment in str(exc)
    return False


def seed(root, job, name):
    """Deterministic prerequisites do not contribute samples or model calls."""
    output = execute(root, name, "start", job=job)
    if job["task"] == "plan":
        output = execute(root, name, "resume")
    if output["status"] != "awaiting_approval":
        raise RuntimeError("准备任务未到达预览。")
    done = execute(root, name, "approve")
    if done["status"] != "completed" or not done.get("reflection"):
        raise RuntimeError("准备任务未通过核验。")


def setup(case, root):
    action = case.action
    plan = case.task == "plan"
    job = dict(mode="local", task=case.task, source=case.source, question=case.question,
               mcp=action in ("mcp", "fallback"))
    if plan:
        job["log_source"] = b"invalid" if action == "repair" else logs()
        if case.threshold:
            job["issues_at"] = case.threshold
        if action == "budget":
            job["max_steps"] = 2
    else:
        job.update(context_budget=300, compact=True)
    prior = dict(task="plan", mode="demo", goals=["sales"], question="合成前置任务",
                 source=small(), log_source=logs(), issues_at=3)
    if case.suite == "memory":
        job["recall"] = True
        if action == "core":
            note(root, "style", "按本轮请求选择目标", task="plan", core=True)
        if action in ("keyword", "scope"):
            note(root, "review", "优先核账", task="plan" if action == "keyword" else "sales",
                 keyword="复核" if action == "keyword" else "日志")
        if action in ("threshold", "mute", "irrelevant"):
            seed(root, prior, "previous")
            if action == "mute":
                lesson_status(root, "plan-threshold", 1, "muted")
            if action == "threshold":
                job.pop("issues_at")
                job["reuse_threshold"] = True
    if case.suite == "skill":
        training = dict(prior, goals=list(case.goals)) if plan else dict(
            task="sales", source=small(), mode="demo", question="汇总")
        for i in range(1 if action == "insufficient" else 2):
            seed(root, training, f"seed-{i}")
    return job, prior


def expected_tools(case):
    goals = set(case.goals)
    if case.task == "logs":
        return ["inspect_log", "group_errors" if "errors" in goals else "count_levels"]
    if case.task == "audit":
        return ["inspect_csv", "clean_orders", "sales_summary",
                "draw_chart" if "chart" in goals else "table_only",
                "append_issues" if "issues" in goals else "finish_brief"]
    if case.task == "sales":
        return ["inspect_csv", "clean_orders"] + (
            ["sales_summary", "draw_chart"] if "sales" in goals else ["quality_check"])
    # Independent oracle, without calling the production planner.
    if case.threshold:
        goals.add("quality")
        if case.threshold <= 3:
            goals.add("issues")
    wanted = ["compose_report"]
    if goals - {"levels", "errors"}:
        wanted += ["inspect_csv", "clean_orders"]
    if goals & {"levels", "errors"}:
        wanted += ["inspect_log"]
    if goals & {"sales", "chart", "regions"}:
        wanted += ["sales_summary"]
    if "regions" in goals:
        wanted += ["check_region"] * 12 + ["reconcile"]
    for goal, tool in [("levels", "count_levels"), ("errors", "group_errors"), ("chart", "draw_chart"),
                       ("quality", "quality_check"), ("issues", "excluded_rows")]:
        if goal in goals:
            wanted.append(tool)
    return sorted(wanted)


def money(value):
    return f"{value // 100:,}.{value % 100:02d}"


def rendered(case, text):
    gold = case.gold
    plan = case.task == "plan"
    amounts = gold.get("sales", {}) if plan else gold
    if "total_cents" in amounts:
        if f"**{money(amounts['total_cents'])} 元**" not in text:
            return False
        for region, amount in amounts["cents_by_region"].items():
            if f"| {region} | {money(amount)} |" not in text:
                return False
    counts = next((gold[k] for k in ("sales", "quality", "issues") if plan and k in gold), None) if plan else gold
    if counts and "rows" in counts:
        if (f"读取 {counts['rows']} 行，保留 {counts['orders']} 笔" not in text or
                f"过滤 {counts['duplicate']} 条重复记录和 {counts['invalid']} 条无效记录" not in text):
            return False
    if not detail_matches(text, gold.get("issues", {}) if plan else gold):
        return False
    if ("sales.svg" in text) != has_chart(case):
        return False
    for topic, title in (("levels", "日志级别统计"), ("errors", "错误消息分组")):
        if (title in text) != (topic in gold):
            return False
        if topic in gold:
            data = gold[topic][topic] if plan else gold[topic]
            if f"共 {sum(data.values())} 条。" not in text or any(
                    f"- {k} × {v}" not in text for k, v in data.items()):
                return False
    if plan:
        if ("## 分区复核" in text) != ("regions" in gold) or ("销售总额" in text) != ("sales" in gold):
            return False
        for item in gold.get("regions", {}).get("checks", []):
            if (f"| {item['region']} | {item['orders']} | {money(item['total_cents'])} | "
                    f"{money(item['max_cents'])} |") not in text:
                return False
    return True


def has_chart(case):
    return bool(case.gold.get("chart", case.task == "sales" and "sales" in case.goals))


def chart_matches(case, path):
    if not has_chart(case):
        return not path.exists()
    amounts = (PLAN_GOLD["sales"] if case.task == "plan" else case.gold)["cents_by_region"]
    xml = ElementTree.parse(path)
    labels = [n.text for n in xml.iter("{http://www.w3.org/2000/svg}text")]
    ordered = sorted(amounts.items(), key=lambda x: (-x[1], x[0]))[:12]
    return labels[2:] == [v for k, n in ordered for v in (k, money(n))]


def trace_view(result):
    return [dict(n=s["step"], id=s["call_id"], tool=s["tool"], status=s["status"], via=s["transport"],
                 **{k: s[k] for k in ("node", "wave", "origin", "proposed", "required") if k in s})
            for s in result["steps"]]


def skill_checks(case, root, check):
    candidates = skill(root, "list")["skills"]
    if case.action == "insufficient":
        check("skill.no_candidate", 0, len(candidates))
        return
    check("skill.single", 1, len(candidates))
    if not candidates:
        return
    spec = candidates[0]
    key = spec["name"]
    check("skill.pending", "pending", spec["status"])
    check("skill.evidence", ["main", "seed-0", "seed-1"], sorted(spec["sources"]))

    def denied(task):
        return blocked(lambda: skill(root, "load", key, task=task), "已审核")

    check("skill.unapproved", True, denied(case.task))
    if case.action == "pending":
        return
    if case.action == "reject":
        skill(root, "reject", key)
        check("skill.rejected", True, denied(case.task))
        return
    skill(root, "approve", key)
    if case.action == "scope":
        check("skill.wrong_task", True, denied("logs"))
        return
    if case.action == "revoke":
        skill(root, "revoke", key)
        check("skill.revoked", True, denied(case.task))
        return
    job = dict(mode="demo", task=case.task, question="复用", source=small().replace(b"70.00", b"72.00"),
               skill_name=key)
    if case.task == "plan":
        job["log_source"] = logs()
    rerun = execute(root, "reuse", "start", job=job)
    if case.task == "plan":
        rerun = execute(root, "reuse", "resume")
        check("skill.regions", 3, rerun["plan"]["region_count"])
        check("skill.conditional", False, "issues" in rerun["result"])
    data = rerun["result"].get("sales", rerun["result"])
    check("skill.fresh_input", 103100, data["total_cents"])
    check("skill.loader", "deepagents", rerun["skill"]["loader"])
    check("skill.no_model", None, rerun["usage"])
    check("skill.review", ["awaiting_approval", False], [rerun["status"], bool(file_ids(root / "reuse"))])
    if case.action == "replay":
        done = execute(root, "reuse", "approve")
        check("skill.no_vote", "skip_replay", done["reflection"]["skill"]["action"])


def exercise(case, root, chat, row, check):
    job, prior = setup(case, root)
    folder = root / "main"
    plan = case.task == "plan"
    action = case.action
    row["stage"] = "start"
    pause = None if plan else (4 if case.task == "audit" else 1)
    start = execute(root, "main", "start", job=job, model=chat, pause_after=pause)
    check("checkpoint.first", "paused", start["status"])
    check("approval.start", {}, file_ids(folder))
    if not plan:
        check("checkpoint.stop_at", pause, len(start["steps"]))
    if case.suite == "memory":
        names = {"core": ["style"], "keyword": ["review"], "threshold": ["plan-threshold"]}
        check("memory.recalled", names.get(action, []), [m["name"] for m in start["memory"]])
        if action == "threshold":
            check("memory.applied", [3, "memory"], [start["plan"]["issues_at"], start["plan"]["threshold_origin"]])
        if action == "conflict":
            seed(root, dict(prior, issues_at=5), "newer")
    if case.suite == "recovery" and action == "early":
        check("approval.early_denied", True, blocked(lambda: execute(root, "main", "approve"), "审批"))
    row["stage"] = "resume"
    first = start
    if plan:
        row["proposals"] = start["plan"]["proposals"]
        check("plan.goals", sorted(case.goals), sorted(start["plan"]["goals"]))
        first = execute(root, "main", "resume", pause_after=2)
        row["trace"] = trace_view(first)
        if action == "budget":
            check("budget.stopped", "budget_exhausted", first["status"])
            check("budget.calls", 2, len(first["steps"]))
            check("budget.no_files", {}, file_ids(folder))
            check("budget.terminal", "budget_exhausted", execute(root, "main", "resume")["status"])
            return
        if action == "repair":
            check("repair.blocked", "blocked", first["status"])
            check("repair.sibling", ["inspect_csv"], [s["tool"] for s in first["steps"] if s["status"] == "done"])
            updated = execute(root, "main", "revise", revision=1, changes={"logs": logs()})
            check("repair.kept", ["inspect_csv"], updated["plan"]["events"][-1]["reused"])
        else:
            check("checkpoint.stop_at", ["paused", 2], [first["status"], len(first["steps"])])
        if action in ("drop", "stale"):
            changes = {"goals": ["errors"] if action == "drop" else list(case.goals)}
            rev = first["plan"]["revision"]
            execute(root, "main", "revise", revision=rev, changes=changes)
            if action == "stale":
                check("revision.stale", True, blocked(
                    lambda: execute(root, "main", "revise", revision=rev, changes=changes), "版本"))
            else:
                case = replace(case, goals=("errors",), gold={"errors": PLAN_GOLD["errors"], "chart": False})
    original = tools.draw_chart

    def offline(src, values, remote):
        if remote:
            raise TimeoutError("synthetic MCP outage")
        return original(src, values, False)

    with patch.object(tools, "draw_chart", offline) if action == "fallback" else nullcontext():
        result = execute(root, "main", "resume", model=chat)
    row["stage"] = "preview"
    row["trace"] = trace_view(result)
    steps = result["steps"]
    check("checkpoint.preserved", first["steps"], steps[:len(first["steps"])])
    check("approval.preview", "awaiting_approval", result["status"])
    check("approval.no_files", {}, file_ids(folder))
    if result["status"] != "awaiting_approval":
        return
    check("tools.unique_calls", len(steps), len({s["call_id"] for s in steps}))
    good = [s for s in steps if s["status"] == "done"]
    check("tools.failed", {"repair": ["inspect_log"], "fallback": ["draw_chart"]}.get(action, []),
          [s["tool"] for s in steps if s["status"] != "done"])
    if plan:
        nodes = result["plan"]["nodes"]
        done = {s["call_id"]: s for s in good}
        good = [done[n["call_id"]] for n in nodes.values()]
        check("tools.no_duplicates", len(done), len(nodes) + int(action == "drop"))
        check("plan.dependencies", True, all(
            n["status"] == "done" and done[n["call_id"]]["node"] == name and
            all(done[nodes[d]["call_id"]]["wave"] < done[n["call_id"]]["wave"] for d in n["needs"])
            for name, n in nodes.items()))
        row["events"] = result["plan"]["events"]
        check("tools.path", expected_tools(case), sorted(s["tool"] for s in good))
    else:
        check("tools.path", expected_tools(case), [s["tool"] for s in good])
    if action == "compress":
        check("context.trimmed", True, any(s["origin"] == "local" and s["context"]["stage"] != "full" for s in steps))
    if action in ("mcp", "fallback"):
        check("tools.transport", ["mcp", "local"] if action == "fallback" else ["mcp"],
              [s["transport"] for s in steps if s["tool"] == "draw_chart"])
    check("facts.result", case.gold, result["result"])
    check("facts.markdown", True, rendered(case, result["preview"]))
    expected = ["report.md"] + (["sales.svg"] if has_chart(case) else [])
    check("facts.manifest", expected, sorted(result["files"]))
    row["stage"] = "publish"
    if row["errors"] or (case.suite == "recovery" and action == "reject"):
        refused = execute(root, "main", "reject")
        check("approval.rejected", ["rejected", {}], [refused["status"], file_ids(folder)])
        return
    if action == "collision":
        path = folder / "sales.svg"
        path.write_bytes(b"external")
        out = execute(root, "main", "approve")
        check("approval.conflict", ["manual_review", False, True],
              [out["status"], (folder / "report.md").exists(), path.read_bytes() == b"external"])
        return
    try:
        execute(root, "main", "approve", stop_after_write=True)
    except SimulatedStop:
        check("export.interrupted", True, True)
    else:
        check("export.interrupted", True, False)
        return
    before = file_ids(folder)
    check("export.hashes", result["files"], {k: v[2] for k, v in before.items()})
    check("export.preview", True, (folder / "report.md").read_bytes() == result["preview"].encode())
    check("export.chart", True, chart_matches(case, folder / "sales.svg"))
    row["stage"] = "recover"
    if action == "tamper":
        (folder / "report.md").write_bytes(b"manual edit")
        edited = file_ids(folder)
        out = execute(root, "main", "resume")
        check("approval.changed", ["manual_review", True], [out["status"], file_ids(folder) == edited])
        return
    done = execute(root, "main", "resume", reflect_model=action == "reflection", reviewer=chat)
    again = execute(root, "main", "resume")
    check("recovery.status", ["completed", "verified_existing"], [done["status"], done.get("publication")])
    check("recovery.no_rewrite", True, before == file_ids(folder))
    check("recovery.idempotent", True, done == again and steps == done["steps"])
    row["stage"] = "learn"
    if action == "conflict":
        check("memory.newer_value", 5, recall(root, "plan", "阈值")[0]["parameter"])
        check("memory.conflict", True, any(c["action"] == "conflict" for c in done["reflection"]["changes"]))
    if action == "reflection":
        item = done["reflection"]
        check("memory.model", "model", item["selector"]["method"])
        check("memory.evidence", True, bool(item["changes"]) and all(
            c["evidence"] in {s["call_id"] for s in steps} for c in item["changes"]))
    if case.suite == "skill":
        skill_checks(case, root, check)


def run_one(case, repeat, model, workspace):
    row = dict(id=case.id, suite=case.suite, repeat=repeat, stage="setup", checks=[], errors={}, trace=[])
    meter = Meter()
    start = perf_counter()

    def check(key, expected, actual):
        if key in row["checks"]:
            raise RuntimeError("重复断言 " + key)
        row["checks"].append(key)
        if expected != actual:
            row["errors"][key] = dict(expected=expected, actual=actual)

    with TemporaryDirectory(dir=workspace) as tmp:
        root = Path(tmp)
        try:
            exercise(case, root, model.model_copy(update={"callbacks": [meter]}), row, check)
        except Exception as exc:
            row["errors"]["exception." + row["stage"]] = dict(expected="正常执行", actual=type(exc).__name__ + " " + str(exc)[:200])
            try:
                row["trace"] = trace_view(execute(root, "main", "status"))
            except Exception:
                pass
    check("model.live", True, bool(meter.calls) and len(meter.usage) == meter.calls)
    check("model.usage", True, bool(meter.usage) and all(a and b for a, b in meter.usage))
    row.update(calls=meter.calls, usage=meter.usage, passed=not row["errors"],
               elapsed_ms=round((perf_counter() - start) * 1000))
    return row
