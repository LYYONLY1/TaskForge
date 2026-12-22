"""Versioned, synthetic evaluation contracts. No calls to business tools for gold answers."""

from dataclasses import dataclass
from pathlib import Path

from .evaluate import audits, fixtures
from .plan_eval import CASES, EXTRA

GROUPS = {"core": "工具与数据", "audit": "格式与压缩", "plan": "长任务规划",
          "recovery": "故障与审批", "memory": "跨任务记忆", "skill": "技能学习"}


@dataclass(frozen=True)
class Case:
    name: str
    suite: str
    task: str
    question: str
    goals: tuple
    source: bytes
    gold: dict
    threshold: int | None = None
    action: str = "normal"
    split: str = "new"
    smoke: bool = False

    @property
    def id(self):
        return f"{self.suite}-{self.name}"


def stats(rows, orders, invalid, duplicate):
    return dict(rows=rows, orders=orders, invalid=invalid, duplicate=duplicate)


def totals(counts, cents):
    return dict(counts, total_cents=sum(cents.values()), cents_by_region=cents)


def logs():
    return Path("examples/service.txt").read_bytes()


def small():
    return Path("examples/sales.csv").read_bytes()


def large():
    return Path("examples/branches.csv").read_bytes()


BASIC = totals(stats(7, 5, 1, 1), {"上海": 7000, "南京": 51900, "合肥": 44000})
AREAS = {
    "苏州": (12345, 2, 10000), "南京": (21000, 2, 20000), "合肥": (31255, 2, 30000),
    "上海": (40000, 1, 40000), "杭州": (50000, 1, 50000), "宁波": (60000, 1, 60000),
    "无锡": (70000, 1, 70000), "常州": (80000, 1, 80000), "徐州": (90000, 1, 90000),
    "南通": (100000, 1, 100000), "芜湖": (110000, 1, 110000), "扬州": (120000, 1, 120000),
}
COUNTS = stats(18, 15, 2, 1)
PLAN_GOLD = {
    "sales": totals(COUNTS, {k: v[0] for k, v in AREAS.items()}),
    "quality": COUNTS,
    "issues": dict(COUNTS, issues=[dict(line=i, reason="duplicate" if i == 17 else "invalid")
                                    for i in (17, 18, 19)]),
    "regions": {"checks": [dict(region=k, total_cents=v[0], orders=v[1], max_cents=v[2])
                           for k, v in sorted(AREAS.items())]},
    "levels": {"levels": {"INFO": 2, "WARN": 1, "ERROR": 3}},
    "errors": {"errors": {"upstream timeout": 2, "job cancelled": 1}},
}


def plan_case(suite, name, question, goals, *, threshold=None, smoke=False, split="new"):
    targets = set(goals)
    if threshold:
        targets.add("quality")
        if threshold <= 3:
            targets.add("issues")
    gold = {k: PLAN_GOLD[k] for k in sorted(targets - {"chart"})}
    gold["chart"] = "chart" in targets
    return Case(name, suite, "plan", question, tuple(goals), large(), gold, threshold,
                name if suite != "plan" else "normal", split, smoke)


def short(name, suite, action, *, smoke=False):
    return Case(name, suite, "sales", "请按地区汇总销售总额。", ("sales",), small(), BASIC,
                action=action, smoke=smoke)


def cases():
    mapping = {"sales_summary": "sales", "quality_check": "quality",
               "group_errors": "errors", "count_levels": "levels"}
    for name, task, data, question, tool, answer in fixtures():
        yield Case(name, "core", task, question, (mapping[tool],), data, answer,
                   split="regression", smoke=name == "base-sales")
    header = "order_id,region,amount\n"
    for name, data, answer in [
        ("cents", "a,甲,0.10\nb,甲,0.20", totals(stats(2, 2, 0, 0), {"甲": 30})),
        ("zero", "a,甲,0\nb,乙,0.00", totals(stats(2, 2, 0, 0), {"甲": 0, "乙": 0})),
        ("quoted", 'a,"南,区",99.99', totals(stats(1, 1, 0, 0), {"南,区": 9999})),
        ("precision", "a,甲,1.001\nb,乙,-2\nc,丙,0.5", stats(3, 1, 2, 0)),
        ("blank", "a,,1\n,乙,5", stats(2, 0, 2, 0)),
    ]:
        sale = "total_cents" in answer
        yield Case(name, "core", "sales", "统计地区销售总额。" if sale else "只统计无效和重复订单数量。",
                   ("sales" if sale else "quality",), (header + data).encode("utf-8-sig"), answer)
    yield Case("no-errors", "core", "logs", "把 ERROR 消息分组计数。", ("errors",),
               b"t INFO ready\nt WARN queue\n", {"errors": {}})
    for dataset in ("audit", "audit-stress"):
        for name, task, data, question, _, answer in audits(dataset):
            goals = ["sales"] + (["chart"] if answer["chart"] else []) + (["issues"] if "issues" in answer else [])
            yield Case(name, "audit", task, question, tuple(goals), data, answer,
                       action="compress" if dataset == "audit-stress" else "normal",
                       split="regression", smoke=name == "ledger")
    for name, question, goals in CASES + EXTRA:
        yield plan_case("plan", name, question, goals, threshold=3 if name == "full" else None,
                        split="regression", smoke=name == "full")
    for action in ("reject", "early", "collision", "tamper", "mcp"):
        yield short(action, "recovery", action)
    for action, question, targets in [
        ("repair", "销售汇总，日志级别。", ["sales", "levels"]),
        ("stale", "日志级别，错误分组。", ["levels", "errors"]),
        ("fallback", "销售图表，分区复核。", ["chart", "regions"]),
        ("budget", "分区复核和销售汇总。", ["regions", "sales"]),
        ("drop", "销售汇总，错误分组。", ["sales", "errors"]),
    ]:
        yield plan_case("recovery", action, question, targets, smoke=action == "repair")
    for action, question, targets in [
        ("core", "我只要销售汇总。", ["sales"]),
        ("keyword", "做一次分区复核。", ["regions"]),
        ("scope", "统计日志级别。", ["levels"]),
        ("mute", "请列出异常明细。", ["issues"]),
        ("threshold", "按地区做销售汇总。", ["sales"]),
        ("conflict", "销售汇总，质量统计。", ["sales", "quality"]),
        ("reflection", "逐地区独立复核账目。", ["regions"]),
        ("irrelevant", "合并相同的报错。", ["errors"]),
    ]:
        yield plan_case("memory", action, question, targets, threshold=3 if action in ("threshold", "conflict") else None,
                        smoke=action == "reflection")
    for action in ("pending", "reject", "revoke", "scope", "short", "insufficient"):
        yield short(action, "skill", action)
    for action in ("dynamic", "replay"):
        yield plan_case("skill", action, "销售汇总，分区复核，日志级别。", ["sales", "regions", "levels"],
                        threshold=3, smoke=action == "dynamic")


def select(suite="all", ids=()):
    registry = list(cases())
    if len({c.id for c in registry}) != len(registry):
        raise ValueError("评测场景 ID 重复。")
    result = [c for c in registry if suite in ("all", c.suite) or (suite == "smoke" and c.smoke)]
    if ids:
        if set(ids) - {c.id for c in result}:
            raise ValueError("未找到指定场景，请核对题集和 ID。")
        result = [c for c in result if c.id in ids]
    if not result:
        raise ValueError("评测集为空。")
    return result
