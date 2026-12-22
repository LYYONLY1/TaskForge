from pathlib import Path

import pytest

from taskforge.library import memories, note, recall, skill
from taskforge.workflow import execute

SALES = Path("examples/sales.csv").read_bytes()
JOB = dict(mode="demo", source=SALES, question="销售总额")


def test_recall_is_bounded_scoped_and_versioned(tmp_path):
    note(tmp_path, "specific", "检查质量", task="sales", keyword="异常")
    assert not recall(tmp_path, "sales", "总额")
    assert not recall(tmp_path, "logs", "异常")
    for n in range(5):
        note(tmp_path, f"general-{n}", "偏好")
    notes = recall(tmp_path, "sales", "异常")
    assert len(notes) == 3 and notes[0]["name"] == "specific"
    with pytest.raises(ValueError, match="版本"):
        note(tmp_path, "specific", "旧客户端")
    note(tmp_path, "specific", None, version=1)
    assert not any(n["name"] == "specific" for n in recall(tmp_path, "sales", "异常"))
    assert note(tmp_path, "specific", "新内容", version=2)["version"] == 3


def test_reviewed_skill_uses_fresh_data_and_requires_export_approval(tmp_path):
    preview = execute(tmp_path, "source", "start", job=JOB)
    with pytest.raises(ValueError, match="核验"):
        skill(tmp_path, "propose", "chart", source=preview)
    assert not memories(tmp_path)["recent_outcomes"]
    complete = execute(tmp_path, "source", "approve")
    facts = recall(tmp_path, "sales", "销售")
    assert facts[0]["previous_run"]["had_exclusions"]
    assert "102900" not in str(facts)
    assert skill(tmp_path, "propose", "chart", source=complete)["status"] == "pending"
    job = dict(JOB, skill_name="chart", source=SALES.replace(b"70.00", b"71.00"))
    with pytest.raises(ValueError, match="审核"):
        execute(tmp_path, "new", "start", job=job)
    skill(tmp_path, "approve", "chart")
    with pytest.raises(ValueError, match="相符"):
        skill(tmp_path, "load", "chart", task="logs")
    replay = execute(tmp_path, "new", "start", job=job)
    assert replay["model"] == "approved-replay" and not replay["usage"]
    assert replay["status"] == "awaiting_approval" and replay["result"]["total_cents"] == 103000
    assert not (tmp_path / "new/report.md").exists()
    assert execute(tmp_path, "new", "reject")["status"] == "rejected"
    assert len(memories(tmp_path)["recent_outcomes"]) == 1


def test_rejected_skill_cannot_be_loaded(tmp_path):
    execute(tmp_path, "a", "start", job=JOB)
    skill(tmp_path, "propose", "skip", source=execute(tmp_path, "a", "approve"))
    skill(tmp_path, "reject", "skip")
    with pytest.raises(ValueError):
        skill(tmp_path, "approve", "skip")
    with pytest.raises(ValueError):
        skill(tmp_path, "load", "skip", task="sales")
