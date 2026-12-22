import json
from pathlib import Path

import pytest

from taskforge import bench_ci, ci_analysis
from taskforge.library import skill
from taskforge.task_spec import Task
from taskforge.tools import REGISTRY, task_for
from taskforge.worker import enqueue, work
from taskforge.workflow import execute

SOURCE = bench_ci.SOURCE.read_bytes()
JOB = dict(mode="demo", source=SOURCE, task="ci", question=REGISTRY["ci"].question)


def test_cross_domain_worker_approval_and_skill_replay(tmp_path):
    enqueue(tmp_path, "first", JOB)
    preview = work(tmp_path, run_id="first")
    assert preview["status"] == "awaiting_approval"
    assert preview["result"] == bench_ci.EXPECTED["find_unstable"]
    assert "checkout" in preview["preview"] and "catalog" not in preview["preview"]
    assert not (tmp_path / "first/report.md").exists()
    source = execute(tmp_path, "first", "approve")
    skill(tmp_path, "propose", "ci-review", source=source)
    skill(tmp_path, "approve", "ci-review")
    changed = SOURCE.replace(b'"fail"', b'"pass"')
    job = dict(JOB, skill_name="ci-review", source=changed)
    new = execute(tmp_path, "new", "start", job=job)
    assert new["status"] == "awaiting_approval" and not new["result"]["items"]
    assert new["model"] == "approved-replay"
    assert execute(tmp_path, "new", "reject")["status"] == "rejected"
    assert not (tmp_path / "new/report.md").exists()
    with pytest.raises(ValueError, match="相符"):
        skill(tmp_path, "load", "ci-review", task="logs")


def test_aggregation_and_nearest_rank():
    inspected = ci_analysis.inspect(SOURCE, {})
    groups = ci_analysis.group(None, {"inspect_ci": inspected.data})
    assert ci_analysis.summarize({"group_ci": groups.data}, "latency").data == bench_ci.EXPECTED["rank_latency"]
    assert "checkout" not in str(inspected.brief) + str(groups.brief)
    grouped = {"skipped": 0, "groups": [{"revision": "dev", "test": "case", "samples": [
        ["pass", n] for n in range(20, 0, -1)]}]}
    result = ci_analysis.summarize({"group_ci": grouped}, "latency")
    assert result.data["items"][0]["p95_ms"] == 19


@pytest.mark.parametrize("data", [b"", b"not json", b"{}", SOURCE + b"\n" + SOURCE,
                                   SOURCE.replace(b"120", b"true"), SOURCE.replace(b'"pass"', b'null')])
def test_bad_records_are_rejected(data):
    with pytest.raises(ValueError):
        ci_analysis.inspect(data, {})


def test_registry_disallows_unknown_tools_and_ambiguous_termination():
    task = task_for("ci")
    assert task.choices(["inspect_ci", "group_ci"]) == ["find_unstable", "rank_latency"]
    for paths in ((), (("a", "a"),), (("unknown",),), (*task.paths, ("inspect_ci",))):
        with pytest.raises(ValueError):
            Task(task.tools, paths, task.render)
    with pytest.raises(ValueError):
        task_for("ci", use_mcp=True)
    with pytest.raises(ValueError):
        task_for("../some_module")


def test_ci_archive():
    folder = Path("evals/ci")
    samples = [json.loads(line) for line in (folder / "samples.jsonl").read_text(encoding="utf-8").splitlines()]
    assert bench_ci.summarize(samples) == json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    with pytest.raises(ValueError, match="未完成"):
        bench_ci.summarize(samples[:-1])
