from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock

import pytest

from taskforge import decision
from taskforge.workflow import execute

SALES = Path("examples/sales.csv").read_bytes()
JOB = dict(mode="demo", source=SALES, question="按地区汇总销售额并报告总额。")


def ids(run):
    return [step["call_id"] for step in run["steps"]]


def test_durable_step_survives_without_reinvoking_tool(tmp_path, monkeypatch):
    from taskforge import tools

    inspect = Mock(wraps=tools.inspect_csv)
    clean = Mock(wraps=tools.clean_orders)
    monkeypatch.setattr(tools, "inspect_csv", inspect)
    monkeypatch.setattr(tools, "clean_orders", clean)
    first = execute(tmp_path, "count", "start", job=JOB, pause_after=2)
    second = execute(tmp_path, "count", "resume")
    assert second["steps"][:2] == first["steps"]
    inspect.assert_called_once()
    clean.assert_called_once()
    assert execute(tmp_path, "count", "resume") == second
    assert not (tmp_path / "count/report.md").exists()


def test_switch_from_local_checkpoint_to_codex(tmp_path, monkeypatch):
    monkeypatch.setattr(decision, "local_model", lambda: nullcontext(decision.SelectionAdapter(mode="demo")))
    choose = Mock(return_value=("sales_summary", {"input_tokens": 13}))
    monkeypatch.setattr(decision, "codex_decision", choose)
    first = execute(tmp_path, "swap", "start", job=dict(JOB, mode="local"), pause_after=2)
    assert first["status"] == "paused" and len(ids(first)) == 2
    actual = execute(tmp_path, "swap", "resume", switch_mode="codex")
    assert actual["status"] == "awaiting_approval" and actual["mode"] == "codex"
    assert ids(actual)[:2] == ids(first) and actual["usage"]["input_tokens"] == 13
    assert actual["steps"][2]["origin"] == "codex"
    choose.assert_called_once_with(JOB["question"], ["sales_summary", "quality_check"])
    with pytest.raises(ValueError, match="模型"):
        execute(tmp_path, "swap", "resume", switch_mode="local")
    assert not (tmp_path / "swap/report.md").exists()


def test_failure_before_choice_preserves_tools(tmp_path, monkeypatch):
    monkeypatch.setattr(decision, "codex_decision", Mock(side_effect=RuntimeError("unavailable")))
    with pytest.raises(RuntimeError, match="unavailable"):
        execute(tmp_path, "outage", "start", job=dict(JOB, mode="codex"))
    first = execute(tmp_path, "outage", "status")
    assert len(ids(first)) == 2
    monkeypatch.setattr(decision, "local_model", lambda: nullcontext(decision.SelectionAdapter(mode="demo")))
    resumed = execute(tmp_path, "outage", "resume", switch_mode="local")
    assert ids(resumed)[:2] == ids(first)
    assert resumed["status"] == "awaiting_approval"


def test_separate_log_task(tmp_path):
    log = Path("examples/service.txt").read_bytes()
    job = dict(JOB, task="logs", source=log, question="错误分组")
    run = execute(tmp_path, "logs", "start", job=job, pause_after=1)
    assert len(ids(run)) == 1
    result = execute(tmp_path, "logs", "resume")
    assert result["result"] == {"errors": {"upstream timeout": 2, "job cancelled": 1}}
    assert ids(result)[:1] == ids(run)
    assert set(result["files"]) == {"report.md"}


def test_budget_stops_before_export(tmp_path):
    result = execute(tmp_path, "limit", "start", job=dict(JOB, max_steps=2))
    assert result["status"] == "budget_exhausted" and len(ids(result)) == 2
    assert not result["next"]
    with pytest.raises(ValueError):
        execute(tmp_path, "limit", "approve")


def test_mcp_and_chart_verification(tmp_path):
    preview = execute(tmp_path, "mcp", "start", job=dict(JOB, mcp=True))
    assert preview["steps"][-1]["transport"] == "mcp"
    chart = tmp_path / "mcp/sales.svg"
    assert not chart.exists()
    assert execute(tmp_path, "mcp", "approve")["status"] == "completed"
    assert "519.00" in chart.read_text(encoding="utf-8")
    chart.write_bytes(b"changed")
    assert execute(tmp_path, "mcp", "trace")["status"] == "manual_review"
    assert chart.read_bytes() == b"changed"
