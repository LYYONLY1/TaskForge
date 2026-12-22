"""Evidence-based lessons. No user questions, tool bodies or free-form model text enter the store."""

import json
import re
from contextlib import nullcontext

from langchain_core.messages import HumanMessage, SystemMessage

from .local import MODEL, local_model

# Each experience is scoped to its task and matched by intent, not by the most recent run alone.
TOPICS = {
    "replan": (r"取证|调查|重规划|纠错", "调查中曾切换工具完成取证。多行只采信一致字段，数值格式需逐行核对。"),
    "threshold": (r"阈值|剔除|明细|质量|异常|重复|无效", "上次显式使用的剔除阈值为 {} 条。新任务需确认是否沿用。"),
    "fallback": (r"图|mcp|绘制", "MCP 绘图曾失败，本地绘图已通过核验。必要时检查备用绘图路径。"),
    "recovery": (r"恢复|重试|中断|核验|导出", "写后恢复曾核验已有文件。重试应先核对当前审批摘要。"),
    "logs": (r"日志|错误分组|error|报错", "历史日志输入曾阻塞。读取前确认每行有时间、级别和消息。"),
    "orders": (r"订单|销售|金额|清洗", "订单分支曾阻塞。核对列名、金额与重复订单冲突。"),
    "format": (r"明细|图|简报|列出|逐条|行号", "模型建议曾被明确格式要求纠正。核对当前请求中的图表和明细条件。"),
    "regions": (r"地区|分区|区域|复核", "分区复核曾通过。应按本次输入重新生成各区任务，复核总笔数及总额。"),
    "details": (r"明细|异常|过滤|剔除|无效|重复", "曾核验剔除明细。需要明细时从本次清洗结果中取回行号和原因。"),
    "compressed": (r"上下文|压缩|长任务|长表", "曾裁剪冗长的工具历史。检查点仍保留原始工具结果。"),
}
MAX_ACTIVE = 12
MAX_ARCHIVED = 24


def signals(result):
    """Tie each possible lesson to a verified tool call."""
    plan = result.get("plan", {})
    attempts = result["steps"]
    active = {node["call_id"] for node in plan.get("nodes", {}).values()}
    steps = [s for s in attempts if s["status"] == "done" and (not active or s["call_id"] in active)]
    tools = {s["tool"]: s for s in steps}
    found = {}

    def add(topic, step, parameter=None):
        found[topic] = dict(topic=topic, evidence=step["call_id"], parameter=parameter,
                            summary=TOPICS[topic][1].format(parameter))

    if (plan.get("issues_at") and "quality_check" in tools and not result.get("skill")
            and plan.get("threshold_origin", "explicit") == "explicit"):
        add("threshold", tools["quality_check"], plan["issues_at"])
        found["threshold"]["expected_version"] = plan.get("threshold_version", 0)
    for failed in attempts:
        recovered = tools.get(failed["tool"])
        if failed["status"] != "blocked" or not recovered:
            continue
        if failed["transport"] == "mcp" and recovered["transport"] == "local":
            add("fallback", recovered)
        elif failed["tool"] == "inspect_log":
            add("logs", recovered)
        elif failed["tool"] in {"inspect_csv", "clean_orders"}:
            add("orders", recovered)
    if result["publication"] == "verified_existing":
        add("recovery", steps[-1])
    if result["task"] == "agent":
        for step in steps:
            if step["tool"] in ("sum_grouped", "common"):
                add("replan", step)
                break
    for s in steps:
        if s.get("proposed") and s["proposed"] != s["tool"]:
            add("format", s)
        if s["context"]["stage"] != "full":
            add("compressed", s)
    if "reconcile" in tools:
        add("regions", tools["reconcile"])
    for tool in ("append_issues", "excluded_rows"):
        if tool in tools:
            add("details", tools[tool])
    return found


