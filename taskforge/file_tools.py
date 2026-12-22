"""Host-registered, read-only tools over immutable UTF-8 inputs and verified earlier results."""

import csv
import io
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, localcontext
from hashlib import sha256
from pathlib import Path

from .paths import check_local

EXTENSIONS = {".txt", ".md", ".log", ".json", ".csv"}
MAX_RESULT = 500_000
NUMBER = re.compile(r"[+-]?[0-9]{1,16}(?:\.[0-9]{1,8})?")


class ToolError(ValueError):
    """Only constant diagnostic codes can leave a tool."""


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("JSON 存在重复键。")
    return obj


def snapshot(paths):
    if not 1 <= len(paths) <= 8:
        raise ValueError("请选择 1～8 份文本、日志、Markdown、JSON 或 CSV 文件。")
    data = {}
    for path in paths:
        check_local(path)
        if path.name.casefold() in {k.casefold() for k in data}:
            raise ValueError("输入文件名重复，请区分同名文件。")
        with path.open("rb") as stream:
            raw = stream.read(MAX_RESULT + 1)
        if len(raw) > MAX_RESULT:
            raise ValueError("每份文件最大 500 KB。")
        data[path.name] = raw.decode("utf-8-sig")
    return json.dumps(data, ensure_ascii=False).encode()


def leaves(value, prefix="", depth=0):
    if depth > 10:
        raise ValueError("JSON 层级过深。")
    if isinstance(value, (dict, list)):
        for key, child in (value.items() if isinstance(value, dict) else enumerate(value)):
            if not re.fullmatch(r"[\w-]{1,48}", str(key)):
                raise ValueError("JSON 键仅允许字母、数字、汉字、下划线与短横线。")
            name = f"{prefix}.{key}" if prefix else str(key)
            yield from leaves(child, name, depth + 1)
    elif prefix and value is not None:
        text = value if isinstance(value, str) else json.dumps(value, allow_nan=False)
        if not text.isprintable():
            raise ValueError("JSON 仅支持单行可打印的标量。")
        yield prefix, text


class Document:
    def __init__(self, name, text):
        self.name, self.text = name, text
        self.kind = Path(name).suffix.lower()
        if (not re.fullmatch(r"[\w \-.]{1,80}", name) or self.kind not in EXTENSIONS
                or not isinstance(text, str) or len(text.encode()) > MAX_RESULT or "\0" in text):
            raise ValueError("不支持的文件名、类型或长度。")
        self.lines = text.splitlines()
        self.fields = []
        if self.kind == ".csv":
            reader = csv.reader(io.StringIO(text, newline=""), strict=True)
            fields = next(reader, [])
            if (not 1 <= len(fields) <= 24 or len(set(fields)) != len(fields)
                    or not all(re.fullmatch(r"[\w -]{1,40}", f) and f.strip() for f in fields)):
                raise ValueError("CSV 应包含 1～24 个不同列名。")
            self.fields = fields
            self.rows = []
            for row in reader:
                if (len(row) != len(fields) or len(self.rows) >= 20000
                        or any(not cell.isprintable() for cell in row)):
                    raise ValueError("CSV 记录异常或超过 20,000 条。")
                self.rows.append(dict(zip(fields, row, strict=True)))
            self.numeric = [k for k in fields if self.rows and all(NUMBER.fullmatch(r[k]) for r in self.rows)]
        if self.kind == ".json":
            try:
                self.values = dict(leaves(json.loads(text, object_pairs_hook=unique, parse_float=str)))
            except RecursionError:
                raise ValueError("JSON 层级过深。") from None
            self.fields = list(self.values)
            if not 1 <= len(self.fields) <= 64:
                raise ValueError("JSON 需要 1～64 个非空标量路径。")


def decimal_text(value):
    if not value.is_finite():
        raise ToolError("invalid_number")
    return format(value, "f").rstrip("0").rstrip(".") if value.as_tuple().exponent < 0 else format(value, "f")


def number(text):
    if not NUMBER.fullmatch(text):
        raise ToolError("invalid_number")
    return Decimal(text)


@dataclass(frozen=True)
class Result:
    text: str
    source: str
    refs: tuple = ()

    def __post_init__(self):
        if not self.text.strip():
            raise ToolError("no_match")
        if len(self.text.encode()) > MAX_RESULT:
            raise ToolError("result_too_large")


def match(lines, term, source, refs=()):
    hits = [(i, line) for i, line in enumerate(lines, 1) if term.casefold() in line.casefold()]
    if not hits:
        raise ToolError("no_match")
    numbers = ",".join(str(i) for i, _ in hits[:6]) + ("…" if len(hits) > 6 else "")
    return Result("\n".join(t for _, t in hits), f"{source} L{numbers}", refs)


