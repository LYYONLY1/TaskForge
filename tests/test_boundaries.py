from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from taskforge import decision
from taskforge.context import Budget, BudgetExceeded, build_context
from taskforge.evaluate import audits, detail_matches, summarize
from taskforge.requirements import explicit_choice
from taskforge.replay import render
from taskforge.workflow import execute

SALES = Path("examples/sales.csv").read_bytes()
JOB = dict(mode="demo", task="audit", source=SALES, question="按地区汇总，绘图，附异常明细。")


def test_compact_removes_only_prompt_details_and_keeps_last_fact():
    content = '{"rows":5,"sample":"' + "order-id " * 80 + '"}'
    ask = AIMessage(content="", tool_calls=[dict(name="inspect_csv", id="n", args={})])
    reply = ToolMessage(content=content, name="inspect_csv", tool_call_id="n", artifact={"brief": {"rows": 5}})
    messages = [HumanMessage(content="请检查订单"), ask, reply]
    _, view, stats = build_context("system", messages, [], Budget(preferred=100))
    assert "order-id" not in view[0].content and "请检查订单" in view[0].content
    assert '"rows":5' in view[0].content and stats["before_estimate"] > stats["after_estimate"]
    assert messages[-1].content == content
    with pytest.raises(ValueError, match="配对"):
        build_context("system", messages[:2] + [reply.model_copy(update={"tool_call_id": "x"})], [], Budget())
    with pytest.raises(BudgetExceeded):
        build_context("system", [HumanMessage(content="x" * 15000)], [], Budget(), compact=False)


def test_compaction_keeps_data_for_audit_and_trace_hides_prompt(tmp_path):
    job = dict(JOB, context_budget=220, question="private-marker", source=SALES + (SALES.splitlines()[1] + b"\n") * 45)
    run = execute(tmp_path, "r", "start", job=job)
    assert run["result"]["duplicate"] == 46
    assert len(run["result"]["issues"]) == 47
    assert any(s["context"]["stage"] == "summary" for s in run["steps"])
    trace = execute(tmp_path, "r", "trace")
    page = render(trace)
    assert page.count("<details ") == 5 and "private-marker" not in page and "SO-001" not in page
    assert "<script" not in page


def test_two_decisions_with_provider_swap_after_chart(tmp_path, monkeypatch):
    monkeypatch.setattr(decision, "local_model", lambda: nullcontext(decision.SelectionAdapter(mode="demo")))
    first = execute(tmp_path, "a", "start", job=dict(JOB, mode="local"), pause_after=4)
    mock = Mock(return_value=("finish_brief", {"input_tokens": 12, "output_tokens": 5}))
    monkeypatch.setattr(decision, "codex_decision", mock)
    result = execute(tmp_path, "a", "resume", switch_mode="codex")
    assert result["steps"][:4] == first["steps"] and result["model"] == "mixed"
    final = result["steps"][-1]
    assert final["origin"] == "codex" and final["proposed"] == "finish_brief"
    # The original request explicitly asks for an appendix, even after switching providers.
    assert final["required"] == final["tool"] == "append_issues"
    assert [issue["line"] for issue in result["result"]["issues"]] == [5, 7]
    assert result["status"] == "awaiting_approval" and not (tmp_path / "a/sales.svg").exists()
    mock.assert_called_once_with(JOB["question"], ["append_issues", "finish_brief"])


def test_payload_does_not_grant_approval_or_inject_steps(tmp_path):
    for key in ("approved", "skill", "analysis", "digest", "status"):
        with pytest.raises(ValueError, match="外部"):
            execute(tmp_path, "a", "start", job={**JOB, key: True})


def test_bad_tool_call_never_reaches_export(tmp_path, monkeypatch):
    monkeypatch.setattr(decision, "codex_decision", lambda *args: ("write_file", {}))
    with pytest.raises(ValueError, match="无参工具"):
        execute(tmp_path, "bad", "start", job=dict(JOB, mode="codex"))
    assert not (tmp_path / "bad/report.md").exists()
    assert len(execute(tmp_path, "bad", "status")["steps"]) == 3


