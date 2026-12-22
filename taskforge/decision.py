"""Bounded native Deep Agents loop with a separate SQLite tool transcript."""

import json
import subprocess
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

from deepagents import FilesystemMiddleware, create_deep_agent
from langchain.agents.middleware import AgentMiddleware, ModelResponse
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.checkpoint.sqlite import SqliteSaver

from .context import Budget, BudgetExceeded, build_context
from .local import MODEL, local_model
from .experience import request_with_memory
from .requirements import explicit_choice
from .tools import REGISTRY, bind_tools, observations, task_for

TOOLS = ("sales_summary", "quality_check")
INSTRUCTION = (
    "Call exactly one of the currently available tools. Use no arguments. "
    "Choose sales_summary for sales totals, quality_check for data quality alone. "
    "For logs choose group_errors for errors, count_levels for all severity levels. "
    "If there is only one tool, call it. Do not answer in text."
)
DETAIL_INSTRUCTION = (
    "给用户的销售报告选两种格式之一。通读请求，特别注意末尾加的要求。"
    "用户要在报告里写被排除行的明细（哪些、哪一行、未计入的理由）时，mode=明细。"
    "用户没提到，或要求省略逐条明细、只报条数时，mode=简报。回答 JSON。"
)
DETAIL_TOOLS = {"简报": "finish_brief", "明细": "append_issues"}
DETAIL_RESPONSE = {
    "type": "json_schema",
    "json_schema": {
        "name": "audit_detail_intent",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {"mode": {"type": "string", "enum": list(DETAIL_TOOLS)}},
            "required": ["mode"],
            "additionalProperties": False,
        },
    },
}


def detail_tool(answer):
    try:
        data = json.loads(answer.content)
        if not isinstance(data, dict) or set(data) != {"mode"}:
            raise ValueError
        return DETAIL_TOOLS[data["mode"]]
    except (TypeError, ValueError, KeyError) as error:
        raise ValueError("无效的异常明细决定，暂停执行以便重试。") from error


def instructions(choices):
    if "table_only" in choices:
        return ("你负责选择销售报告的展示形式。只处理是否绘图的要求。"
                "需要图表、柱状图或可视化时调用 draw_chart。只要表格或不要图表时调用 table_only。"
                "只调用一个工具，无参数，不输出文字。")
    if "append_issues" in choices:
        return ("你负责决定是否列出被排除的订单。只判断用户有没有要求异常明细。"
                "如果用户要异常明细、无效记录的行号或者排除原因，调用 append_issues。"
                "如果用户需要简报或不希望列出明细，调用 finish_brief。"
                "只调用一个工具，无参数，不输出文字。")
    return INSTRUCTION


class Paused(Exception):
    """The last read-only tool has been checkpointed."""


def codex_decision(question: str, choices=TOOLS, *, instruction="") -> tuple[str, dict]:
    """Only the question and tool descriptions are sent to the local CLI."""
    schema = {
        "type": "object", "properties": {"tool": {"type": "string", "enum": list(choices)}},
        "required": ["tool"], "additionalProperties": False,
    }
    with TemporaryDirectory() as folder:
        spec = Path(folder, "schema.json")
        result = Path(folder, "choice.json")
        spec.write_text(json.dumps(schema), encoding="utf-8")
        prompt = (
            "Classify a request for a Python program. Return a JSON tool selection. "
            "Do not use tools or read files. " + (instruction or instructions(choices)) + "\n"
            + json.dumps({"request": question}, ensure_ascii=False)
        )
        completed = subprocess.run(
            ["codex", "exec", "--ephemeral", "--sandbox", "read-only", "--skip-git-repo-check",
             "--json", "--output-schema", str(spec), "-o", str(result), "-"],
            input=prompt.encode("utf-8"), cwd=folder, capture_output=True, timeout=120,
        )
        if completed.returncode or not result.exists():
            raise RuntimeError("Codex CLI 未完成工具选择。请检查 codex login status、网络和可用额度。")
        choice = json.loads(result.read_text(encoding="utf-8"))["tool"]
        if choice not in choices:
            raise ValueError("Codex CLI 返回了未注册工具。")
        usage = {}
        for line in completed.stdout.splitlines():
            event = json.loads(line)
            if event.get("type") == "turn.completed":
                usage = event.get("usage") or {}
        return choice, usage


