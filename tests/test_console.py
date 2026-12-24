import json
import re
import threading
import time

import httpx
import pytest

from taskforge.console import Console, make_server
from taskforge.console_jobs import build_job


def wait(console, **data):
    console.command(data)
    deadline = time.monotonic() + 25
    while console.state()["busy"] and time.monotonic() < deadline:
        time.sleep(.02)
    state = console.state()
    assert not state["busy"] and not state["error"], state["error"]
    return state["run"]


def test_resume_persisted_checkpoints_and_gate_publication(tmp_path):
    console = Console(tmp_path)
    first = wait(console, op="start", kind="investigation", mode="demo", single=True)
    key = first["run_id"]
    assert first["status"] == "paused" and len(first["steps"]) == 1
    session = Console(tmp_path)
    assert session.state()["run"] == first
    with pytest.raises(ValueError):
        session.command(dict(op="resume", id=key, step=0))
    run = wait(session, op="resume", id=key, step=1)
    assert run["status"] == "awaiting_approval" and first["steps"] == run["steps"][:1]
    assert not (tmp_path / key / "report.md").exists()
    with pytest.raises(ValueError):
        session.command(dict(op="approve", id=key, digest="outdated"))
    done = wait(session, op="approve", id=key, digest=run["files"]["report.md"])
    assert done["status"] == "completed" and run["preview"] == done["preview"]
    assert done["reflection"]["skill"]["action"] == "skip_dynamic"
    with pytest.raises(ValueError):
        session.command(dict(op="select", id="../other"))


def test_plan_confirmation_pause_and_rejection(tmp_path):
    console = Console(tmp_path)
    plan = wait(console, op="start", kind="plan", mode="demo")
    key = plan["run_id"]
    assert plan["status"] == "paused" and plan["plan"]["goals"] and not plan["steps"]
    console.command(dict(op="resume", id=key, step=0))
    console.command(dict(op="pause", id=key))
    for _ in range(500):
        if not console.state()["busy"]:
            break
        time.sleep(.02)
    run = console.state()["run"]
    assert run["status"] == "paused" and run["steps"]
    review = wait(console, op="resume", id=key, step=len(run["steps"]))
    assert review["status"] == "awaiting_approval"
    rejected = wait(console, op="reject", id=key, digest=review["files"]["report.md"])
    assert rejected["status"] == "rejected" and not (tmp_path / key / "report.md").exists()


def test_skill_learning_and_review(tmp_path):
    console = Console(tmp_path)
    for _ in range(3):
        run = wait(console, op="start", kind="logs", mode="demo")
        wait(console, op="approve", id=run["run_id"], digest=run["files"]["report.md"])
    item, = console.command({"op": "library"})["skills"]
    assert item["status"] == "pending" and len(item["sources"]) == 3
    console.command(dict(op="review", name=item["name"], decision="approve"))
    run = wait(console, op="start", mode="demo", kind="logs", skill=item["name"])
    assert run["status"] == "awaiting_approval"


def test_inputs_are_snapshots_not_paths():
    params = dict(kind="files", mode="local", files=[dict(name="data.txt", text="hello")])
    assert json.loads(build_job(params, ["local"])["source"]) == {"data.txt": "hello"}
    for bad in [dict(mode="codex"), dict(kind="audit"), dict(files=[dict(name="../data.txt", text="x")]),
                dict(files=[dict(name="data.txt", path="private.txt")]), dict(budget=4000)]:
        with pytest.raises(ValueError):
            build_job({**params, **bad}, ["local"])


def test_http_scoped_to_current_loopback_session(tmp_path):
    with make_server(0, Console(tmp_path)) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            base = "http://" + server.authority
            with httpx.Client(base_url=base, trust_env=False) as client:
                doc = client.get("/")
                assert "no-store" in doc.headers["cache-control"]
                token = re.search(r'<meta name="taskforge-session" content="([a-f0-9]+)"', doc.text)[1]
                assert client.get("/api/state").status_code == 403
                assert client.get("/", headers={"Host": "other.example"}).status_code == 403
                client.headers["X-TaskForge"] = token
                assert client.get("/api/state").json()["run"] is None
                assert client.get("/var/runs").status_code == 404
                for origin in ("https://other.example", "null", ""):
                    assert client.post("/api/command", json={"op": "library"},
                                       headers={"Origin": origin}).status_code == 403
                client.headers["Origin"] = base
                assert client.post("/api/command", json={"op": "library"}).json()["skills"] == []
                assert client.post("/api/command", json={"op": "shell"}).status_code == 400
        finally:
            server.shutdown()
            worker.join()
