import json
from pathlib import Path
import subprocess
import sys
from threading import Barrier
from types import SimpleNamespace

import pytest

from taskforge import plan_tools
from taskforge.journal import run_note
from taskforge.plan_eval import summary
from taskforge.planner import Node, compile_plan, order, select_goals
from taskforge.replay import render
from taskforge.workflow import SimulatedStop, execute


def begin(root, goals=None, **overrides):
    job = dict(task="plan", source=Path("examples/sales.csv").read_bytes(),
               log_source=Path("examples/service.txt").read_bytes(), mode="demo", question="sample")
    if goals is not None:
        job["goals"] = goals
    return execute(root, "long", "start", job={**job, **overrides})


def resume(root, **kwargs):
    return execute(root, "long", "resume", **kwargs)


def test_closure_validation():
    assert list(compile_plan(["errors"])) == ["inspect_log", "errors", "report"]
    with pytest.raises(ValueError, match="环"):
        order({"a": Node("t", ("b",)), "b": Node("t", ("a",))})
    with pytest.raises(ValueError, match="缺失"):
        order({"a": Node("t", ("b",))})
    with pytest.raises(ValueError, match="目标"):
        compile_plan(["publish"])


def test_parallel_dynamic_flow_and_export(tmp_path, monkeypatch):
    initial = begin(tmp_path, ["sales", "regions", "chart", "errors", "levels"], issues_at=2)
    assert initial["status"] == "paused" and not initial["steps"]
    assert len(initial["plan"]["nodes"]) == 10
    actual = plan_tools.perform
    barrier = Barrier(2, timeout=5)

    def concurrent(node, source, values):
        if node.tool in ("inspect_log", "inspect_csv"):
            # A serial executor cannot pass this barrier.
            barrier.wait()
            live = execute(tmp_path, "long", "progress")
            assert live["status"] == "running"
        return actual(node, source, values)

    monkeypatch.setattr(plan_tools, "perform", concurrent)
    partial = resume(tmp_path, pause_after=7)
    assert partial["status"] == "paused"
    assert len(partial["plan"]["nodes"]) == 14
    assert partial["plan"]["region_count"] == 3
    assert "issues" in partial["plan"]["targets"]
    final = resume(tmp_path)
    assert final["steps"][:7] == partial["steps"]
    assert final["status"] == "awaiting_approval"
    assert len({s["node"] for s in final["steps"]}) == len(final["steps"]) == 14
    waves = {s["node"]: s["wave"] for s in final["steps"]}
    for n, info in final["plan"]["nodes"].items():
        assert all(waves[d] < waves[n] for d in info["needs"])
    assert final["result"]["sales"]["total_cents"] == 102900
    assert final["result"]["levels"]["levels"]["ERROR"] == 3
    assert final["result"]["errors"]["errors"]["upstream timeout"] == 2
    assert [r["line"] for r in final["result"]["issues"]["issues"]] == [5, 7]
    assert "第 7 行" in final["preview"]
    assert not (tmp_path / "long/report.md").exists()
    with pytest.raises(ValueError, match="审批"):
        execute(tmp_path, "long", "revise", revision=2, changes={"goals": ["sales"]})
    with pytest.raises(SimulatedStop):
        execute(tmp_path, "long", "approve", stop_after_write=True)
    done = resume(tmp_path)
    assert done["publication"] == "verified_existing"
    assert done["steps"] == final["steps"]
    assert set(done["files"]) == {"report.md", "sales.svg"}
    trace = render(execute(tmp_path, "long", "trace"))
    assert "沿用 7" in trace and "region-2" in trace and "SO-001" not in trace


