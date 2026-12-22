from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from taskforge import experience
from taskforge.journal import run_note
from taskforge.library import (lesson_status, library, memories, note, recall, reflect, skill)
from taskforge.replay import render
from taskforge.workflow import execute


SMALL = Path("examples/sales.csv").read_bytes()
LARGE = Path("examples/branches.csv").read_bytes()
LOG = Path("examples/service.txt").read_bytes()
GOALS = ["sales", "regions", "levels"]
BASE = dict(task="plan", question="销售和日志", source=LARGE, log_source=LOG, mode="demo")


def preview(root, name, **options):
    job = {**BASE, **options}
    if not job.get("skill_name"):
        job.setdefault("goals", GOALS)
    initial = execute(root, name, "start", job=job)
    assert initial["status"] == "paused"
    return execute(root, name, "resume")


def finish(root, name, **options):
    assert preview(root, name, **options)["status"] == "awaiting_approval"
    return execute(root, name, "approve")


def test_core_scope_and_bounded_recall(tmp_path):
    note(tmp_path, "scope", "private preference", task="plan", core=True)
    note(tmp_path, "special", "report", task="plan", keyword="金额")
    for n in range(4):
        note(tmp_path, f"general-{n}", "一般偏好", task="plan")
    finish(tmp_path, "first", issues_at=3)
    result = recall(tmp_path, "plan", "分区复核和金额异常")
    assert [r["layer"] for r in result] == ["core"] + ["preference"] * 3 + ["experience"] * 2
    assert result[1]["name"] == "special"
    assert not recall(tmp_path, "logs", "金额和分区")
    assert not any(m.get("topic") for m in recall(tmp_path, "plan", "日志消息"))
    for n in range(3):
        note(tmp_path, f"core-{n}", "偏好", core=True)
    with pytest.raises(ValueError, match="上限"):
        note(tmp_path, "overflow", "偏好", core=True)
    note(tmp_path, "scope", None, version=1)
    assert not any(r.get("name") == "scope" for r in recall(tmp_path, "plan", "异常"))


def test_automatic_dynamic_skill_and_no_data_leak(tmp_path):
    for i in range(3):
        out = finish(tmp_path, f"train-{i}", issues_at=3, goals=GOALS[::-1] if i == 1 else GOALS)
        if i < 2:
            assert not skill(tmp_path, "list")["skills"]
            assert out["reflection"]["skill"]["count"] == i + 1
    candidate, = skill(tmp_path, "list")["skills"]
    name = candidate["name"]
    assert candidate["status"] == "pending" and candidate["origin"] == "pattern"
    assert candidate["recipe"]["goals"] == sorted(GOALS)
    assert len(set(candidate["sources"])) == 3
    assert "issues" not in candidate["recipe"]["goals"]
    shown = skill(tmp_path, "show", name)
    assert "## 操作步骤" in shown["markdown"]
    data = str([shown, memories(tmp_path), out["reflection"]])
    for marker in ("784600", "南京", "B001", "job cancelled", "region-12", "销售和日志"):
        assert marker not in data
    with pytest.raises(ValueError, match="已审核"):
        preview(tmp_path, "too-early", skill_name=name)
    skill(tmp_path, "approve", name)
    with pytest.raises(ValueError, match="叠加"):
        preview(tmp_path, "override", skill_name=name, issues_at=99)
    rerun = preview(tmp_path, "reuse", skill_name=name, source=SMALL)
    assert rerun["status"] == "awaiting_approval"
    assert rerun["skill"]["loader"] == "deepagents"
    assert rerun["model"] == "approved-replay" and rerun["usage"] is None
    assert rerun["result"]["sales"]["total_cents"] == 102900
    assert rerun["plan"]["region_count"] == 3 and "issues" not in rerun["result"]
    assert not (tmp_path / "reuse/report.md").exists()
    finish(tmp_path, "new-rule", issues_at=5)
    approved = execute(tmp_path, "reuse", "approve")
    assert approved["reflection"]["skill"]["action"] == "skip_replay"
    assert recall(tmp_path, "plan", "阈值")[0]["parameter"] == 5
    assert len(skill(tmp_path, "list")["skills"]) == 1
    skill(tmp_path, "revoke", name)
    with pytest.raises(ValueError, match="已审核"):
        preview(tmp_path, "revoked", skill_name=name)


