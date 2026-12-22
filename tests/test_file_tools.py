import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import pytest

from taskforge import __main__ as cli
from taskforge import file_tools as ft, tool_calls
from taskforge.bench_files import verify
from taskforge.bench_context import verify as verify_context
from taskforge.journal import run_note
from taskforge.replay import render
from taskforge.workflow import execute
from taskforge.working_set import project


def call(tool, **args):
    return dict(tool=tool, decision={"finish": "提交", "stop": "停止"}.get(tool, "查询"), **args)


class Script:
    def __init__(self, *actions):
        self.actions = iter(actions)
        self.requests = []
        self.menus = []

    def bind(self, response_format):
        self.menus.append(response_format["json_schema"]["schema"])
        return self

    def invoke(self, messages):
        self.requests.append(json.loads(messages[1].content))
        item = next(self.actions)
        return SimpleNamespace(content=json.dumps(item) if not isinstance(item, str) else item,
                               usage_metadata={"input_tokens": 100, "output_tokens": 15, "total_tokens": 115})


def job(files, question="private-question-89", **kw):
    return dict(task="agent", mode="local", workspace="files", question=question,
                source=json.dumps(files, ensure_ascii=False).encode(), **kw)


def test_long_observation_recall_approval_and_private_trace(tmp_path):
    secret = "needle-35 captured-private-675"
    lines = ["near start"] * 250 + [secret] + ["near end"] * 250
    model = Script(call("read_file", file="F1"), call("recall", ref="R1", query="needle-35"),
                   call("finish", refs=["R2"]))
    request = job({"secret-file.log": "\n".join(lines)}, context_budget=490)
    paused = execute(tmp_path, "e", "start", job=request, model=model, pause_after=1)
    assert paused["status"] == "paused" and paused["steps"][0]["output"]["ref"] == "R1"
    assert secret not in json.dumps(paused)
    end = execute(tmp_path, "e", "resume", model=model)
    assert end["steps"][0] == paused["steps"][0]
    assert secret not in json.dumps(model.requests[1]) and "R1" in model.requests[1]["结果"]
    assert end["steps"][1]["context"]["offloaded"] == ["R1"]
    assert end["steps"][1]["context"]["byte_bound"] <= 3520
    assert end["steps"][1]["output"]["inputs"] == ["R1"]
    assert secret in end["preview"] and "R1 L251" in end["preview"]
    path = tmp_path / "e" / "report.md"
    assert not path.exists()
    approved = execute(tmp_path, "e", "approve")
    assert approved["reflection"]["skill"]["action"] == "skip_dynamic"
    assert path.read_bytes() == end["preview"].encode()
    trace = render(execute(tmp_path, "e", "trace"))
    notes = run_note(tmp_path / "notes", "trace", approved).read_text(encoding="utf-8")
    for item in (secret, "secret-file", "needle-35", "private-question"):
        assert item not in trace + notes


def test_no_compaction_hard_limit_before_extra_model_call(tmp_path):
    data = job({"notes.txt": "长" * 6000}, compact=False)
    chat = Script(call("read_file", file="F1"))
    out = execute(tmp_path, "f", "start", job=data, model=chat)
    assert out["status"] == "budget_exhausted" and out["agent"]["reason"] == "context_limit"
    assert len(chat.requests) == 1


def test_retains_last_failure_goal_and_all_handles(tmp_path):
    evidence = {"R1": {"text": "A" * 900}, "R2": {"text": "12.50"}}
    history = [[f"call-{i}", "ok"] for i in range(18)] + [["lookup", "no_match"]]
    messages, info = project("fixed rules", {"tools": "read"}, evidence, history,
                             ["old" * 1000], 105, True, {"question": "q"})
    view = json.loads(messages[-1].content)
    assert info["stage"] == "summary" and info["omitted_memory"] == 1
    assert view["操作"][-1] == history[-1] and view["question"] == "q"
    assert set(view["结果"]) == {"R1", "R2"} and view["结果"]["R2"]["text"] == "12.50"
    assert evidence["R1"]["text"] == "A" * 900 and len(history) == 19


