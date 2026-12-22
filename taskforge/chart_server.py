"""Bundled stdio MCP tool. It receives aggregate amounts only and cannot publish files."""

from mcp.server.fastmcp import FastMCP

from .sales import chart

server = FastMCP("taskforge-charts")


@server.tool()
def sales_chart(totals: dict[str, int]) -> str:
    """Return a sales chart for a nonempty mapping of region to integer cents."""
    if not totals or any(value < 0 for value in totals.values()):
        raise ValueError("需要至少一个非负销售额。")
    return chart(totals)


if __name__ == "__main__":
    server.run(transport="stdio")