def test_metrics_include_failure_in_denominator_and_exclude_unpaired_usage():
    rows = [
        dict(case="a", arm="full", repeat=1, passed=True, usage={"input_tokens": 10}),
        dict(case="a", arm="full", repeat=2, passed=True, usage={"input_tokens": 20}),
        dict(case="a", arm="compact", repeat=1, passed=True, usage={"input_tokens": 7}),
        dict(case="a", arm="compact", repeat=2, passed=False, failure="timeout"),
    ]
    result = summarize(rows, 2)
    assert result["paired_input"] == {"pairs": 1, "full": 10, "compact": 7, "reduction_pct": 30.0}
    assert result["compact"]["trials"] == 2 and result["compact"]["stable"] == 0
    assert result["full"]["stable"] == 1


def test_contract_is_narrow_and_preserves_raw_model_choice(tmp_path, monkeypatch):
    choices = ["append_issues", "finish_brief"]
    assert explicit_choice("只要销售结果", choices) is None
    assert explicit_choice("无需列出异常明细", choices) == "finish_brief"
    with pytest.raises(ValueError, match="冲突"):
        explicit_choice("需要异常明细，不要异常明细", choices)
    mock = Mock(side_effect=[("table_only", {}), ("finish_brief", {})])
    monkeypatch.setattr(decision, "codex_decision", mock)
    result = execute(tmp_path, "format", "start",
                     job=dict(JOB, mode="codex", question="需要图表，附上异常明细。"))
    assert result["steps"][-1]["proposed"] == "finish_brief"
    assert result["steps"][-1]["tool"] == "append_issues"
    assert result["result"]["chart"] and len(result["result"]["issues"]) == 2
    assert result["status"] == "awaiting_approval"


@pytest.mark.parametrize("compact", [True, False])
def test_detail_selection_uses_original_request_after_resume(tmp_path, compact):
    """Exercise the real graph and inspect model inputs without running a server."""
    from langchain_core.outputs import ChatGeneration, ChatResult

    _, task, source, question, _, expected = next(audits("audit-stress"))

    class InspectModel(decision.SelectionAdapter):
        def _generate(self, messages, **kwargs):
            if "response_format" not in kwargs:
                return super()._generate(messages, **kwargs)
            assert len(messages) == 2 and messages[-1].content == question
            assert "clean_orders" not in messages[0].content
            assert "Completed observations" not in messages[0].content
            answer = AIMessage(content='{"mode":"明细"}')
            return ChatResult(generations=[ChatGeneration(message=answer)])

    class TableModel(InspectModel):
        def bind_tools(self, tools, **kwargs):
            assert {tool.name for tool in tools} == {"draw_chart", "table_only"}
            return self.bind(choices=["table_only"])

    model = TableModel(mode="demo")
    job = dict(mode="local", source=source, question=question, task=task, compact=compact, context_budget=300)
    paused = execute(tmp_path, "r", "start", job=job, pause_after=4, model=model)
    result = execute(tmp_path, "r", "resume", model=model)
    assert result["steps"][:4] == paused["steps"]
    assert (result["steps"][3]["context"]["stage"] != "full") == compact
    assert result["steps"][4]["context"]["view"] == "request_only"
    assert result["result"] == expected and len(expected["issues"]) == 22
    assert detail_matches(result["preview"], expected)
    assert not detail_matches(result["preview"].replace("第 28 行", "第 27 行"), expected)


@pytest.mark.parametrize("value", ['{}', '{"mode":false}', '{"mode":"明细","other":1}', '明细'])
def test_invalid_structured_detail_never_defaults_to_brief(value):
    with pytest.raises(ValueError, match="异常明细"):
        decision.detail_tool(AIMessage(content=value))


def test_detail_contract_checks_scope_and_negation():
    tools = ["append_issues", "finish_brief"]
    assert explicit_choice("请把未参与计算的订单清单附在文末", tools) == "append_issues"
    assert explicit_choice("请分别标出无效订单的行号", tools) == "append_issues"
    assert explicit_choice("别列异常的行号", tools) == "finish_brief"
    assert explicit_choice("请列出每个地区的汇总，排除无效订单", tools) is None
    assert explicit_choice("异常只报个数", tools) is None
    with pytest.raises(ValueError, match="冲突"):
        explicit_choice("请附上剔除记录的清单，不要列出异常明细", tools)
