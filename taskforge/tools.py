"""A task defines legal paths and read-only tools. Only the workflow can publish."""

import asyncio
import json
import sys
from collections import Counter
from dataclasses import dataclass
from time import perf_counter
from typing import Callable

from langchain.tools import ToolRuntime, tool
from langchain_core.messages import ToolMessage

from . import sales


@dataclass(frozen=True)
class Observation:
    data: dict
    brief: dict
    details: list | None = None


@dataclass(frozen=True)
class Step:
    description: str
    perform: Callable[[bytes, dict], Observation]
    transport: str = "local"


@dataclass(frozen=True)
class Task:
    tools: dict[str, Step]
    paths: tuple[tuple[str, ...], ...]
    render: Callable[[dict], str]

    def choices(self, history: list[str]) -> list[str]:
        prefix = tuple(history)
        index = len(prefix)
        return list(dict.fromkeys(
            path[index] for path in self.paths if len(path) > index and path[:index] == prefix
        ))


def observations(messages) -> dict:
    return {item.name: item.artifact for item in messages if isinstance(item, ToolMessage) and item.artifact}


def bind_tools(task: Task, source: bytes):
    def make_tool(name, spec):
        terminal = all(path[-1] == name for path in task.paths if name in path)

        @tool(name, description=spec.description, return_direct=terminal, response_format="content_and_artifact")
        def perform(runtime: ToolRuntime) -> tuple[str, dict]:
            previous = observations(runtime.state["messages"])
            if name not in task.choices(list(previous)):
                raise ValueError(f"工具 {name} 的执行条件不满足。")
            started = perf_counter()
            output = spec.perform(source, {key: item["data"] for key, item in previous.items()})
            content = dict(output.brief)
            if output.details:
                content["sample"] = output.details
            return json.dumps(content, ensure_ascii=False, separators=(",", ":")), {
                "data": output.data, "brief": output.brief, "transport": spec.transport,
                "ms": round(1000 * (perf_counter() - started), 2),
            }

        return perform

    return [make_tool(name, spec) for name, spec in task.tools.items()]


async def mcp_chart(totals: dict) -> str:
    from langchain_mcp_adapters.client import MultiServerMCPClient
    from langchain_mcp_adapters.tools import load_mcp_tools

    client = MultiServerMCPClient({
        "chart": {"transport": "stdio", "command": sys.executable, "args": ["-m", "taskforge.chart_server"]},
    })
    async with asyncio.timeout(30), client.session("chart") as session:
        tools = {t.name: t for t in await load_mcp_tools(session)}
        answer = await tools["sales_chart"].ainvoke({"totals": totals})
    return answer if isinstance(answer, str) else answer[0]["text"]


def inspect_csv(source, _):
    metadata = sales.inspect_sales(source)
    return Observation(metadata, metadata)


def clean_orders(source, previous):
    rows = sales.clean(source)
    if rows["stats"]["rows"] != previous["inspect_csv"]["rows"]:
        raise ValueError("输入快照与读取时不符。")
    # Keep row details in the checkpoint. Only bounded diagnostics reach the local model.
    return Observation(rows, rows["stats"], rows["rejected"][:48])


def quality_check(_, previous):
    counts = previous["clean_orders"]["stats"]
    return Observation(counts, counts)


def sales_summary(_, previous):
    totals = sales.aggregate(previous["clean_orders"])
    brief = {"total_cents": totals["total_cents"], "region_count": len(totals["cents_by_region"])}
    return Observation(totals, brief)


def draw_chart(_, previous, use_mcp):
    totals = previous["sales_summary"]["cents_by_region"]
    if use_mcp:
        # Only send what is visible on the chart.
        top = dict(sorted(totals.items(), key=lambda item: (-item[1], item[0]))[:12])
        svg = asyncio.run(mcp_chart(top))
        if svg != sales.chart(top):
            raise ValueError("MCP 返回内容与本地渲染不一致。")
    else:
        svg = sales.chart(totals)
    return Observation({"sales.svg": svg}, {"regions_drawn": min(12, len(totals))})