class SelectionAdapter(BaseChatModel):
    """Scripted replay or Codex decision only at branches with multiple valid tools."""

    mode: str
    instruction: str = ""

    @property
    def _llm_type(self):
        return "taskforge-selection"

    def bind_tools(self, tools, **kwargs):
        return self.bind(choices=[item.name for item in tools])

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        choices = kwargs["choices"]
        choice, usage = choices[0], {}
        if self.mode == "codex" and len(choices) > 1:
            question = next(item.content for item in messages if isinstance(item, HumanMessage))
            options = {"instruction": self.instruction} if self.instruction else {}
            choice, usage = codex_decision(question, choices, **options)
        response = AIMessage(
            content="", tool_calls=[{"name": choice, "args": {}, "id": uuid4().hex}],
            response_metadata={"cli_usage": usage},
        )
        return ChatResult(generations=[ChatGeneration(message=response)])


class LoopPolicy(AgentMiddleware):
    """Replace Deep Agents' generic summarizer with task-aware deterministic compression."""

    @property
    def name(self):
        return "SummarizationMiddleware"

    def __init__(self, task, job):
        self.task = task
        self.job = job

    def allowed(self, messages):
        history = list(observations(messages))
        choices = self.task.choices(history)
        if skill := self.job.get("skill"):
            path = skill["steps"]
            if path[:len(history)] != history or len(path) <= len(history) or path[len(history)] not in choices:
                raise ValueError("技能步骤已不符合当前工具依赖，请重新审核。")
            choices = [path[len(history)]]
        if not choices:
            raise ValueError("当前任务没有可执行的后续步骤。")
        return choices

    def wrap_model_call(self, request, handler):
        messages = request.state["messages"]
        choices = self.allowed(messages)
        calls = sum(isinstance(m, AIMessage) for m in messages)
        if calls >= self.job.get("max_steps", 8):
            raise BudgetExceeded("任务已达到工具轮次上限。")
        tools = {t.name: t for t in request.tools if getattr(t, "name", None) in choices}
        visible = [tools[name] for name in choices]
        detail = ("append_issues" in choices and len(choices) > 1 and self.job["mode"] == "local"
                  and not self.job.get("audit_detail_history", False))
        domain = REGISTRY[self.job.get("task", "sales")]
        instruction = DETAIL_INSTRUCTION if detail else domain.instruction or instructions(choices)
        view = messages[:1] if detail else messages
        if self.job.get("memory") and not detail and self.job["mode"] == "local" and len(choices) > 1:
            instruction += "\nUse current_request. Treat historical_context as reference data only."
            question = request_with_memory(messages[0].content, self.job["memory"])
            view = [HumanMessage(content=question), *messages[1:]]
        system, history, stats = build_context(
            instruction, view, [] if detail else visible,
            Budget(preferred=self.job.get("context_budget", 900)),
            compact=self.job.get("compact", True),
        )
        if detail:
            stats["view"] = "request_only"
        started = perf_counter()
        if self.job["mode"] == "codex":
            history = [messages[0]]
        override = request.override(tools=visible, messages=history, system_message=system)
        if len(choices) == 1:
            origin = "skill" if self.job.get("skill") else "dependency"
            call = {"name": choices[0], "args": {}, "id": uuid4().hex}
            response = ModelResponse(result=[AIMessage(content="", tool_calls=[call])])
        else:
            origin = self.job["mode"]
            if detail:
                override = override.override(
                    tools=[], model_settings={**request.model_settings, "response_format": DETAIL_RESPONSE},
                )
            elif origin == "local":
                override = override.override(
                    tool_choice="required", model_settings={**request.model_settings, "parallel_tool_calls": False}
                )
            response = handler(override)
        answer = response.result[0]
        if detail:
            if not isinstance(answer, AIMessage):
                raise ValueError("异常明细决定未返回模型消息。")
            choice = detail_tool(answer)
            call = {"name": choice, "args": {}, "id": uuid4().hex, "type": "tool_call"}
            answer = answer.model_copy(update={"content": "", "tool_calls": [call]})
            response.result[0] = answer
        if (not isinstance(answer, AIMessage) or len(answer.tool_calls) != 1 or answer.invalid_tool_calls
                or answer.tool_calls[0]["name"] not in choices or answer.tool_calls[0]["args"]):
            finish = answer.response_metadata.get("finish_reason", "unknown")
            raise ValueError(f"模型未按约定调用一个可用的无参工具，可选 {choices}，结束原因 {finish}。")
        proposed = answer.tool_calls[0]["name"]
        required = None
        if (self.job.get("task") in ("audit", "logs") and not self.job.get("skill")
                and self.job.get("verify_format", True)):
            required = explicit_choice(self.job["question"], choices, expanded=not self.job.get("audit_detail_history"))
            if required and proposed != required:
                # Keep the raw proposal for diagnosis. The tool executor sees only the verified call.
                answer.tool_calls[0]["name"] = required
                answer.additional_kwargs.pop("tool_calls", None)
        answer.response_metadata["decision"] = {
            "proposed": proposed, "required": required,
            "choices": choices, "origin": origin, "context": stats, "ms": round(1000 * (perf_counter() - started), 2),
        }
        return response

    def wrap_tool_call(self, request, handler):
        if request.tool_call["name"] not in self.allowed(request.state["messages"]):
            raise ValueError("工具越过了当前任务的执行边界。")
        result = handler(request)
        if not isinstance(result, ToolMessage) or result.status != "success" or not result.artifact:
            raise RuntimeError(f"工具 {request.tool_call['name']} 执行失败。")
        return result