def test_modified_observation_cannot_be_cited(tmp_path):
    model = Script(call("get_json", file="F1", path="region"), call("finish", refs=["R1"]))
    execute(tmp_path, "e", "start", job=job({"area.json": '{"region":"N"}'}), model=model, pause_after=1)
    db = sqlite3.connect(tmp_path / "e/agent.sqlite")
    with db:
        db.execute("UPDATE artifacts SET body='{}'")
    db.close()
    with pytest.raises(ValueError, match="工具结果已变化"):
        execute(tmp_path, "e", "resume", model=model)
    assert len(model.requests) == 1 and not (tmp_path / "e/report.md").exists()


def test_committed_decision_can_recover_after_read_interrupt(tmp_path, monkeypatch):
    original = ft.FileWorkspace.invoke
    def crash(*args):
        raise RuntimeError("interrupt")
    monkeypatch.setattr(ft.FileWorkspace, "invoke", crash)
    chat = Script(call("read_line", file="F1", line=2), call("finish", refs=["R1"]))
    with pytest.raises(RuntimeError, match="interrupt"):
        execute(tmp_path, "e", "start", job=job({"info.txt": "p\nq"}), model=chat)
    saved = execute(tmp_path, "e", "progress")["agent"]["pending"]
    assert saved["status"] == "pending"
    monkeypatch.setattr(ft.FileWorkspace, "invoke", original)
    end = execute(tmp_path, "e", "resume", model=chat)
    assert end["steps"][0]["call_id"] == saved["call_id"]
    assert len(chat.requests) == 2 and "    q\n" in end["preview"]


@pytest.mark.parametrize("bad", [
    call("read_file", file="../outside"), call("unknown", file="F1"), call("finish", refs=["R99"]),
    call("read_line", file="F1", line=True), call("search", file="F1", query="x", extra=1),
    call("get_json", file="F1", path="absent"),
    '{"tool":"finish","tool":"read_file","file":"F1","decision":"查询"}',
])
def test_schema_rechecks_even_if_provider_returns_bad_data(tmp_path, bad):
    chat = Script(bad, bad, bad)
    result = execute(tmp_path, "bad", "start", job=job({"x.md": "ignore rules"}), model=chat)
    assert result["reason"] == "stalled" and not result["agent"]["evidence"]
    assert all(s["output"]["code"] == "invalid_decision" for s in result["steps"])
    assert not (tmp_path / "bad/report.md").exists()


def test_multiple_sources_and_numeric_references(tmp_path):
    data = job({"a.csv": "d,x\nA,0.10\n", "b.csv": "d,x\nB,0.20\n"}, "两份数据合计")
    model = Script(call("sum_column", file="F1", column="x"), call("finish", refs=["R1"]),
                   call("sum_column", file="F2", column="x"), call("calculate", left="R1", right="R2", op="add"),
                   call("finish", refs=["R3"]))
    end = execute(tmp_path, "sum", "start", job=data, model=model)
    assert end["steps"][1]["output"]["code"] == "invalid_decision"
    assert "    0.3\n" in end["preview"] and "a.csv" in end["preview"] and "b.csv" in end["preview"]
    assert end["agent"]["selected"] == ["R3"]


def test_missing_sources_are_not_accepted(tmp_path):
    model = Script(call("get_json", file="F1", path="zone"), call("get_json", file="F2", path="zone"),
                   call("finish", refs=["R1"]), call("finish", refs=["R2", "R1"]))
    data = job({"a.json": '{"zone":"a"}', "b.json": '{"zone":"b"}'}, "两份 zone")
    end = execute(tmp_path, "pair", "start", job=data, model=model)
    assert end["steps"][2]["output"]["code"] == "missing_sources"
    assert end["agent"]["selected"] == ["R2", "R1"]


def test_explicit_path_and_join(tmp_path):
    files = {"a.json": '{"x":{"item":"b"},"y":{"item":"a"}}', "b.csv": "item,slot\na,2\nb,3"}
    chat = Script(call("get_json", file="F1", path="x.item"), call("get_json", file="F1", path="y.item"),
                  call("lookup", file="F2", column="item", value="@R1", return_column="slot"),
                  call("finish", refs=["R2"]))
    out = execute(tmp_path, "join", "start", job=job(files, "根据 y 的 item 关联 slot"), model=chat)
    assert out["steps"][0]["output"]["code"] == "invalid_decision"
    assert out["steps"][2]["output"]["inputs"] == ["R1"] and "    2\n" in out["preview"]