def choose(found, use_model, model):
    """The optional model may prioritize one grounded lesson. It cannot author content."""
    keys = list(found)
    if not keys:
        return [], dict(method="skip", reason="没有可复用的事件")
    selected = keys[:2]
    if not use_model:
        return selected, dict(method="rules")
    schema = {"type": "object", "properties": {"topic": {"type": "string", "enum": keys + ["skip"]}},
              "additionalProperties": False, "required": ["topic"]}
    payload = [{"topic": k, "lesson": found[k]["summary"]} for k in keys]
    try:
        with (nullcontext(model) if model is not None else local_model()) as chat:
            bound = chat.bind(response_format={"type": "json_schema", "json_schema": {
                "name": "reflection", "strict": True, "schema": schema}})
            answer = bound.invoke([
                SystemMessage(content="审核已完成任务的脱敏证据。选一条最利于后续避免失败的经验。无价值选 skip。"),
                HumanMessage(content=json.dumps(payload, ensure_ascii=False))])
        choice = json.loads(answer.content)
        if not isinstance(choice, dict) or set(choice) != {"topic"} or choice["topic"] not in keys + ["skip"]:
            raise ValueError("反思输出超出候选范围。")
        topic = choice["topic"]
        # An explicit setting is recorded separately from optional advice.
        picks = [topic] if topic != "skip" else []
        if "threshold" in found and "threshold" not in picks:
            picks.append("threshold")
        return picks, dict(method="model", model=MODEL, selected=topic, usage=answer.usage_metadata)
    except Exception as error:
        return selected, dict(method="fallback", error=type(error).__name__)


def maintain(db):
    db.execute("""UPDATE lessons SET status='archived',version=version+1 WHERE name IN (
        SELECT name FROM lessons WHERE status='active' ORDER BY seen DESC,name LIMIT -1 OFFSET ?)""",
               (MAX_ACTIVE,))
    db.execute("""DELETE FROM lessons WHERE name IN (
        SELECT name FROM lessons WHERE status='archived' ORDER BY seen DESC,name LIMIT -1 OFFSET ?)""",
               (MAX_ARCHIVED,))


def remember(db, task, run_id, item, seq):
    name = task + "-" + item["topic"]
    old = db.execute("SELECT * FROM lessons WHERE name=?", (name,)).fetchone()
    if old and old["status"] == "muted":
        return dict(name=name, action="skip", version=old["version"], evidence=item["evidence"])
    if ("expected_version" in item and old and old["version"] != item["expected_version"]
            and old["parameter"] != item["parameter"]):
        return dict(name=name, action="conflict", version=old["version"], evidence=item["evidence"])
    action = "create"
    if old:
        action = "reinforce" if item["summary"] == old["summary"] else "update"
    hits = old["hits"] + 1 if action == "reinforce" else 1
    version = old["version"] + 1 if old else 1
    db.execute("""INSERT OR REPLACE INTO lessons
        (name,task,topic,summary,parameter,version,hits,seen,source,evidence,status)
        VALUES(?,?,?,?,?,?,?,?,?,?,'active')""",
               (name, task, item["topic"], item["summary"], item["parameter"], version, hits,
                seq, run_id, item["evidence"]))
    return dict(name=name, action=action, version=version, evidence=item["evidence"])


def recall_lessons(db, task, question, *, threshold=False):
    rows = db.execute("""SELECT * FROM lessons WHERE task=? AND status='active'
                         ORDER BY hits DESC,seen DESC,name""", (task,))
    results = []
    for row in rows:
        key = row["topic"]
        required = threshold and key == "threshold"
        if required or re.search(TOPICS[key][0], question, re.I):
            item = {k: row[k] for k in ("name", "summary", "version", "topic", "parameter", "source", "evidence")}
            item["layer"] = "experience"
            if required:
                results.insert(0, item)
            else:
                results.append(item)
    return results[:2]


def set_status(db, name, version, status):
    if status not in ("active", "muted"):
        raise ValueError("未知记忆操作。")
    if not db.execute("UPDATE lessons SET status=?,version=version+1,seen=? WHERE name=? AND version=?",
                      (status, sequence(db), name, version)).rowcount:
        raise ValueError("经验不存在或版本已变化，请先查询 memory list。")
    maintain(db)
    return dict(db.execute("SELECT * FROM lessons WHERE name=?", (name,)).fetchone())


def sequence(db):
    return db.execute("SELECT COALESCE(MAX(seen),0)+1 FROM lessons").fetchone()[0]


def prompt_data(memory):
    """Give the model short guidance without provenance IDs or previous business output."""
    return [(m["keyword"] + "。" + m["value"]) if m.get("keyword")
            else m.get("summary") or m.get("value") or m.get("previous_run") for m in memory]


def request_with_memory(question, memory):
    # History is data at user priority. Only static policy belongs in a system message.
    return json.dumps({"historical_context": prompt_data(memory), "current_request": question},
                      ensure_ascii=False, separators=(",", ":"))