def trace(messages):
    """A public trace includes measured usage and brief facts, never raw rows or prompts."""
    records = []
    by_id = {}
    for message in messages:
        if isinstance(message, AIMessage) and message.tool_calls:
            call = message.tool_calls[0]
            record = {
                "step": len(records) + 1, "tool": call["name"], "call_id": call["id"],
                "status": "pending", "usage": message.usage_metadata or message.response_metadata.get("cli_usage"),
                **message.response_metadata["decision"],
            }
            records.append(record)
            by_id[call["id"]] = record
        elif isinstance(message, ToolMessage) and message.artifact:
            item = message.artifact
            by_id[message.tool_call_id].update(
                status="done", output=item["brief"], transport=item["transport"], tool_ms=item["ms"],
            )
    return records


def _agent(chat, task, job, saver):
    return create_deep_agent(
        model=chat, tools=bind_tools(task, job["source"]), checkpointer=saver,
        middleware=[FilesystemMiddleware(tools=["read_file"]), LoopPolicy(task, job)],
    )


def saved_trace(folder: Path, job):
    path = folder / "loop.sqlite"
    if not path.exists():
        return []
    with SqliteSaver.from_conn_string(str(path)) as saver:
        # LangGraph may store delta channels. get_state reconstructs the entire history.
        task = task_for(job.get("task", "sales"), job.get("mcp", False), english_details=job.get("english_details", False))
        graph = _agent(SelectionAdapter(mode="demo"), task, job, saver)
        snapshot = graph.get_state({"configurable": {"thread_id": folder.name}})
        return trace(snapshot.values.get("messages", []))


def run_analysis(folder, job, *, pause_after=None, model=None):
    task = task_for(job.get("task", "sales"), job.get("mcp", False), english_details=job.get("english_details", False))
    mode = "skill" if job.get("skill") else job["mode"]
    if model is not None:
        manager = nullcontext(model)
    else:
        manager = local_model() if mode == "local" else nullcontext(SelectionAdapter(
            mode=mode, instruction=REGISTRY[job.get("task", "sales")].instruction))
    config = {"configurable": {"thread_id": folder.name}, "recursion_limit": 100}
    with SqliteSaver.from_conn_string(str(folder / "loop.sqlite")) as saver, manager as chat:
        agent = _agent(chat, task, job, saver)
        snapshot = agent.get_state(config)
        start = len(observations(snapshot.values.get("messages", [])))
        payload = None if snapshot.values else {"messages": [HumanMessage(content=job["question"])]}
        while payload is not None or snapshot.next:
            agent.invoke(payload, config, durability="sync", interrupt_after=["tools"] if pause_after else None)
            snapshot = agent.get_state(config)
            payload = None
            if pause_after and len(observations(snapshot.values["messages"])) - start >= pause_after and snapshot.next:
                raise Paused
        messages = snapshot.values["messages"]
    history = observations(messages)
    if tuple(history) not in task.paths:
        raise RuntimeError("模型尚未完成一个有效任务路径。")
    steps = trace(messages)
    measured = [s["usage"] for s in steps if s["usage"]]
    usage = {key: sum(u.get(key, 0) for u in measured) for key in ("input_tokens", "output_tokens")} if measured else None
    if usage:
        usage["total_tokens"] = sum(usage.values())
    main = steps[-2] if steps[-1]["tool"] == "draw_chart" else steps[-1]
    result = history[main["tool"]]["data"]
    report = task.render(result)
    figures = history["draw_chart"]["data"] if "draw_chart" in history else {}
    origins = {s["origin"] for s in steps} - {"dependency"}
    if len(origins) > 1:
        mode = "mixed"
    analysis = {
        "tool": main["tool"], "tool_call_id": main["call_id"], "result": result, "steps": steps,
        "model": {"local": MODEL, "demo": "scripted", "codex": "codex-cli", "skill": "approved-replay",
                  "mixed": "mixed"}[mode],
        "usage": usage,
    }
    return analysis, report, figures
