import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from taskforge import __main__ as cli
from taskforge import recipes
from taskforge.agent_loop import run_agent
from taskforge.bench_agent import replay, scenarios, summarize
from taskforge.investigation import Investigation, example
from taskforge.journal import run_note
from taskforge.library import recall
from taskforge.replay import render
from taskforge.workflow import execute


def job(source=None, mode="demo", **kwargs):
    return dict(source=source if source is not None else example(), task="agent",
                mode=mode, question="test question not for export", **kwargs)


def source(*tables, needs=("owner",), key="id=a"):
    return json.dumps(dict(key=key, tables=tables, needs=needs)).encode()


class Script:
    def __init__(self, *actions):
        self.actions = iter(actions)
        self.requests = []

    def bind(self, response_format):
        self.menu = response_format["json_schema"]["schema"]["properties"]["action"]["enum"]
        return self

    def invoke(self, messages):
        self.requests.append((self.menu, messages[-1].content))
        act = next(self.actions)
        if isinstance(act, Exception):
            raise act
        if isinstance(act, tuple):
            act, then = act
        else:
            then = "observe"
        raw = json.dumps({"action": act, "then": then}) if act else "not JSON"
        return SimpleNamespace(content=raw, usage_metadata=dict(input_tokens=20, output_tokens=5, total_tokens=25))


def test_replan_reuses_evidence_and_gate_survives_resume(tmp_path):
    fake = Script(("lookup:T1", "sum:T2:F4"), "finish", "lookup:T3", "common:T3", "lookup:T4",
                  "sum:T2:F4", "sum_grouped:T2:F4", "finish")
    first = execute(tmp_path, "x", "start", job=job(mode="local"), pause_after=3, model=fake)
    assert first["status"] == "paused"
    assert first["steps"][1]["output"]["code"] == "missing_evidence"
    assert "finish" not in fake.requests[2][0] and "missing_evidence" in fake.requests[2][1]
    assert "lookup:T4" not in fake.requests[2][0]
    assert execute(tmp_path, "x", "progress")["agent"] == first["agent"]
    with pytest.raises(ValueError):
        execute(tmp_path, "x", "approve")
    result = execute(tmp_path, "x", "resume", model=fake)
    assert result["steps"][:3] == first["steps"]
    assert result["status"] == "awaiting_approval"
    assert "multiple_rows" in fake.requests[3][1]
    assert all("INC-72" not in prompt and "发布组" not in prompt for _, prompt in fake.requests)
    assert "lookup:T4" in fake.requests[4][0]
    assert "sum_grouped:T2:F4" not in fake.requests[5][0] and "sum_grouped:T2:F4" in fake.requests[6][0]
    assert len(fake.requests) == len(result["steps"]) == 8
    assert result["agent"]["tokens"] == 200
    assert result["steps"][4]["context"]["stage"] == "full"
    assert result["steps"][5]["context"]["stage"] == "recent"
    switch = next(e for e in result["agent"]["events"] if e["cause"] == "grouped_number")
    assert first["steps"][0]["call_id"] in switch["reused"]
    assert "T4 [3] ← T3 [2, 3] ← T1 [2]" in result["preview"]
    assert "owner = 发布组" in result["preview"] and "sum:minutes = 1245.00" in result["preview"]
    assert not (tmp_path / "x/report.md").exists()
    done = execute(tmp_path, "x", "approve")
    assert done["reflection"]["skill"]["action"] == "skip_dynamic"
    assert any(x.get("topic") == "replan" for x in recall(tmp_path, "agent", "调查纠错"))
    with pytest.raises(ValueError, match="证据"):
        recipes.extract(done)
    html = render(execute(tmp_path, "x", "trace"))
    note = run_note(tmp_path / "notes", "approve", done).read_text(encoding="utf-8")
    for text in (html, note):
        assert "multiple_rows" in text and "grouped_number" in text
        assert "INC-72" not in text and "发布组" not in text and "not for export" not in text


def test_contradictory_projection_on_unqueried_bound_source_blocks_finish(tmp_path):
    data = source("id,owner\na,first", "id,owner\na,second")
    result = execute(tmp_path, "x", "start", job=job(data))
    assert result["status"] == "blocked" and result["reason"] == "conflict"
    assert len(result["steps"]) == 2 and result["steps"][-1]["action"] == "finish"
    assert execute(tmp_path, "x", "resume")["steps"] == result["steps"]
    with pytest.raises(ValueError):
        execute(tmp_path, "x", "approve")


