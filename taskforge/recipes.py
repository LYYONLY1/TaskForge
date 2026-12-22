"""Derive reviewable procedures from verified traces, never from input text or file contents."""

from hashlib import sha256
import json
import re

from .planner import TARGETS, compile_plan, normalize
from .tools import task_for


def canonical(recipe):
    return json.dumps(recipe, sort_keys=True, separators=(",", ":"))


def signature(recipe):
    return sha256(canonical(recipe).encode()).hexdigest()


def validate(recipe):
    task = recipe["task"]
    if recipe.get("version") != 1:
        raise ValueError("技能格式版本已变化，请重新审核。")
    if task == "plan":
        if set(recipe) != {"task", "version", "goals", "issues_at"}:
            raise ValueError("动态技能字段无效。")
        limit = recipe["issues_at"]
        if limit is not None and (type(limit) is not int or limit < 1):
            raise ValueError("技能中的异常阈值无效。")
        if sorted(normalize(recipe["goals"])) != recipe["goals"]:
            raise ValueError("技能目标无效。")
        compile_plan(recipe["goals"])
    elif set(recipe) != {"task", "version", "steps"} or tuple(recipe["steps"]) not in task_for(task).paths:
        raise ValueError("当前工具版本已不支持该技能。")


def extract(source):
    if not source or source["status"] != "completed" or not source.get("steps"):
        raise ValueError("只从导出已核验、有完整调用轨迹的任务提取技能。")
    task = source["task"]
    if task == "agent":
        raise ValueError("调查动作依赖本次证据，不能保存成可直接重放的技能。")
    done = {s["call_id"]: s for s in source["steps"] if s["status"] == "done"}
    if task == "plan":
        plan = source["plan"]
        if plan["status"] != "prepared" or "report" not in plan["nodes"]:
            raise ValueError("长任务缺少已完成的计划。")
        for name, node in plan["nodes"].items():
            step = done.get(node["call_id"])
            if not step or step["node"] != name or step["key"] != node["key"] or node["status"] != "done":
                raise ValueError("当前计划缺少完成证据。")
        # Do not learn expanded regions, threshold-triggered sections or a transient fallback.
        recipe = dict(version=1, task=task, goals=sorted(plan["goals"]), issues_at=plan["issues_at"])
    else:
        if len(done) != len(source["steps"]):
            raise ValueError("源任务执行轨迹不完整。")
        recipe = dict(version=1, task=task, steps=[s["tool"] for s in source["steps"]])
    validate(recipe)
    return recipe


def describe(recipe):
    if recipe["task"] == "plan":
        labels = "、".join(TARGETS[g] for g in recipe["goals"])
        check = f"。排除至少 {recipe['issues_at']} 条时补充明细" if recipe["issues_at"] else ""
        return f"联合分析，生成{labels}{check}。"
    return f"复用 {recipe['task']} 的已核验流程，执行 " + " → ".join(recipe["steps"]) + "。"


def document(name, recipe):
    if recipe["task"] == "plan":
        actions = ["从当前输入重新构建依赖图，执行前显示待确认的目标。"]
        if "regions" in recipe["goals"]:
            actions.append("根据新输入的实际地区展开复核，对比订单数和金额。")
        if recipe["issues_at"]:
            actions.append(f"本次剔除数达到 {recipe['issues_at']} 条时追加明细，最多显示 48 条。")
    else:
        actions = [f"执行已注册工具 `{step}`。" for step in recipe["steps"]]
    actions.append("核对本次预览，等待人工批准后再导出。")
    procedure = "\n".join(f"{i}. {action}" for i, action in enumerate(actions, 1))
    return (f"---\nname: {name}\ndescription: {describe(recipe)}\n---\n\n"
            f"## 操作步骤\n\n{procedure}\n\n## 验收\n\n"
            "只使用本次输入。检查全部必要调用已完成，核对报告及附件摘要。"
            "不得沿用旧数据、旧执行结果或上次的导出许可。\n")


def portable_name(name):
    # Legacy CLI aliases may use underscores, unlike the Agent Skills document format.
    if re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name):
        return name
    return "legacy-" + sha256(name.encode()).hexdigest()[:16]