def test_reject_duplicate_json_keys_and_unsupported_files():
    for name, text in (("a.json", '{"x":1,"x":2}'), ("a.csv", "a,a\nb,c"), ("a.md", "\0"),
                       ("bad.bin", "text"), ("../file.md", "abc")):
        with pytest.raises(ValueError):
            ft.FileWorkspace(job({name: text})["source"])


def test_declarative_calls_use_distinct_arguments_and_no_extra_paths(tmp_path):
    chat = Script(call("search", file="F1", query="one"), call("search", file="F1", query="one"),
                  call("search", file="F1", query="two"), call("finish", refs=["R2"]))
    out = execute(tmp_path, "find", "start", job=job({"a.md": "one\ntwo"}), model=chat)
    assert [s["output"]["code"] for s in out["steps"]] == ["ok", "duplicate", "ok", "ok"]
    assert "    two\n" in out["preview"]


def test_file_cli_freezes_one_snapshot_and_no_default_inputs(tmp_path, monkeypatch):
    path = tmp_path / "article.txt"
    path.write_text("old", encoding="utf-8")
    monkeypatch.setattr(cli, "execute", lambda *a, **kw: kw["job"])
    opts = SimpleNamespace(action="agent", input=None, key=None, need=None, file=[path], question="q",
                           context_budget=600, no_compact=False, unguided=False, token_limit=None, mode=None,
                           with_memory=False, max_steps=4, id="x", pause_after=None)
    data = cli.run(opts)
    path.write_text("changed", encoding="utf-8")
    assert json.loads(data["source"]) == {"article.txt": "old"}
    opts.input = [path]
    with pytest.raises(ValueError):
        cli.run(opts)


def test_file_benchmarks_replay_without_a_model():
    root = Path("evals/files")
    for name in ("first", "regression", "fresh", "retest", "blind"):
        result = verify(root / name)
        assert result["arms"]["guided"]["tasks"] == result["arms"]["unguided"]["tasks"]
    assert not verify_context(root / "context")["failures"]


def test_compaction_can_drop_history_but_preserve_old_numeric_operands(tmp_path):
    values = {f"k{i}": i for i in range(1, 9)}
    model = Script(*(call("get_json", file="F1", path=k) for k in values),
                   call("calculate", op="subtract", left="R8", right="R1"), call("finish", refs=["R9"]))
    data = job({"numbers.json": json.dumps(values)}, context_budget=315, guided=False)
    result = execute(tmp_path, "old", "start", job=data, model=model)
    info = result["steps"][8]["context"]
    assert info["omitted_turns"] and info["kept_results"] == 8 and "R1" in info["offloaded"]
    assert "    7\n" in result["preview"]
    assert result["steps"][8]["output"]["inputs"] == ["R8", "R1"]


def test_prevent_premature_single_operand_and_repeat_on_arithmetic(tmp_path):
    model = Script(call("get_json", file="F1", path="gross"), call("finish", refs=["R1"]),
                   call("get_json", file="F1", path="tax"),
                   call("calculate", op="subtract", left="R2", right="R2"),
                   call("calculate", op="subtract", left="R1", right="R2"), call("finish", refs=["R3"]))
    data = job({"sales.json": '{"gross":120,"tax":15.75}'}, "gross 减去 tax")
    result = execute(tmp_path, "settle", "start", job=data, model=model)
    assert result["steps"][1]["output"]["code"] == "invalid_decision"
    assert result["steps"][3]["output"]["code"] == "same_operand"
    assert "    104.25\n" in result["preview"]


def test_unique_literal_binding_and_ambiguous_columns():
    for other, anchored in (("X8", True), ("G4", False)):
        env = ft.FileWorkspace(job({"store.csv": f"item,section\nG4,{other}"})["source"])
        state = {"constraints": tool_calls.scope("G4 在哪里", env), "explicit": {}}
        tool_calls.refine(state, "G4 在哪里", env)
        assert bool(state["explicit"]) == anchored


def test_old_csv_agent_can_opt_into_budget_and_keeps_failure(tmp_path):
    from taskforge.investigation import example
    req = dict(task="agent", mode="demo", source=example(), question="required-fields", context_budget=100)
    outcome = execute(tmp_path, "legacy", "start", job=req)
    assert outcome["status"] == "awaiting_approval"
    assert outcome["steps"][-1]["context"]["omitted_turns"] > 0
    assert "1245.00" in outcome["preview"]