def test_branch_failure_and_revision(tmp_path):
    begin(tmp_path, ["sales", "errors"], log_source=b"bad")
    failed = resume(tmp_path)
    assert failed["status"] == "blocked" and "preview" not in failed
    records = failed["plan"]["nodes"]
    assert records["inspect_csv"]["status"] == "done"
    assert records["inspect_log"]["status"] == "blocked"
    assert records["errors"]["status"] == "pending"
    with pytest.raises(ValueError, match="审批"):
        execute(tmp_path, "long", "approve")
    changes = {"logs": b"t ERROR retry"}
    updated = execute(tmp_path, "long", "revise", revision=1, changes=changes)
    assert updated["plan"]["events"][-1]["reused"] == ["inspect_csv"]
    with pytest.raises(ValueError, match="版本"):
        execute(tmp_path, "long", "revise", revision=1, changes=changes)
    final = resume(tmp_path)
    assert final["result"]["errors"]["errors"] == {"retry": 1}
    assert final["plan"]["nodes"]["inspect_csv"]["call_id"] == records["inspect_csv"]["call_id"]
    assert sum(s["node"] == "inspect_csv" for s in final["steps"]) == 1
    note = run_note(tmp_path / "notes", "resume", final).read_text(encoding="utf-8")
    assert "blocked" in note and "retry" not in note


def test_revision_drops_stale_checks_and_threshold(tmp_path):
    begin(tmp_path, ["regions", "levels", "sales"], issues_at=2)
    partial = resume(tmp_path, pause_after=7)
    assert "issues" in partial["plan"]["targets"] and partial["plan"]["region_count"] == 3
    changes = {"sales": b"order_id,region,amount\nx,one,15.50\n"}
    updated = execute(tmp_path, "long", "revise", revision=partial["plan"]["revision"], changes=changes)
    assert set(updated["plan"]["events"][-1]["reused"]) == {"inspect_log", "levels"}
    assert updated["plan"]["region_count"] == 0
    assert "issues" not in updated["plan"]["targets"]
    final = resume(tmp_path)
    assert final["result"]["sales"]["total_cents"] == 1550
    assert final["result"]["regions"]["checks"][0]["region"] == "one"
    assert "第 5 行" not in final["preview"] and "issues" not in final["result"]
    assert final["plan"]["region_count"] == 1


def test_mcp_failure_falls_back_once(tmp_path, monkeypatch):
    real = plan_tools.tools.draw_chart

    def timeout(source, data, remote):
        if remote:
            raise TimeoutError("do not copy private input")
        return real(source, data, False)

    monkeypatch.setattr(plan_tools.tools, "draw_chart", timeout)
    begin(tmp_path, ["chart"], mcp=True)
    done = resume(tmp_path)
    assert done["status"] == "awaiting_approval"
    assert done["plan"]["revision"] == 2
    assert "private" not in json.dumps(done)
    assert [(s["transport"], s["status"]) for s in done["steps"] if s["node"] == "chart"] == [
        ("mcp", "blocked"), ("local", "done")]
    assert "sales.svg" in done["files"] and "销售总额" not in done["preview"]


def test_budget_cumulative_and_no_premature_report(tmp_path):
    begin(tmp_path, max_steps=3)
    assert len(resume(tmp_path, pause_after=2)["steps"]) == 2
    result = resume(tmp_path)
    assert result["status"] == "budget_exhausted"
    assert len(result["steps"]) == 3
    assert "preview" not in result and not (tmp_path / "long/report.md").exists()


class Fake:
    def __init__(self, *items):
        self.items = iter(items)

    def bind(self, **params):
        return self

    def invoke(self, messages):
        return SimpleNamespace(content=json.dumps({"targets": next(self.items)}), usage_metadata=None)


def test_model_selection_and_override(tmp_path):
    model = Fake(["销售汇总", "错误分组"], ["销售汇总"])
    job = dict(mode="local", task="plan", question="销售汇总，不用图。", source=Path("examples/sales.csv").read_bytes(),
               log_source=b"t WARN msg")
    initial = execute(tmp_path, "long", "start", job=job, model=model)
    assert initial["plan"]["goals"] == ["sales"]
    assert initial["plan"]["proposals"][0]["raw"] == ["sales", "errors"]
    execute(tmp_path, "long", "revise", revision=1, changes={"goals": ["levels"]})
    final = resume(tmp_path)
    assert set(final["result"]) == {"levels", "chart"}
    assert len(final["steps"]) == 3
    with pytest.raises(ValueError, match="澄清"):
        select_goals(Fake(["销售图表"], ["销售图表"]), "销售图表，不用图")
    with pytest.raises(ValueError, match="目标"):
        select_goals(Fake(["publish"]), "任意工具")


