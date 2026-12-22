import subprocess
import sys
from pathlib import Path

import pytest

from taskforge.decision import codex_decision
from taskforge.sales import analyze
from taskforge.workflow import SimulatedStop, execute


SALES = Path("examples/sales.csv").read_bytes()
JOB = {"source": SALES, "question": "统计销售额", "mode": "demo"}


def test_rejection_and_duplicate_request(tmp_path):
    preview = execute(tmp_path, "a", "start", job=JOB)
    assert preview["status"] == "awaiting_approval"
    assert preview["result"]["total_cents"] == 102900
    assert preview["result"]["orders"] == 5
    assert preview["result"]["invalid"] == preview["result"]["duplicate"] == 1
    assert execute(tmp_path, "a", "resume") == preview
    with pytest.raises(ValueError, match="已存在"):
        execute(tmp_path, "a", "start", job=JOB)
    assert execute(tmp_path, "a", "reject")["status"] == "rejected"
    with pytest.raises(ValueError):
        execute(tmp_path, "a", "approve")
    assert not (tmp_path / "a/report.md").exists()


@pytest.mark.parametrize("tamper", [True, False])
def test_reconcile_unrecorded_export(tmp_path, tamper):
    execute(tmp_path, "b", "start", job=JOB)
    with pytest.raises(SimulatedStop):
        execute(tmp_path, "b", "approve", stop_after_write=True)
    path = tmp_path / "b/report.md"
    assert "1,029.00" in path.read_text(encoding="utf-8")
    if tamper:
        path.write_bytes(b"manually changed")
    before = path.stat()
    resumed = execute(tmp_path, "b", "resume")
    assert resumed["publication"] == ("file_mismatch" if tamper else "verified_existing")
    assert resumed["status"] == ("manual_review" if tamper else "completed")
    assert path.stat().st_mtime_ns == before.st_mtime_ns and path.stat().st_ino == before.st_ino
    assert execute(tmp_path, "b", "resume") == resumed


def test_abrupt_exit_after_link(tmp_path):
    execute(tmp_path, "c", "start", job=JOB)
    program = """
import os, sys
from pathlib import Path
from taskforge.workflow import execute
publish = os.link
def stop_after_publish(*args, **kwargs):
    publish(*args, **kwargs)
    os._exit(77)
os.link = stop_after_publish
execute(Path(sys.argv[1]), 'c', 'approve')
"""
    child = subprocess.run([sys.executable, "-c", program, str(tmp_path)], timeout=60)
    assert child.returncode == 77
    report = tmp_path / "c/report.md"
    figure = tmp_path / "c/sales.svg"
    assert not figure.exists()
    old = report.stat()
    assert execute(tmp_path, "c", "resume")["publication"] == "verified_existing"
    assert "519.00" in figure.read_text(encoding="utf-8")
    assert report.stat().st_mtime_ns == old.st_mtime_ns
    assert report.stat().st_ino == old.st_ino


def test_external_file_preserved(tmp_path):
    execute(tmp_path, "d", "start", job=JOB)
    path = tmp_path / "d/report.md"
    path.write_bytes(b"other content")
    assert execute(tmp_path, "d", "approve")["status"] == "manual_review"
    assert path.read_bytes() == b"other content"


def test_publish_after_approval_and_detect_missing_report(tmp_path):
    expected = execute(tmp_path, "e", "start", job=JOB)["preview"]
    result = execute(tmp_path, "e", "approve")
    assert result["publication"] == "created"
    artifact = Path(result["report"])
    assert artifact.read_text(encoding="utf-8") == expected
    artifact.unlink()
    assert execute(tmp_path, "e", "status")["status"] == "manual_review"
    assert not artifact.exists()


def test_conflicting_order_and_bad_path(tmp_path):
    with pytest.raises(ValueError, match="冲突"):
        analyze(SALES + b"SO-001,x,14.00\n", quality_only=False)
    with pytest.raises(ValueError):
        execute(tmp_path, "../foo", "start", job=JOB)


def test_codex_cli_contract(monkeypatch):
    def reply(args, **kwargs):
        assert b"SO-001" not in kwargs["input"]
        assert args[args.index("--sandbox") + 1] == "read-only"
        Path(args[args.index("-o") + 1]).write_text('{"tool":"quality_check"}', encoding="utf-8")
        return subprocess.CompletedProcess(args, 0, stdout=b'{"type":"turn.completed","usage":{"input_tokens":7}}')
    monkeypatch.setattr(subprocess, "run", reply)
    assert codex_decision("check sales data") == ("quality_check", {"input_tokens": 7})
