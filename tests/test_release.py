"""Regression tests for access boundaries, resumability and CLI privacy."""

import json
import os
from pathlib import Path
import sqlite3
import sys
from types import SimpleNamespace

import pytest

from taskforge import __main__ as cli
from taskforge import paths, sales, tools, worker
from taskforge.library import memories
from taskforge.workflow import execute

CSV = Path("examples/sales.csv").read_bytes()
JOB = dict(source=CSV, question="private-question-701", mode="demo")


def test_resume_pauses_after_new_steps(tmp_path):
    first = execute(tmp_path, "short", "start", job=JOB, pause_after=1)
    second = execute(tmp_path, "short", "resume", pause_after=1)
    assert second["status"] == "paused" and len(second["steps"]) == 2
    assert first["steps"] == second["steps"][:1]
    assert execute(tmp_path, "short", "resume")["status"] == "awaiting_approval"


def test_trace_with_notes_only_prints_paths(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    execute(cli.ROOT, "private", "start", job=JOB)
    monkeypatch.setattr(sys, "argv", ["taskforge", "trace", "private", "--html", "run.html", "--notes"])
    assert cli.main() == 0
    out = json.loads(capsys.readouterr().out)
    assert set(out) == {"status", "html", "study_notes"}
    for key in ("html", "study_notes"):
        assert JOB["question"] not in Path(out[key]).read_text(encoding="utf-8")


def test_custom_files_never_silently_mix_with_examples(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    args = SimpleNamespace(action="plan", id="p", input=Path("examples/sales.csv"), log_input=None,
                           goals=["sales", "errors"], mode="demo", mcp=False, max_steps=64, issues_at=None,
                           question=None, skill=None, with_memory=False, reuse_threshold=False)
    out = cli.planning(args)
    assert out["status"] == "blocked" and "--log-input" in out["reason"]
    assert execute(tmp_path, "p", "resume")["steps"] == []
    execute(tmp_path, "p", "revise", revision=1, changes={"logs": b""})
    preview = execute(tmp_path, "p", "resume")
    assert preview["result"]["errors"]["errors"] == {}

    args.input, args.id = None, "demo"
    assert cli.planning(args)["status"] == "paused"
    updated = execute(tmp_path, "demo", "revise", revision=1, changes={"sales": CSV})
    assert updated["status"] == "blocked" and updated["plan"]["missing_inputs"] == ["logs"]

    args.id, args.input, args.goals = "single", Path("examples/sales.csv"), ["sales"]
    assert cli.planning(args)["status"] == "paused"
    assert execute(tmp_path, "single", "resume")["result"]["sales"]["orders"] == 5


def test_modified_snapshot_cannot_be_consumed(tmp_path):
    job = dict(JOB, task="plan", log_source=b"", goals=["sales"])
    execute(tmp_path, "p", "start", job=job)
    db = sqlite3.connect(tmp_path / "p/plan.sqlite")
    try:
        with db:
            db.execute("UPDATE inputs SET data=? WHERE name='sales'", (CSV + b'\n',))
    finally:
        db.close()
    with pytest.raises(ValueError, match="快照校验"):
        execute(tmp_path, "p", "resume")
    execute(tmp_path, "p", "revise", revision=1, changes={"sales": CSV})
    assert execute(tmp_path, "p", "resume")["status"] == "awaiting_approval"


@pytest.mark.parametrize("name", ["state.sqlite", "plan.sqlite-wal", "run.lock", "lease.sqlite", "agent.sqlite-shm"])
def test_reject_linked_files_before_sqlite_or_lock(tmp_path, name):
    run = tmp_path / "safe"
    run.mkdir()
    other = tmp_path / "external"
    other.write_bytes(b"unchanged")
    os.link(other, run / name)
    with pytest.raises(ValueError, match="链接"):
        execute(tmp_path, "safe", "resume")
    with pytest.raises(ValueError, match="链接"):
        worker.work(tmp_path, run_id="safe")
    assert other.read_bytes() == b"unchanged"


def test_reject_linked_library(tmp_path):
    other = tmp_path / "external"
    other.touch()
    os.link(other, tmp_path / ".library.sqlite")
    with pytest.raises(ValueError, match="链接"):
        memories(tmp_path)
    assert not other.read_bytes()


def test_reject_windows_junction_flag(monkeypatch):
    info = SimpleNamespace(st_file_attributes=0x400, st_mode=0o40755)
    monkeypatch.setattr(Path, "lstat", lambda self: info)
    with pytest.raises(ValueError, match="重解析"):
        paths.check_local(Path("junction"), directory=True)


def test_linked_run_folder_rejected(tmp_path):
    root = tmp_path / "runs"
    root.mkdir()
    target = tmp_path / "outside"
    target.mkdir()
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target.resolve()), str((root / "alias").resolve()))
    else:
        (root / "alias").symlink_to(target, target_is_directory=True)
    with pytest.raises(ValueError, match="链接"):
        worker.work(root)
    with pytest.raises(ValueError, match="链接"):
        execute(root, "alias", "status")
    assert not list(target.iterdir())


def test_markdown_escape_existing_backslashes_and_markup():
    label = r"\[link](url)\|<test>"
    expected = r"\\\[link\](url)\\\|&lt;test&gt;"
    assert sales.safe_label(label) == expected
    assert expected in tools.log_report({"errors": {label: 1}})


def test_only_matching_mcp_output_is_accepted(monkeypatch):
    async def wrong_chart(_):
        return '<svg xmlns="http://www.w3.org/2000/svg"><text>wrong total</text></svg>'

    monkeypatch.setattr(tools, "mcp_chart", wrong_chart)
    with pytest.raises(ValueError, match="渲染"):
        tools.draw_chart(b"", {"sales_summary": {"cents_by_region": {"a": 400}}}, True)