def test_dedup_rejection_and_concurrent_retry(tmp_path):
    finish(tmp_path, "one", issues_at=3)
    result = execute(tmp_path, "one", "status")
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: reflect(tmp_path, result), range(6)))
    assert all(item == result["reflection"] for item in results)
    assert all(a["hits"] == 1 for a in memories(tmp_path)["experiences"])
    assert not skill(tmp_path, "list")["skills"]
    finish(tmp_path, "two", issues_at=3)
    finish(tmp_path, "other", issues_at=2)
    assert not skill(tmp_path, "list")["skills"]
    third = finish(tmp_path, "three", issues_at=3)
    name = third["reflection"]["skill"]["name"]
    skill(tmp_path, "reject", name)
    assert finish(tmp_path, "four", issues_at=3)["reflection"]["skill"]["action"] == "known"
    candidate, = skill(tmp_path, "list")["skills"]
    assert candidate["status"] == "rejected"


def test_late_approval_and_muted_memory(tmp_path):
    preview(tmp_path, "stale", issues_at=3)
    finish(tmp_path, "new", issues_at=5)
    older = execute(tmp_path, "stale", "approve")
    assert older["reflection"]["changes"][0]["action"] == "conflict"
    item, = recall(tmp_path, "plan", "上次阈值")
    assert item["parameter"] == 5
    repeated = preview(tmp_path, "explicit-reuse", reuse_threshold=True)
    assert repeated["plan"]["issues_at"] == 5 and repeated["plan"]["threshold_origin"] == "memory"
    assert "issues" not in repeated["plan"]["targets"]
    execute(tmp_path, "explicit-reuse", "approve")
    assert recall(tmp_path, "plan", "阈值")[0]["version"] == 1
    with pytest.raises(ValueError, match="版本"):
        lesson_status(tmp_path, item["name"], 0, "muted")
    lesson_status(tmp_path, item["name"], 1, "muted")
    finish(tmp_path, "after-mute", issues_at=4)
    assert not recall(tmp_path, "plan", "阈值")
    with pytest.raises(ValueError, match="没有可复用"):
        preview(tmp_path, "missing", reuse_threshold=True)
    lesson_status(tmp_path, item["name"], 2, "active")
    assert recall(tmp_path, "plan", "阈值")[0]["parameter"] == 5


def test_unverified_runs_never_train_and_lost_hook_is_repairable(tmp_path, monkeypatch):
    import sqlite3
    import taskforge.workflow as flow
    preview(tmp_path, "unverified", issues_at=3)
    with pytest.raises(ValueError, match="核验"):
        execute(tmp_path, "unverified", "reflect")
    execute(tmp_path, "unverified", "reject")
    assert not memories(tmp_path)["experiences"]
    preview(tmp_path, "pending", issues_at=3)
    with monkeypatch.context() as patch:
        def fail(*args, **kwargs):
            raise sqlite3.OperationalError("busy")
        patch.setattr(flow, "reflect", fail)
        out = execute(tmp_path, "pending", "approve")
    assert "warning" in out and out["status"] == "completed"
    report = tmp_path / "pending/report.md"
    stamp = report.stat().st_mtime_ns
    repaired = execute(tmp_path, "pending", "reflect")
    assert repaired["reflection"]["skill"]["count"] == 1
    assert execute(tmp_path, "pending", "resume")["reflection"] == repaired["reflection"]
    assert report.stat().st_mtime_ns == stamp
    report.write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="核验"):
        execute(tmp_path, "pending", "reflect")


class Reviewer:
    def __init__(self, answer):
        self.answer = answer
        self.requests = []

    def bind(self, **kwargs):
        return self

    def invoke(self, messages):
        self.requests.append(str(messages))
        return SimpleNamespace(content=json.dumps(self.answer), usage_metadata={})


def test_grounded_model_selection_and_fallback(tmp_path):
    for name, answer, expected in [("safe", {"topic": "regions"}, "model"),
                                    ("invalid", {"topic": "publish", "script": "private"}, "fallback")]:
        reviewer = Reviewer(answer)
        preview(tmp_path, name, issues_at=3)
        out = execute(tmp_path, name, "approve", reflect_model=True, reviewer=reviewer)
        assert out["reflection"]["selector"]["method"] == expected
        assert len(reviewer.requests) == 1 and "private" not in str(out["reflection"])
        for marker in ("784600", "南京", "B001", "job cancelled", "销售和日志"):
            assert marker not in reviewer.requests[0]
        execute(tmp_path, name, "reflect", reflect_model=True, reviewer=reviewer)
        assert len(reviewer.requests) == 1
        view = execute(tmp_path, name, "trace")
        assert "跨任务学习" in render(view)
        assert "反思策略" in run_note(tmp_path / "notes", "trace", view).read_text(encoding="utf-8")


