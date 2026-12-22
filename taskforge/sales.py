"""Inspect, clean and aggregate sales. Amounts are integer cents throughout."""

import csv
import io
import re
from collections import Counter
from decimal import Decimal
from html import escape


def reader_for(data: bytes) -> csv.DictReader:
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    fields = reader.fieldnames or []
    if set(fields) != {"order_id", "region", "amount"} or len(fields) != 3:
        raise ValueError("CSV 表头需要 order_id,region,amount 三列。")
    return reader


def inspect_sales(data: bytes) -> dict:
    reader = reader_for(data)
    return {"columns": reader.fieldnames, "rows": sum(1 for _ in reader), "bytes": len(data)}


def clean(data: bytes) -> dict:
    reader = reader_for(data)
    seen = {}
    issues = Counter()
    rejected = []
    count = 0
    for row in reader:
        count += 1
        order, region, value = ((row[key] or "").strip() for key in ("order_id", "region", "amount"))
        if None in row or not order or not region or not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,2})?", value):
            reason = "invalid"
        else:
            cents = int(Decimal(value) * 100)
            if order not in seen:
                seen[order] = (region, cents)
                continue
            if seen[order] != (region, cents):
                raise ValueError(f"第 {reader.line_num} 行与同一订单的其他记录冲突，请先核对。")
            reason = "duplicate"
        issues[reason] += 1
        rejected.append({"line": reader.line_num, "reason": reason})
    return {
        "stats": dict(rows=count, orders=len(seen), invalid=issues["invalid"], duplicate=issues["duplicate"]),
        "rejected": rejected,
        "valid": [list(item) for item in seen.values()],
    }


def aggregate(cleaned: dict) -> dict:
    if not cleaned["valid"]:
        raise ValueError("没有可统计的有效订单。")
    totals = Counter()
    for region, cents in cleaned["valid"]:
        totals[region] += cents
    return dict(cleaned["stats"], cents_by_region=dict(sorted(totals.items())), total_cents=sum(totals.values()))


def analyze(data: bytes, *, quality_only: bool) -> dict:
    cleaned = clean(data)
    return cleaned["stats"] if quality_only else aggregate(cleaned)


def money(cents: int) -> str:
    return f"{cents // 100:,}.{cents % 100:02d}"


def chart(totals: dict[str, int]) -> str:
    """Render the largest twelve regions. Recompute scale from the actual maximum."""
    rows = sorted(totals.items(), key=lambda pair: (-pair[1], pair[0]))[:12]
    height = 114 + 47 * len(rows)
    ceiling = max(1, rows[0][1])
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 {height}" role="img">',
        '<title>各地区销售额（元），按金额从高到低，最多显示十二个地区</title>',
        f'<rect width="760" height="{height}" fill="#f4f7f7" rx="14"/>',
        '<g font-family="Microsoft YaHei, sans-serif" fill="#193b42" font-size="15">',
        '<text x="28" y="42" font-size="21" font-weight="bold">地区销售额</text>',
        '<text x="732" y="42" text-anchor="end">金额（元）</text>',
    ]
    for index, (region, cents) in enumerate(rows):
        y = 86 + index * 47
        label = escape(region if len(region) <= 8 else region[:7] + "…")
        parts.extend([
            f'<text x="28" y="{y}">{label}</text>',
            f'<rect x="170" y="{y-16}" width="350" height="19" rx="4" fill="#deeaeb"/>',
            f'<rect x="170" y="{y-16}" width="{350*cents/ceiling:.2f}" height="19" rx="4" fill="#107a75"/>',
            f'<text x="732" y="{y}" text-anchor="end">{money(cents)}</text>',
        ])
    return "\n".join([*parts, "</g></svg>"])


def safe_label(text):
    """Keep user labels on one line and escape existing backslashes in the same pass."""
    clean = escape(" ".join(text.split()))
    return re.sub(r"([\\|\[\]*_~`])", r"\\\1", clean)


def format_report(result: dict) -> str:
    title = "销售汇总" if "total_cents" in result else "订单质量检查"
    lines = [
        f"# {title}", "",
        f"读取 {result['rows']} 行，保留 {result['orders']} 笔有效订单。"
        f"过滤 {result['duplicate']} 条重复记录和 {result['invalid']} 条无效记录。",
    ]
    if "total_cents" in result:
        lines += ["", f"销售总额 **{money(result['total_cents'])} 元**", ""]
        if result.get("chart", True):
            lines += ["![地区销售额](sales.svg)", ""]
        lines += ["| 地区 | 销售额（元） |", "|---|---:|"]
        for region, cents in result["cents_by_region"].items():
            text = safe_label(region)
            lines.append(f"| {text} | {money(cents)} |")
    if "issues" in result:
        lines += ["", "## 排除记录（最多列出前 48 条）", ""]
        for issue in result["issues"]:
            reason = "重复订单" if issue["reason"] == "duplicate" else "字段或金额无效"
            lines.append(f"- 第 {issue['line']} 行，{reason}")
        if not result["issues"]:
            lines.append("没有需要排除的记录。")
    return "\n".join(lines) + "\n"