def read_file(doc, args, fetch):
    return Result(doc.text, doc.name)


def read_line(doc, args, fetch):
    n = args["line"]
    if n > len(doc.lines):
        raise ToolError("line_out_of_range")
    return Result(doc.lines[n - 1], f"{doc.name} L{n}")


def search(doc, args, fetch):
    return match(doc.lines, args["query"], doc.name)


def get_json(doc, args, fetch):
    key = args["path"]
    return Result(doc.values[key], f"{doc.name} {key}")


def filtered(doc, args, fetch):
    value, refs = args["value"], ()
    if re.fullmatch(r"@R[1-9]\d?", value):
        refs = (value[1:],)
        value = fetch(refs[0]).text
    return [(i, row) for i, row in enumerate(doc.rows, 2) if row[args["column"]] == value], refs


def lookup(doc, args, fetch):
    rows, refs = filtered(doc, args, fetch)
    if not rows:
        raise ToolError("no_match")
    col = args["return_column"]
    values = {row[col] for _, row in rows}
    if len(values) > 1:
        raise ToolError("ambiguous")
    indices = ",".join(str(n) for n, _ in rows[:8]) + ("…" if len(rows) > 8 else "")
    return Result(values.pop(), f"{doc.name} {col} [{indices}]", refs)


def count_rows(doc, args, fetch):
    rows, refs = filtered(doc, args, fetch)
    return Result(str(len(rows)), f"{doc.name} {args['column']} count", refs)


def sum_column(doc, args, fetch):
    key = args["column"]
    if not doc.rows:
        raise ToolError("no_match")
    with localcontext() as ctx:
        ctx.prec = 48
        total = sum(number(row[key]) for row in doc.rows)
    return Result(decimal_text(total), f"{doc.name} {key} sum [{len(doc.rows)}]")


def calculate(doc, args, fetch):
    refs = (args["left"], args["right"])
    a, b = (number(fetch(ref).text) for ref in refs)
    with localcontext() as ctx:
        ctx.prec = 48
        op = args["op"]
        if op == "divide" and not b:
            raise ToolError("zero_division")
        value = {"add": lambda: a+b, "subtract": lambda: a-b, "multiply": lambda: a*b,
                 "divide": lambda: (a/b).quantize(Decimal("0.00000001"))}[op]()
    return Result(decimal_text(value), f"{refs[0]} {op} {refs[1]}", refs)


def recall(doc, args, fetch):
    ref = args["ref"]
    return match(fetch(ref).text.splitlines(), args["query"], ref, (ref,))


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    handler: Callable[[Document | None, dict, Callable[[str], Result]], Result]
    args: dict
    kinds: tuple = ()


TOOLS = (
    Tool("search", "原文查词，返回匹配整行", search, {"query": "text"}, (".md", ".log", ".txt")),
    Tool("read_line", "取指定行，行号从1开始", read_line, {"line": "integer"}, (".md", ".log", ".txt")),
    Tool("read_file", "查看整份文件", read_file, {}, (".md", ".log", ".txt")),
    Tool("get_json", "取单个JSON字段", get_json, {"path": "field"}, (".json",)),
    Tool("lookup", "按列等值查表，取目标列", lookup,
         {"column": "field", "value": "text", "return_column": "field"}, (".csv",)),
    Tool("sum_column", "整列数值求和", sum_column, {"column": "field"}, (".csv",)),
    Tool("count_rows", "统计指定列等于某值的行数", count_rows,
         {"column": "field", "value": "text"}, (".csv",)),
    Tool("calculate", "用结果编号做四则运算", calculate,
         {"op": ("add", "subtract", "multiply", "divide"), "left": "number_ref", "right": "number_ref"}),
    Tool("recall", "按关键词回查之前结果的原文行", recall, {"ref": "ref", "query": "text"}),
)


class FileWorkspace:
    """The registry and allowed arguments come from the host, never from document contents."""

    seed = {}
    needs = ()
    catalog = {tool.name: tool for tool in TOOLS}

    def __init__(self, source):
        data = json.loads(source, object_pairs_hook=unique)
        if not isinstance(data, dict) or not 1 <= len(data) <= 8:
            raise ValueError("请指定 1～8 份文件。")
        self.docs = {f"F{i}": Document(k, v) for i, (k, v) in enumerate(data.items(), 1)}
        self.digest = sha256(source).hexdigest()

    def invoke(self, args, fetch):
        tool = self.catalog[args["tool"]]
        return tool.handler(self.docs.get(args.get("file")), args, fetch)