def load_document(name, recipe, markdown):
    """Only the selected, reviewed skill is made visible to the native loader."""
    from deepagents.backends.store import StoreBackend
    from deepagents.middleware.skills import SkillsMiddleware
    from langgraph.store.memory import InMemoryStore

    alias = portable_name(name)
    if markdown != document(alias, recipe):
        raise ValueError("审核后的技能正文发生变化，请重新审核。")
    backend = StoreBackend(store=InMemoryStore(), namespace=lambda _: ("taskforge",))
    path = f"/skills/{alias}/SKILL.md"
    upload, = backend.upload_files([(path, markdown.encode())])
    if upload.error:
        raise ValueError("技能正文写入隔离加载器失败。")
    middleware = SkillsMiddleware(backend=backend, sources=["/skills/"])
    index = middleware.before_agent({}, None, {})
    if index["skills_load_errors"] or [m["name"] for m in index["skills_metadata"]] != [alias]:
        raise ValueError("已审核技能未通过 Deep Agents 格式检查。")
    pinned = middleware.before_model(dict(index, pinned_skills=[alias]), None)
    if not pinned or not pinned.get("messages") or pinned["messages"][0].additional_kwargs["skill"]["path"] != path:
        raise ValueError("技能正文未成功加载。")
    return dict(path=path, loader="deepagents", description=index["skills_metadata"][0]["description"])


def propose(db, name, recipe, sources, origin):
    validate(recipe)
    encoded = json.dumps(recipe.get("steps", []))
    inserted = db.execute("INSERT OR IGNORE INTO skills VALUES(?,?,?,?, 'pending')",
                          (name, recipe["task"], sources[0], encoded))
    if not inserted.rowcount:
        raise ValueError("技能名已存在。")
    db.execute("INSERT INTO skill_specs VALUES(?,?,?,?,?,?)",
               (name, signature(recipe), canonical(recipe), json.dumps(sources), origin,
                document(portable_name(name), recipe)))


def mine(db, recipe, key):
    # Replays cannot vote for their own procedure. A rejection also suppresses re-proposal.
    existing = db.execute("SELECT name FROM skill_specs WHERE fingerprint=? LIMIT 1", (key,)).fetchone()
    if existing:
        return dict(action="known", name=existing["name"])
    sources = [r[0] for r in db.execute(
        "SELECT run_id FROM reflections WHERE fingerprint=? ORDER BY rowid DESC LIMIT 3", (key,))]
    if len(sources) < 3:
        return dict(action="collect", count=len(sources))
    name = "auto-" + recipe["task"] + "-" + key[:12]
    propose(db, name, recipe, sources, "pattern")
    return dict(action="propose", name=name, sources=sources)


def entry(db, row, *, full=False):
    data = {**dict(row), "steps": json.loads(row["steps"])}
    spec = db.execute("SELECT * FROM skill_specs WHERE name=?", (row["name"],)).fetchone()
    if spec:
        recipe = json.loads(spec["recipe"])
        if (spec["fingerprint"] != signature(recipe) or recipe["task"] != row["task"]
                or data["steps"] != recipe.get("steps", [])):
            raise ValueError("技能定义与审核记录不一致。")
        sources, origin, body = json.loads(spec["sources"]), spec["origin"], spec["body"]
    else:
        if row["task"] == "plan":
            raise ValueError("未找到动态技能定义。")
        recipe = dict(task=row["task"], steps=data["steps"], version=1)
        sources, origin = [row["run_id"]], "legacy"
        body = document(portable_name(row["name"]), recipe)
    validate(recipe)
    data.update(recipe=recipe, sources=sources, origin=origin, description=describe(recipe))
    if full:
        data["markdown"] = body
    return data


def manage(db, action, name, source, task):
    if action == "list":
        return {"skills": [entry(db, row) for row in db.execute("SELECT * FROM skills ORDER BY name")]}
    if action == "propose":
        propose(db, name, extract(source), [source["run_id"]], "manual")
    row = db.execute("SELECT * FROM skills WHERE name=?", (name,)).fetchone()
    if not row:
        raise ValueError("未找到技能。")
    data = entry(db, row, full=True)
    if action in ("approve", "reject", "revoke"):
        expected = "approved" if action == "revoke" else "pending"
        if data["status"] != expected:
            raise ValueError("技能当前状态不允许该操作。")
        if action == "approve":
            load_document(name, data["recipe"], data["markdown"])
        data["status"] = {"approve": "approved", "reject": "rejected", "revoke": "revoked"}[action]
        db.execute("UPDATE skills SET status=? WHERE name=? AND status=?", (data["status"], name, expected))
    elif action == "load":
        if data["status"] != "approved" or data["task"] != task:
            raise ValueError("需要已审核且任务类型相符的技能。")
        data.update(load_document(name, data["recipe"], data.pop("markdown")))
    elif action not in ("propose", "show"):
        raise ValueError("未知技能操作。")
    return data