def test_model_can_skip_forecast_follow_new_key_and_change_order(tmp_path):
    data = source("id,owner\nb,b", "id,route\na,n", "route,owner\nn,team")
    model = Script(("lookup:T2", "lookup:T1"), "lookup:T3", "finish")
    run = execute(tmp_path, "x", "start", job=job(data, "local"), model=model)
    assert run["agent"]["events"][-1]["cause"] == "changed_forecast"
    assert "lookup:T3" not in model.requests[0][0] and "lookup:T3" in model.requests[1][0]
    assert "owner = team" in run["preview"]
    assert execute(tmp_path, "x", "reject")["status"] == "rejected"
    assert not (tmp_path / "x/report.md").exists()


@pytest.mark.parametrize("bad", ["", "1,2", "1,234,5", "NaN", "1e6", "0.001", "missing"])
def test_no_partial_sums(tmp_path, bad):
    data = source(f'id,hours\na,5\na,"{bad}"', needs=["sum:hours"])
    run = execute(tmp_path, "x", "start", job=job(data))
    assert run["status"] == "blocked" and run["reason"] == "no_evidence_path"
    assert run["steps"][0]["output"]["code"] == "invalid_number"
    assert "preview" not in run


@pytest.mark.parametrize("bad", [
    source("id,owner,owner\na,b,c"), source("id,owner\na"), source("id,owner\na,x", key="other=a"),
    source("id,owner\na,x", needs=["absent"]), b"{}", b"{}untrusted",
])
def test_invalid_inputs_never_allocate_task(tmp_path, bad):
    with pytest.raises(ValueError):
        execute(tmp_path, "x", "start", job=job(bad))
    assert not (tmp_path / "x").exists()


def test_invalid_repeated_and_unavailable_actions_have_no_effect(tmp_path):
    fake = Script("lookup:T1", "lookup:T1", "delete:SENSITIVE", None)
    run = execute(tmp_path, "x", "start", job=job(mode="local"), model=fake)
    assert run["status"] == "blocked" and run["reason"] == "stalled"
    assert [s["output"]["code"] for s in run["steps"]] == ["ok", "duplicate", "invalid_decision", "invalid_decision"]
    assert "SENSITIVE" not in json.dumps(run)
    assert execute(tmp_path, "x", "resume", model=fake)["status"] == "blocked"
    assert len(fake.requests) == 4


@pytest.mark.parametrize("limit", [dict(max_steps=2), dict(token_limit=50)])
def test_budget_persists_across_pauses(tmp_path, limit):
    model = Script("lookup:T1", "lookup:T3")
    execute(tmp_path, "x", "start", job=job(mode="local", **limit), pause_after=1, model=model)
    end = execute(tmp_path, "x", "resume", model=model)
    assert end["status"] == "budget_exhausted" and len(model.requests) == 2
    assert execute(tmp_path, "x", "resume", model=model)["status"] == "budget_exhausted"


def test_request_lost_in_flight_is_charged_once(tmp_path):
    fake = Script(TimeoutError("lost"))
    with pytest.raises(TimeoutError):
        execute(tmp_path, "x", "start", job=job(mode="local", token_limit=2000), model=fake)
    assert execute(tmp_path, "x", "status")["status"] == "interrupted"
    end = execute(tmp_path, "x", "resume", model=fake)
    assert end["status"] == "budget_exhausted"
    assert end["steps"][0]["output"]["code"] == "decision_interrupted"
    assert end["agent"]["tokens"] == 4096 and len(fake.requests) == 1


def test_transient_read_retry_is_bounded_then_model_can_choose_another_source(tmp_path, monkeypatch):
    real = Investigation.invoke
    def timeout(self, action, facts):
        if action == "lookup:T1":
            raise TimeoutError
        return real(self, action, facts)
    monkeypatch.setattr(Investigation, "invoke", timeout)
    data = source("id,owner\na,blue", "id,owner\na,blue")
    fake = Script("lookup:T1", "lookup:T1", "lookup:T2", "finish")
    end = execute(tmp_path, "x", "start", job=job(data, "local"), model=fake)
    assert [s["output"]["code"] for s in end["steps"]] == ["transient", "unavailable", "ok", "ok"]
    assert "lookup:T1" not in fake.requests[2][0] and "owner = blue" in end["preview"]


