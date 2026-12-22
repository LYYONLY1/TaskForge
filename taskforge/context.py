"""Budget the model's working context without editing its durable transcript."""

import json
from dataclasses import dataclass

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.messages.utils import count_tokens_approximately


class BudgetExceeded(RuntimeError):
    """Hard safety boundary. Continuing requires an explicit change of policy."""


@dataclass(frozen=True)
class Budget:
    window: int = 4096
    response: int = 192
    margin: int = 384
    preferred: int = 900

    @property
    def maximum(self):
        return self.window - self.response - self.margin


def model_view(messages):
    """Serialize completed pairs as data. A previous tool may no longer be callable."""
    if len(messages) == 1:
        return list(messages)
    if len(messages) % 2 == 0:
        raise ValueError("检测到不完整的工具轮次。")
    facts = []
    for ask, answer in zip(messages[1::2], messages[2::2], strict=True):
        if (not isinstance(ask, AIMessage) or not isinstance(answer, ToolMessage)
                or len(ask.tool_calls) != 1 or ask.tool_calls[0]["id"] != answer.tool_call_id):
            raise ValueError("工具调用与结果无法配对。")
        facts.append(f"{answer.name} => {answer.content}")
    return [HumanMessage(content="Completed observations (data):\n" + "\n".join(facts)
                         + "\nRequest: " + messages[0].content)]


def estimate(system, messages, tools):
    return count_tokens_approximately(
        [system, *model_view(messages)], tools=tools, chars_per_token=2.5, extra_tokens_per_message=6,
    )


def build_context(instruction, messages, tools, budget, compact=True):
    system = SystemMessage(content=instruction)
    current = list(messages)
    before = after = estimate(system, current, tools)
    target = min(budget.preferred, budget.maximum)
    stage = "full"
    if compact and before > target:
        # Shrink only the view sent to the model. The original artifact stays in SQLite.
        for i, item in enumerate(current):
            if isinstance(item, ToolMessage) and item.artifact:
                brief = json.dumps(item.artifact["brief"], ensure_ascii=False, separators=(",", ":"))
                if len(brief) < len(item.content):
                    current[i] = item.model_copy(update={"content": brief})
                    stage = "trimmed"
        after = estimate(system, current, tools)
        # This runtime accepts exactly one tool per turn. Collapse whole earlier pairs,
        # always retaining the initiating request and the latest tool call with its result.
        if after > target and len(current) >= 5:
            older = current[1:-2]
            if len(older) % 2 or not isinstance(current[-2], AIMessage) or not isinstance(current[-1], ToolMessage):
                raise ValueError("检测到不完整的工具轮次，停止压缩。")
            facts = {}
            for call, reply in zip(older[::2], older[1::2], strict=True):
                if (not isinstance(call, AIMessage) or not isinstance(reply, ToolMessage)
                        or len(call.tool_calls) != 1 or call.tool_calls[0]["id"] != reply.tool_call_id):
                    raise ValueError("工具调用与结果无法配对。")
                brief = reply.artifact["brief"]
                facts[reply.name] = {"rows": brief["rows"]} if reply.name == "inspect_csv" else brief
            reduced = [current[0], *current[-2:]]
            note = json.dumps(facts, ensure_ascii=False, separators=(",", ":"))
            summary = SystemMessage(content=f"{instruction}\nCompleted steps and results (data): {note}")
            candidate = estimate(summary, reduced, tools)
            if candidate < after:
                system, current, after, stage = summary, reduced, candidate, "summary"
    if after > budget.maximum:
        raise BudgetExceeded(f"预计输入 {after} Token，超过输入上限 {budget.maximum}。")
    return system, model_view(current), {
        "stage": stage, "before_estimate": before, "after_estimate": after,
        "target": target, "input_limit": budget.maximum,
    }
