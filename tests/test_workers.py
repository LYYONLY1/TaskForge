import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from taskforge import worker
from taskforge.workflow import execute

JOB = dict(mode="demo", source=Path("examples/sales.csv").read_bytes(), question="销售报表")


def test_claim_atomic_and_old_token_cannot_finish(tmp_path, monkeypatch):
    worker.enqueue(tmp_path, "a", JOB)
    path = tmp_path / "a/lease.sqlite"
    now = 100
    monkeypatch.setattr(worker.time, "time", lambda: now)
    with ThreadPoolExecutor(max_workers=2) as pool:
        owners = list(pool.map(lambda _: worker.claim(path, 10), range(2)))
    assert owners.count(None) == 1
    old = next(filter(None, owners))
    now += 7
    worker.heartbeat(path, old, 10)
    now += 5
    assert worker.claim(path, 10) is None
    now += 6
    new = worker.claim(path, 10)
    assert new and old != new
    with pytest.raises(worker.LostLease):
        worker.heartbeat(path, old, 10, "finished")
    worker.heartbeat(path, new, 10, "finished")
    assert worker.details(path)["attempts"] == 2


def test_process_death_resume_from_tool_checkpoint(tmp_path):
    worker.enqueue(tmp_path, "lost", JOB)
    program = """
import os, sys
from pathlib import Path
from taskforge.worker import claim
from taskforge.workflow import execute
root = Path(sys.argv[1])
assert claim(root / 'lost/lease.sqlite', 1)
paused = execute(root, 'lost', 'resume', pause_after=2)
assert len(paused['steps']) == 2
os._exit(79)
"""
    child = subprocess.run([sys.executable, "-c", program, str(tmp_path)], timeout=60)
    assert child.returncode == 79
    before = execute(tmp_path, "lost", "status")
    with worker.transaction(tmp_path / "lost/lease.sqlite") as db:
        db.execute("UPDATE lease SET expires=0")
    resumed = worker.work(tmp_path, seconds=3)
    assert resumed["steps"][:2] == before["steps"]
    assert resumed["worker"]["attempts"] == 2 and resumed["status"] == "awaiting_approval"
    assert not (tmp_path / "lost/report.md").exists()
    assert worker.work(tmp_path)["status"] == "idle"


def test_worker_never_finishes_pending_export(tmp_path):
    from taskforge.workflow import SimulatedStop
    worker.enqueue(tmp_path, "b", JOB)
    execute(tmp_path, "b", "resume")
    with pytest.raises(SimulatedStop):
        execute(tmp_path, "b", "approve", stop_after_write=True)
    assert worker.work(tmp_path)["status"] == "approved"
    assert execute(tmp_path, "b", "resume")["status"] == "completed"
