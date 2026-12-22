import json
from pathlib import Path

import pytest

from taskforge.evaluate import summarize
from taskforge.journal import EvaluationLog, run_note


def test_live_journal_survives_partial_run(tmp_path):
    path = tmp_path / "audit.json"
    notes = EvaluationLog(path, "audit", 3)
    row = dict(arm="compact", repeat=1, case="plot-details", proposals=["draw_chart", "finish_brief"],
               corrections=1, tools=["draw_chart", "append_issues"], passed=True, usage={"input_tokens": 91})
    notes.record(row, "append_issues")
    assert not path.exists()
    assert json.loads(notes.samples.read_text(encoding="utf-8")) == row
    assert "finish_brief" in notes.notes.read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="未使用"):
        EvaluationLog(path, "audit", 3)
    assert "## 完整汇总" not in notes.notes.read_text(encoding="utf-8")
    notes.finish(summarize([row], 3))
    assert "## 完整汇总" in notes.notes.read_text(encoding="utf-8")


def test_run_notes_do_not_copy_private_inputs(tmp_path):
    data = dict(run_id="masked", question="hidden-name", status="paused", result={"secret": "SO-001"})
    path = run_note(tmp_path, "start", data)
    run_note(tmp_path, "approve", dict(data, status="write_interrupted"))
    text = path.read_text(encoding="utf-8")
    assert "paused" in text and "写后中断" in text
    assert "hidden-name" not in text and "SO-001" not in text


@pytest.mark.parametrize("file", sorted(Path("evals").glob("*.json")))
def test_reported_numbers_recompute_from_raw_runs(file):
    data = json.loads(file.read_text(encoding="utf-8"))
    counted = summarize(data["samples"], data["repeats"])
    for name, fields in data["summary"].items():
        for key, value in fields.items():
            assert counted[name][key] == value
    assert len(data["samples"]) == len(data["fixtures"]) * 2 * data["repeats"]
