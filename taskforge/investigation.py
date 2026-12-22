"""Read-only tools over a user-selected bundle. Only exact, evidenced joins are allowed."""

import csv
import io
import json
import re
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from pathlib import Path


def bundle(files, key, needs):
    """Snapshot the contents, never capabilities to reopen paths supplied by a model."""
    if not files or len(files) > 6:
        raise ValueError("请选择 1～6 份 CSV。")
    data = []
    remaining = 5_000_000
    for path in files:
        with Path(path).open("rb") as stream:
            raw = stream.read(remaining + 1)
        remaining -= len(raw)
        if remaining < 0:
            raise ValueError("输入快照合计不得超过 5 MB。")
        data.append(raw.decode("utf-8-sig"))
    return json.dumps(dict(key=key, needs=needs, tables=data), ensure_ascii=False).encode()


def example():
    directory = Path("examples/investigation")
    return bundle([directory / f"{name}.csv" for name in ("tickets", "hours", "roster", "teams")],
                  "ticket_id=INC-72", ["impact", "owner", "sum:minutes"])


@dataclass(frozen=True)
class Table:
    name: str
    key: str
    fields: tuple[str, ...]
    rows: list


def parse(name, text):
    if not isinstance(text, str):
        raise ValueError("请提供 UTF-8 CSV。")
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    headers = next(reader, [])
    if (not 2 <= len(headers) <= 12 or len(set(headers)) != len(headers)
            or any(not re.fullmatch(r"[^\W\d]\w{0,23}", item) for item in headers)):
        raise ValueError(f"{name} 需要 2～12 个唯一列名，限字母、汉字、数字或下划线。")
    rows = []
    for number, row in enumerate(reader, 2):
        if (number > 20001 or len(row) != len(headers) or not row[0].strip()
                or any(len(cell) > 256 or not cell.isprintable() for cell in row)):
            raise ValueError(f"{name} 第 {number} 条记录缺少键、字段非法或超出表格限制。")
        rows.append((number, dict(zip(headers, row, strict=True))))
    return Table(name, headers[0], tuple(headers[1:]), rows)


@dataclass(frozen=True)
class Observation:
    code: str
    values: dict
    rows: list[int]


def amounts(raw, grouped):
    # Reject partial sums, malformed separators, exponents and arbitrary coercion.
    pattern = r"[+-]?(?:[0-9]{1,12}|[0-9]{1,3}(?:,[0-9]{3}){1,3})(?:\.[0-9]{1,2})?"
    if any(not re.fullmatch(pattern, cell) for cell in raw):
        return "invalid_number", None
    if not grouped and any("," in cell for cell in raw):
        return "grouped_number", None
    return "ok", format(sum(Decimal(x.replace(",", "")) for x in raw), ".2f")


