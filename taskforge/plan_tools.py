"""A read-only tool registry for plan nodes. Only the outer workflow may publish."""

from . import tools
from .sales import format_report, money, safe_label
from .tools import Observation


def compose(values):
    result = {name: data for name, data in values.items() if name != "chart"}
    result["chart"] = "chart" in values
    sections = ["# 联合分析报告"]
    if "sales" in values or "quality" in values:
        data = dict(values.get("sales", values.get("quality")), chart=result["chart"])
        if "issues" in values:
            data.update(values["issues"])
        sections.append("#" + format_report(data).strip())
    elif "issues" in values:
        sections.append("#" + format_report(values["issues"]).strip())
    if "chart" in values and "sales" not in values:
        sections.append("![地区销售额](sales.svg)")
    if "regions" in values:
        rows = ["## 分区复核", "", "| 地区 | 订单 | 合计（元） | 最大单笔（元） |", "|---|---:|---:|---:|"]
        for entry in values["regions"]["checks"]:
            rows.append(f"| {safe_label(entry['region'])} | {entry['orders']} | "
                        f"{money(entry['total_cents'])} | {money(entry['max_cents'])} |")
        sections.append("\n".join(rows))
    for name in ("levels", "errors"):
        if name in values:
            sections.append("#" + tools.log_report(values[name]).strip())
    return Observation({"result": result, "markdown": "\n\n".join(sections) + "\n"},
                       {"sections": list(values)})


def perform(node, source, values):
    if node.tool == "compose_report":
        return compose(values)
    if node.tool == "excluded_rows":
        clean = values["clean_orders"]
        issues = clean["rejected"][:48]
        return Observation({**clean["stats"], "issues": issues}, {"listed": len(issues)})
    if node.tool == "check_region":
        amounts = [cents for region, cents in values["clean_orders"]["valid"] if region == node.parameter]
        if not amounts or sum(amounts) != values["sales"]["cents_by_region"][node.parameter]:
            raise ValueError("分区复算与汇总金额不符。")
        return Observation(dict(region=node.parameter, orders=len(amounts), total_cents=sum(amounts),
                                max_cents=max(amounts)), {"orders": len(amounts), "matched": True})
    if node.tool == "reconcile":
        checks = [value for name, value in values.items() if name.startswith("region-")]
        if (not checks or sum(c["orders"] for c in checks) != values["sales"]["orders"]
                or sum(c["total_cents"] for c in checks) != values["sales"]["total_cents"]):
            raise ValueError("复核未覆盖所有地区和订单。")
        return Observation({"checks": checks}, {"regions": len(checks), "matched": True})
    if node.tool == "draw_chart":
        return tools.draw_chart(source, {"sales_summary": values["sales"]}, node.transport == "mcp")
    registry = {
        "inspect_csv": tools.inspect_csv, "clean_orders": tools.clean_orders, "quality_check": tools.quality_check,
        "sales_summary": tools.sales_summary, "inspect_log": tools.inspect_log,
        "count_levels": tools.count_levels, "group_errors": tools.group_errors,
    }
    return registry[node.tool](source, values)
