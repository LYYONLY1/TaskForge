"""Analyze supplied CI observations. Never run user tests, source code or commands."""

from collections import defaultdict, Counter
import json

from .sales import safe_label
from .task_spec import Observation, Registration, Step, Task


def inspect(source, _):
    seen = set()
    rows = []
    for line, text in enumerate(source.decode("utf-8-sig").splitlines(), 1):
        if not text.strip():
            continue
        try:
            row = json.loads(text)
        except (ValueError, RecursionError):
            raise ValueError(f"第 {line} 行不是有效 JSON。") from None
        if (not isinstance(row, dict) or set(row) != {"revision", "run", "test", "status", "ms"}
                or not all(isinstance(row[k], str) and 1 <= len(row[k]) <= 120
                           and row[k].strip() == row[k] and row[k].isprintable()
                           for k in ("revision", "run", "test"))
                or row["status"] not in ("pass", "fail", "skip")
                or type(row["ms"]) is not int or not 0 <= row["ms"] <= 86_400_000):
            raise ValueError(f"第 {line} 行测试字段无效。")
        key = row["revision"], row["run"], row["test"]
        if key in seen:
            raise ValueError(f"第 {line} 行重复记录了一次执行。")
        seen.add(key)
        rows.append(row)
        if len(rows) > 20_000:
            raise ValueError("每份输入最多 20,000 次测试执行。")
    if not rows:
        raise ValueError("需要至少一条测试记录。")
    return Observation({"rows": rows}, {"observations": len(rows)})


def group(_, previous):
    groups = defaultdict(list)
    skipped = 0
    for row in previous["inspect_ci"]["rows"]:
        if row["status"] == "skip":
            skipped += 1
            continue
        groups[row["revision"], row["test"]].append((row["status"], row["ms"]))
    data = [{"revision": rev, "test": name, "samples": records}
            for (rev, name), records in sorted(groups.items())]
    return Observation({"groups": data, "skipped": skipped}, {"groups": len(data), "skipped": skipped})


def summarize(previous, metric):
    data = previous["group_ci"]
    items = []
    for group in data["groups"]:
        samples = group["samples"]
        item = dict(test=group["test"], revision=group["revision"], runs=len(samples))
        if metric == "unstable":
            counts = Counter(status for status, _ in samples)
            if not (counts["pass"] and counts["fail"]):
                continue
            item.update(failed=counts["fail"])
        else:
            # Nearest rank, using integer arithmetic even for small samples.
            item.update(p95_ms=sorted(ms for _, ms in samples)[(95 * len(samples) - 1) // 100])
        items.append(item)
    if metric == "latency":
        items.sort(key=lambda row: -row["p95_ms"])
    result = dict(metric=metric, skipped=data["skipped"], total=len(items), items=items[:20])
    return Observation(result, {"metric": metric, "matching_groups": len(items)})


def render(result):
    unstable = result["metric"] == "unstable"
    title = "同版本结果波动" if unstable else "测试耗时排名"
    column = "失败次数" if unstable else "P95 毫秒"
    lines = [f"# {title}", "", f"匹配 {result['total']} 组，跳过 {result['skipped']} 条未执行记录。最多展示 20 组。", "",
             f"| 版本 | 测试 | 执行次数 | {column} |", "|---|---|---:|---:|"]
    for item in result["items"]:
        value = item["failed"] if unstable else item["p95_ms"]
        lines.append(f"| {safe_label(item['revision'])} | {safe_label(item['test'])} | {item['runs']} | {value} |")
    return "\n".join(lines) + "\n"


def build(_mcp, _english):
    return Task({
        "inspect_ci": Step("Validate test run records.", inspect),
        "group_ci": Step("Group attempts by revision and test, excluding skips.", group),
        "find_unstable": Step("结果波动、同版本有时通过有时失败的测试。", lambda _, p: summarize(p, "unstable")),
        "rank_latency": Step("测试执行时间、P95 延迟和最慢用例。", lambda _, p: summarize(p, "latency")),
    }, (("inspect_ci", "group_ci", "find_unstable"), ("inspect_ci", "group_ci", "rank_latency")), render)


REGISTRATION = Registration(
    "ci.jsonl", "同一版本下哪些测试有时成功有时失败？", build,
    instruction="只调用一个候选工具，参数为空。找结果波动或不稳定的测试选 find_unstable，"
                "分析耗时、速度或延迟选 rank_latency。")