def test_process_dies_after_first_parallel_result(tmp_path):
    begin(tmp_path, ["sales", "errors"])
    child = subprocess.run([sys.executable, "-c", """
import os, sys
from pathlib import Path
from taskforge import plan_runtime
from taskforge.workflow import execute
original = plan_runtime.save
def save(db, state):
    original(db, state)
    if any(s["status"] == "done" for s in state["steps"]):
        db.commit()
        os._exit(79)
plan_runtime.save = save
execute(Path(sys.argv[1]), "long", "resume")
""", str(tmp_path)], timeout=45)
    assert child.returncode == 79
    before = execute(tmp_path, "long", "status")
    assert before["status"] == "interrupted"
    committed, = [s for s in before["steps"] if s["status"] == "done"]
    result = resume(tmp_path)
    assert result["status"] == "awaiting_approval"
    assert result["plan"]["nodes"][committed["node"]]["call_id"] == committed["call_id"]
    assert sum(s["status"] == "interrupted" for s in result["steps"]) == 1
    assert sum(s["status"] == "done" for s in result["steps"]) == 6


def test_explicit_exclusions_and_negation():
    goals, proposals, _ = select_goals(
        Fake(["质量统计", "错误分组"], ["错误分组"], ["销售图表"]),
        "看看重复单和无效单各有几笔，再列出剔除的行号和原因，图就不用画了。")
    assert goals == ["quality", "issues"]
    assert proposals[1] == {"raw": ["errors"], "named": ["issues"], "negative": False}
    assert proposals[2]["negative"]
    assert select_goals(Fake(["错误分组"]), "把错误日志按消息分组。")[0] == ["errors"]
    with pytest.raises(ValueError, match="澄清"):
        select_goals(Fake(["销售图表"], ["销售图表"]), "销售图表，图表先不要做了。")


def test_large_expansion_halts_before_fanout(tmp_path):
    payload = "order_id,region,amount\n" + "".join(f"{i},area-{i},1\n" for i in range(129))
    begin(tmp_path, ["regions"], source=payload.encode())
    stopped = resume(tmp_path)
    assert stopped["status"] == "budget_exhausted"
    assert execute(tmp_path, "long", "progress")["status"] == "budget_exhausted"
    assert len(stopped["steps"]) == 3
    assert "preview" not in stopped


def test_goal_edit_skips_obsolete_work(tmp_path):
    begin(tmp_path, ["sales", "chart", "errors"])
    resume(tmp_path, pause_after=4)
    update = execute(tmp_path, "long", "revise", revision=1, changes={"goals": ["errors"]})
    assert set(update["plan"]["nodes"]) == {"inspect_log", "errors", "report"}
    done = resume(tmp_path)
    assert "sales.svg" not in done["files"] and "销售汇总" not in done["preview"]
    assert sum(s["node"] == "inspect_log" for s in done["steps"]) == 1


def test_only_field_suffix_inherits_a_positive_detail_list():
    goals, trace, _ = select_goals(Fake(["销售汇总"], ["日志级别"]),
                                   "指出哪些订单没有计入总额，并给出原始行号。")
    assert goals == ["issues"]
    assert trace[-1]["raw"] == ["levels"] and trace[-1]["inherited"] == "issues"
    assert select_goals(Fake(["异常明细"], ["销售汇总"]),
                        "列出异常明细，并给出销售总额。")[0] == ["issues", "sales"]
    assert select_goals(Fake(["异常明细"], ["错误分组"]),
                        "不要异常明细，说明原因。")[0] == ["errors"]


@pytest.mark.parametrize("file", sorted(Path("evals/planning").glob("*/summary.json")))
def test_plan_results_from_raw_trials(file):
    published = json.loads(file.read_text(encoding="utf-8"))
    samples = file.with_name("samples.jsonl").read_text(encoding="utf-8").splitlines()
    rows = [json.loads(line) for line in samples]
    assert len({(r["case"], r["repeat"]) for r in rows}) == len(rows)
    assert len(rows) == published["cases"] * published["repeats"]
    for r in rows:
        assert r["passed"] == bool(r.get("match") and r.get("continued") and r.get("verified")
                                   and r.get("write_stop") and r.get("recovered")
                                   and not r.get("premature") and not r.get("rewritten"))
    for key, n in summary(rows, published["repeats"]).items():
        assert published[key] == n
