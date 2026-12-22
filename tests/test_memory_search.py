import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from taskforge import bench_memory, memory_search, planner
from taskforge.bench import digest
from taskforge.library import for_inference, library, note, search
from taskforge.replay import render
from taskforge.workflow import execute


def test_bm25_dense_fusion_and_injection_cutoff(monkeypatch):
    docs = {"fallback": "远程画图失败时切换本地画图", "retry": "重试原来操作", "unrelated": "付款失败"}
    monkeypatch.setattr(memory_search, "similarities",
                        lambda q, d: {"fallback": .61, "retry": .62, "unrelated": .2})
    ranked, info = memory_search.rank("画图服务断了", docs, [])
    assert list(ranked) == ["fallback"] and info["used"] == "hybrid"
    assert ranked["fallback"]["bm25_rank"] == 1 and ranked["fallback"]["vector_rank"] == 2
    assert memory_search.eligible({"retrieval": ranked["fallback"]})
    assert not memory_search.eligible({"retrieval": {**ranked["fallback"], "similarity": .54}})


def test_only_current_values_are_embedded_and_only_high_confidence_used(tmp_path, monkeypatch):
    note(tmp_path, "private", "wrong task", task="logs", keyword="private")
    note(tmp_path, "removed", "old value", task="sales", keyword="a")
    note(tmp_path, "removed", None, version=1)
    note(tmp_path, "core", "fixed", core=True)
    note(tmp_path, "topic", "old text", task="sales", keyword="visible")
    note(tmp_path, "topic", "current", task="sales", keyword="visible", version=1)
    seen = []

    def embed(q, docs):
        seen.append(docs)
        return {key: .55 for key in docs}

    monkeypatch.setattr(memory_search, "similarities", embed)
    out = search(tmp_path, "sales", "different wording")
    assert seen == [{"p:topic": "visible。current"}]
    assert [m["name"] for m in out["memory"]] == ["core", "topic"]
    assert out["memory"][1]["version"] == 2
    bounded = for_inference(tmp_path, "sales", "different wording")
    assert [m["name"] for m in bounded["memory"]] == ["core"]
    assert bounded["memory_search"]["withheld"] == 1


def test_unavailable_encoder_is_observable_and_does_not_fetch(tmp_path, monkeypatch):
    monkeypatch.setattr(memory_search, "WEIGHTS", tmp_path / "absent")
    note(tmp_path, "exact", "body", keyword="rule")
    note(tmp_path, "other", "other", keyword="synonym")
    hit = search(tmp_path, "sales", "rule")
    assert [m["name"] for m in hit["memory"]] == ["exact"]
    assert hit["memory_search"]["used"] == "keyword"
    assert hit["memory_search"]["fallback"] == "FileNotFoundError"
    assert not (tmp_path / "absent").exists()


def test_muted_archived_and_numeric_settings_are_not_dense_candidates(tmp_path, monkeypatch):
    with library(tmp_path) as db:
        for name, status in [("threshold", "active"), ("regions", "muted"), ("orders", "archived")]:
            db.execute("INSERT INTO lessons VALUES(?,?,?,?,?,1,1,1,'r','id',?)",
                       ("plan-" + name, "plan", name, "history", 3, status))
    monkeypatch.setattr(memory_search, "similarities", lambda *_: pytest.fail("must filter before embedding"))
    assert not search(tmp_path, "plan", "照旧")["memory"]
    saved, = search(tmp_path, "plan", "照旧", threshold=True)["memory"]
    assert saved["topic"] == "threshold" and saved["parameter"] == 3


class Probe:
    def __init__(self):
        self.messages = []

    def bind(self, **kwargs):
        return self

    def invoke(self, messages):
        self.messages.append(messages)
        return SimpleNamespace(content=json.dumps({"targets": ["销售汇总"]}), usage_metadata=None)


def test_current_clause_controls_injection_and_rollback_isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(memory_search, "similarities", lambda q, docs: {k: .92 for k in docs})
    note(tmp_path, "custom", "secret-note", task="plan", keyword="营业额")
    job = dict(task="plan", mode="local", question="营业额多少，不要销售图表。", hybrid_memory=True,
               source=Path("examples/sales.csv").read_bytes(), log_source=b"")
    chat = Probe()
    first = execute(tmp_path, "job", "start", job=job, model=chat)
    assert "secret-note" not in chat.messages[0][0].content
    assert "secret-note" in chat.messages[0][1].content
    assert "secret-note" not in str(chat.messages[1])
    assert [p["memory_count"] for p in first["plan"]["proposals"]] == [1, 0]
    note(tmp_path, "custom", "new-note", task="plan", keyword="营业额", version=1)
    monkeypatch.setattr(memory_search, "similarities", lambda *_: pytest.fail("resume must keep the snapshot"))
    done = execute(tmp_path, "job", "resume")
    assert done["status"] == "awaiting_approval" and done["memory"] == first["memory"]
    assert done["memory"][0]["version"] == 1 and not done["result"]["chart"]
    assert not (tmp_path / "job/report.md").exists()
    page = render(execute(tmp_path, "job", "trace"))
    assert "本地 BGE" in page and "secret-note" not in page


def test_multiclause_reference_is_not_broadcast():
    chat = Probe()
    planner.select_goals(chat, "核对账目，算一下销售额",
                         [{"keyword": "核对账目", "value": "private-once", "retrieval": {"exact": True}}])
    assert "private-once" in str(chat.messages[0])
    assert "private-once" not in str(chat.messages[1])


@pytest.mark.parametrize("folder", ["development", "holdout", "gated", "challenge", "challenge-regression"])
def test_archived_memory_experiment(folder):
    base = Path("evals/memory") / folder
    meta = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    spec = bench_memory.fixtures(meta["split"])
    assert digest(spec) == meta["cases"]
    rows = [json.loads(line) for line in (base / "samples.jsonl").read_text(encoding="utf-8").splitlines()]
    gated = meta.get("gated", False)
    summary = bench_memory.summarize(spec, meta["split"], rows, gated=gated)
    assert summary == json.loads((base / "summary.json").read_text(encoding="utf-8"))
    with pytest.raises(ValueError, match="缺少"):
        bench_memory.summarize(spec, meta["split"], rows[:-1], gated=gated)
    with pytest.raises(ValueError, match="重复"):
        bench_memory.summarize(spec, meta["split"], rows + rows[:1], gated=gated)