class Investigation:
    """A table's first column is its lookup key. New scalar facts can unlock other tables."""

    instructions = ("优先补缺失字段或找关联键，多个表都可使用。"
                    "lookup 取单行，multiple_rows 后用 common 取一致字段。"
                    "sum 求和，grouped_number 后用 sum_grouped 解析千分位。")

    def describe(self):
        return {"表的关联键": {t.name: t.key for t in self.tables}}

    def __init__(self, source):
        data = json.loads(source)
        if (not isinstance(data, dict) or set(data) != {"key", "needs", "tables"}
                or not isinstance(data["key"], str) or not isinstance(data["tables"], list)
                or not 1 <= len(data["tables"]) <= 6):
            raise ValueError("请提供查询键、交付字段和表格。")
        self.tables = [parse(f"T{i}", text) for i, text in enumerate(data["tables"], 1)]
        name, _, value = data["key"].partition("=")
        if (name not in {t.key for t in self.tables} or not value.strip()
                or len(value) > 256 or not value.isprintable()):
            raise ValueError("起始键必须是某张表的第一列，格式为 列名=值。")
        self.seed = {name: dict(value=value, source="input")}
        self.needs = data["needs"]
        fields = list(dict.fromkeys(f for table in self.tables for f in (table.key, *table.fields)))
        available = {f for t in self.tables for f in t.fields}
        if (not isinstance(self.needs, list) or not 1 <= len(self.needs) <= 6
                or any(not isinstance(f, str) or f.removeprefix("sum:") not in available or f == name
                       for f in self.needs) or len(set(self.needs)) != len(self.needs)):
            raise ValueError("请指定 1～6 个不同交付字段，可用 sum:列名 求和。")
        self.alias = {field: f"F{i}" for i, field in enumerate(fields, 1)}
        self.alias.update({f"sum:{k}": f"sum:{v}" for k, v in self.alias.items()})
        self.digest = sha256(source).hexdigest()
        # Backward field liveness only. No path or tool order is compiled.
        self.relevant = set(self.needs)
        while True:
            required_keys = {t.key for t in self.tables if any(
                f in self.relevant or f"sum:{f}" in self.relevant for f in t.fields)}
            if required_keys <= self.relevant:
                break
            self.relevant.update(required_keys)
        self.catalog = {}
        for table in self.tables:
            if self.relevant.intersection(table.fields):
                for tool in ("lookup", "common"):
                    self.catalog[f"{tool}:{table.name}"] = (tool, table, None)
            for field in table.fields:
                if f"sum:{field}" in self.needs:
                    for tool in ("sum", "sum_grouped"):
                        self.catalog[f"{tool}:{table.name}:{self.alias[field]}"] = (tool, table, field)
        if len(self.catalog) > 32:
            raise ValueError("同名汇总字段过多，请明确要核对的输入来源。")

    def missing(self, facts):
        return [field for field in self.needs if field not in facts]

    def options(self, facts, tried):
        options = {}
        for action, (tool, table, field) in self.catalog.items():
            if action in tried or table.key not in facts:
                continue
            if tool == "common" and tried.get(f"lookup:{table.name}") != "multiple_rows":
                continue
            if tool == "sum_grouped" and tried.get(action.replace("sum_grouped:", "sum:")) != "grouped_number":
                continue
            outputs = [f"sum:{field}"] if field else [f for f in table.fields if f in self.relevant]
            if any(item not in facts for item in outputs):
                options[action] = outputs
        return options

    def invoke(self, action, facts):
        tool, table, field = self.catalog[action]
        key = facts[table.key]["value"]
        matches = [(n, r) for n, r in table.rows if r[table.key] == key]
        rows = [i for i, _ in matches]
        if not matches:
            return Observation("no_match", {}, [])
        if field:
            code, amount = amounts([r[field] for _, r in matches], tool == "sum_grouped")
            return Observation(code, {f"sum:{field}": amount} if amount is not None else {}, rows)
        if tool == "lookup" and len(matches) > 1:
            return Observation("multiple_rows", {}, rows)
        # A nonempty value must agree across *every* selected record, including blanks.
        values = {}
        for field in table.fields:
            if field not in self.relevant:
                continue
            cells = {r[field] for _, r in matches}
            if len(cells) == 1 and (cell := cells.pop()).strip():
                values[field] = cell
        return Observation("ok" if values else "no_consensus", values, rows)

    def accept(self, action, observation, facts, call_id):
        _, table, _ = self.catalog[action]
        if any(k in facts and v != facts[k]["value"] for k, v in observation.values.items()):
            return "conflict", {}
        updates = {k: dict(value=v, source=table.name, via=table.key, call_id=call_id,
                           rows=observation.rows) for k, v in observation.values.items() if k not in facts}
        code = observation.code
        if code == "ok" and not updates:
            code = "no_new_fact"
        return code, updates

    def verify(self, facts):
        """Check even unqueried tables with bound keys. This verifier cannot supply missing facts."""
        if self.missing(facts):
            return "missing_evidence"
        for table in self.tables:
            if table.key not in facts:
                continue
            rows = [r for _, r in table.rows if r[table.key] == facts[table.key]["value"]]
            if not rows:
                continue
            for field in table.fields:
                if field in facts and any(r[field].strip() and r[field] != facts[field]["value"] for r in rows):
                    return "conflict"
                total = f"sum:{field}"
                if total in self.needs:
                    code, value = amounts([r[field] for r in rows], True)
                    if code != "ok" or value != facts[total]["value"]:
                        return "conflict"
        return "ok"

    def report(self, facts):
        lines = ["# 跨表核对结果", "", "输入快照 SHA-256  " + self.digest, "",
                 "表号按输入顺序排列，记录号从表头第 1 条开始。", ""]
        for field in self.needs:
            item = facts[field]
            proof = []
            while item["source"] != "input":
                rows = item["rows"]
                label = ", ".join(map(str, rows[:10]))
                if len(rows) > 10:
                    label += f" … 共 {len(rows)} 条"
                proof.append(f"{item['source']} [{label}]")
                item = facts[item["via"]]
            # Indented literal text, including untrusted CSV values.
            lines.extend([f"    {field} = {facts[field]['value']}", "    来源  " + " ← ".join(proof), ""])
        return "\n".join(lines) + "\n"