def test_skill_doc_changed_and_legacy_skill(tmp_path):
    for n in range(3):
        job = dict(task="logs", mode="demo", question="错误分组", source=LOG)
        execute(tmp_path, f"log-{n}", "start", job=job)
        out = execute(tmp_path, f"log-{n}", "approve")
    name = out["reflection"]["skill"]["name"]
    skill(tmp_path, "approve", name)
    entry = skill(tmp_path, "load", name, task="logs")
    with library(tmp_path) as db:
        db.execute("UPDATE skill_specs SET body='changed' WHERE name=?", (name,))
        db.execute("INSERT INTO skills VALUES(?,?,?,?,?)", ("old_path", "logs", "legacy",
                                                            json.dumps(entry["steps"]), "approved"))
    with pytest.raises(ValueError, match="正文"):
        skill(tmp_path, "load", name, task="logs")
    assert skill(tmp_path, "load", "old_path", task="logs")["origin"] == "legacy"


def test_archival_preserves_core(tmp_path, monkeypatch):
    monkeypatch.setattr(experience, "MAX_ACTIVE", 1)
    note(tmp_path, "core", "永久偏好", core=True)
    finish(tmp_path, "full", issues_at=3)
    data = memories(tmp_path)
    assert {i["status"] for i in data["experiences"]} == {"active", "archived"}
    assert recall(tmp_path, "plan", "核心")[0]["name"] == "core"
    archived = next(i for i in data["experiences"] if i["status"] == "archived")
    assert lesson_status(tmp_path, archived["name"], archived["version"], "active")["status"] == "active"


def test_concurrent_sources_produce_one_candidate(tmp_path):
    names = [f"item-{i}" for i in range(4)]
    for name in names:
        preview(tmp_path, name, issues_at=3)
    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(lambda name: execute(tmp_path, name, "approve"), names))
    assert all(o["status"] == "completed" for o in outcomes)
    assert sorted(o["reflection"]["skill"]["action"] for o in outcomes) == ["collect", "collect", "known", "propose"]
    assert len(skill(tmp_path, "list")["skills"]) == 1
    assert recall(tmp_path, "plan", "阈值")[0]["version"] == 4


def test_cli_explicit_reuse_and_late_revision(tmp_path, monkeypatch, capsys):
    from taskforge import __main__ as cli
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    monkeypatch.setattr(cli, "run_note", lambda *args: "isolated")

    def run(*args):
        monkeypatch.setattr("sys.argv", ["taskforge", *args])
        assert cli.main() == 0
        return json.loads(capsys.readouterr().out)

    run("memory", "set", "my-pref", "分区复核", "--task", "plan", "--core")
    assert run("memory", "search", "--task", "plan", "账目")["memory"][0]["layer"] == "core"
    finish(tmp_path, "original", issues_at=3)
    plan = run("plan", "--id", "threshold", "--goals", "sales", "--reuse-threshold")
    assert plan["plan"]["issues_at"] == 3
    run("revise", "threshold", "--revision", "1", "--issues-at", "2")
    assert "issues" in run("resume", "threshold")["result"]
    run("approve", "threshold")
    assert run("reflect", "threshold")["reflection"]["changes"][0]["action"] == "update"
    run("skill", "propose", "threshold", "my-plan")
    assert run("skill", "show", "my-plan")["status"] == "pending"
    run("skill", "approve", "my-plan")
    result = run("plan", "--id", "test-skill", "--skill", "my-plan")
    assert result["plan"]["threshold_origin"] == "skill"
    assert result["plan"]["issues_at"] == 2
    with pytest.raises(ValueError, match="只允许更换输入"):
        execute(tmp_path, "test-skill", "revise", revision=1, changes={"issues_at": 9})


@pytest.mark.parametrize("file", sorted(Path("evals").glob("learning*/summary.json")))
def test_learning_numbers_come_from_trials(file):
    from taskforge.learning_eval import summarize
    rows = [json.loads(line) for line in file.with_name("samples.jsonl").read_text(encoding="utf-8").splitlines()]
    assert summarize(rows) == json.loads(file.read_text(encoding="utf-8"))
    pairs = [r for r in rows if r["kind"] == "pair"]
    assert len(pairs) == len({(r["case"], r["repeat"]) for r in pairs}) == 24
    for row in pairs:
        for arm in ("on", "off"):
            assert row[arm]["match"] == (set(row[arm].get("goals", [])) == set(row["expected"]))