def inspect_log(source, _):
    levels = Counter()
    errors = Counter()
    for line in source.decode("utf-8-sig").splitlines():
        fields = line.split(maxsplit=2)
        if len(fields) != 3 or fields[1] not in ("INFO", "WARN", "ERROR"):
            raise ValueError("日志行应包含时间、INFO/WARN/ERROR 和消息。")
        levels[fields[1]] += 1
        if fields[1] == "ERROR":
            errors[fields[2]] += 1
    return Observation({"levels": dict(levels), "errors": dict(errors)}, {"lines": sum(levels.values())})


def count_levels(_, previous):
    levels = previous["inspect_log"]["levels"]
    return Observation({"levels": levels}, levels)


def group_errors(_, previous):
    errors = previous["inspect_log"]["errors"]
    return Observation({"errors": errors}, {"distinct_errors": len(errors)})


def log_report(data):
    is_errors = "errors" in data
    counts = data["errors"] if is_errors else data["levels"]
    title = "错误消息分组" if is_errors else "日志级别统计"
    lines = [f"# {title}", "", f"共 {sum(counts.values())} 条。", ""]
    for key, n in Counter(counts).most_common():
        label = sales.safe_label(key)
        lines.append(f"- {label} × {n}")
    return "\n".join(lines) + "\n"


def table_only(_, previous):
    brief = {"table_only": True}
    return Observation(brief, brief)


def finish_audit(previous, include_issues):
    result = dict(previous["sales_summary"], chart="draw_chart" in previous)
    if include_issues:
        result["issues"] = previous["clean_orders"]["rejected"][:48]
    return Observation(result, {"chart": result["chart"], "issue_list": include_issues})


def task_for(name: str, use_mcp=False, *, english_details=False) -> Task:
    if name == "audit":
        base = task_for("sales", use_mcp)
        audit = {key: value for key, value in base.tools.items() if key != "quality_check"}
        include = "附上异常明细，逐项列出无效记录和重复订单所在行及剔除原因。"
        omit = "生成简报。仅在不需要列出异常明细时使用，只保留总数。"
        if english_details:
            include = "Include an appendix of rejected row numbers and reasons."
            omit = "Finish a brief report with no row details."
        audit.update({
            "table_only": Step("Use a table only, without a chart.", table_only),
            "append_issues": Step(include,
                                  lambda src, prev: finish_audit(prev, True)),
            "finish_brief": Step(omit,
                                 lambda src, prev: finish_audit(prev, False)),
        })
        paths = tuple(("inspect_csv", "clean_orders", "sales_summary", layout, ending)
                      for layout in ("draw_chart", "table_only")
                      for ending in ("append_issues", "finish_brief"))
        return Task(audit, paths, sales.format_report)
    if name == "logs":
        return Task({
            "inspect_log": Step("Read the service log and identify levels.", inspect_log),
            "count_levels": Step("Count each severity level for all messages.", count_levels),
            "group_errors": Step("Group ERROR messages only by their text.", group_errors),
        }, (("inspect_log", "group_errors"), ("inspect_log", "count_levels")), log_report)
    if name != "sales":
        raise ValueError("任务类型无效。")
    return Task({
        "inspect_csv": Step("Inspect the CSV schema and row count.", inspect_csv),
        "clean_orders": Step("Validate, deduplicate and clean order amounts.", clean_orders),
        "sales_summary": Step("Calculate total revenue and aggregate sales by region.", sales_summary),
        "quality_check": Step("Count invalid and duplicate rows only. No revenue analysis.", quality_check),
        "draw_chart": Step("Plot the sales totals by region.",
                           lambda src, prev: draw_chart(src, prev, use_mcp), "mcp" if use_mcp else "local"),
    }, (("inspect_csv", "clean_orders", "sales_summary", "draw_chart"),
        ("inspect_csv", "clean_orders", "quality_check")), sales.format_report)