def test_kill_between_decision_and_observation_does_not_ask_twice(tmp_path):
    code = """
import os, sys, json
from pathlib import Path
from taskforge.investigation import Investigation
from taskforge.workflow import execute
source = json.dumps(dict(key='id=a',needs=['owner'],tables=['id,owner\\na,b'])).encode()
def die(*args):
    os._exit(77)
Investigation.invoke = die
execute(Path(sys.argv[1]), 'x', 'start', job=dict(task='agent', mode='demo', source=source, question='q'))
"""
    assert subprocess.run([sys.executable, "-c", code, str(tmp_path)], timeout=60).returncode == 77
    pending = execute(tmp_path, "x", "progress")["agent"]["pending"]
    assert pending["status"] == "pending"
    result = execute(tmp_path, "x", "resume")
    assert result["status"] == "awaiting_approval" and len(result["steps"]) == 2
    assert result["steps"][0]["call_id"] == pending["call_id"]


def test_cli_snapshots_multiple_custom_tables(monkeypatch, tmp_path, capsys):
    first, second = tmp_path / "a.csv", tmp_path / "b.csv"
    first.write_text("isbn,book\n777,novel", encoding="utf-8")
    second.write_text("book,branch\nnovel,North", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["taskforge", "agent", "--id", "book", "--input", str(first),
                                      "--input", str(second), "--key", "isbn=777",
                                      "--need", "branch", "--pause-after", "1"])
    assert cli.main() == 0
    assert json.loads(capsys.readouterr().out)["status"] == "paused"
    second.write_text("book,branch\nnovel,Changed", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["taskforge", "resume", "book"])
    assert cli.main() == 0
    assert "branch = North" in json.loads(capsys.readouterr().out)["preview"]


def test_no_untrusted_cli_fields_and_no_ambiguous_key_injection(tmp_path):
    for extra in ({"approved": True}, {"mcp": True}, {"token_limit": -1}):
        with pytest.raises(ValueError):
            execute(tmp_path, "a", "start", job=job(**extra))
    data = source("id,site\na,East\na,West", "site,owner\nEast,Lin\nWest,Yu")
    run = execute(tmp_path, "a", "start", job=job(data))
    assert run["status"] == "blocked"
    assert [s["action"] for s in run["steps"]] == ["lookup:T1", "common:T1"]


def test_archived_agent_samples_are_complete_and_recomputable():
    path = Path("evals/agent/v1")
    rows = [json.loads(s) for s in (path / "samples.jsonl").read_text(encoding="utf-8").splitlines()]
    assert summarize(rows) == json.loads((path / "summary.json").read_text(encoding="utf-8"))
    with pytest.raises(ValueError):
        summarize(rows[:-1])
    with pytest.raises(ValueError):
        summarize(rows + rows[:1])
    case = next(scenarios())
    assert not replay(case, rows[0]["steps"][:-1])
    assert not replay(case, [dict(rows[0]["steps"][0], choices=["invented"]), *rows[0]["steps"][1:]])
    rows[0]["steps"][0]["code"] = "forged"
    with pytest.raises(ValueError):
        summarize(rows)


def test_runtime_does_not_require_tables_or_specific_tool_names(tmp_path):
    class Index:
        seed, needs, alias = {}, ["title"], {"hit": "F1", "title": "F2"}
        catalog, digest, instructions = {"search": (), "read": ()}, "index-v1", "Search, then read a hit."

        def describe(self):
            return {"catalog": "local"}

        def missing(self, facts):
            return [f for f in self.needs if f not in facts]

        def options(self, facts, tried):
            if "hit" not in facts:
                return {"search": ["hit"]}
            return {} if "title" in facts else {"read": ["title"]}

        def invoke(self, action, facts):
            return SimpleNamespace(rows=[1], data={"hit": 1} if action == "search" else {"title": "alpha"})

        def accept(self, action, observation, facts, call_id):
            return "ok", observation.data

        def verify(self, facts):
            return "ok" if facts.get("title") == "alpha" else "missing_evidence"

        def report(self, facts):
            return facts["title"]

    model = Script("search", "read", "finish")
    run, report, _ = run_agent(tmp_path, {"mode": "local", "question": "q"}, Index(), model=model)
    assert [s["tool"] for s in run["steps"]] == ["search", "read", "finish"]
    assert report == "alpha"
