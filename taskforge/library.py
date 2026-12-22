"""Local cross-run preferences, outcome facts and reviewed tool paths."""

import json
import re
import sqlite3
from contextlib import contextmanager

from . import experience, memory_search, recipes
from .paths import check_database, check_folder


@contextmanager
def library(root):
    check_folder(root)
    check_database(root / ".library.sqlite")
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root / ".library.sqlite", timeout=5)
    db.row_factory = sqlite3.Row
    try:
        with db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS notes (
                    name TEXT PRIMARY KEY, task TEXT, keyword TEXT, value TEXT, version INTEGER,
                    updated INTEGER, active INTEGER
                );
                CREATE TABLE IF NOT EXISTS outcomes (
                    run_id TEXT PRIMARY KEY, task TEXT, tool TEXT, facts TEXT
                );
                CREATE TABLE IF NOT EXISTS skills (
                    name TEXT PRIMARY KEY, task TEXT, run_id TEXT, steps TEXT, status TEXT
                );
                CREATE TABLE IF NOT EXISTS core_notes(name TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS lessons(
                    name TEXT PRIMARY KEY, task TEXT, topic TEXT, summary TEXT, parameter INTEGER,
                    version INTEGER, hits INTEGER, seen INTEGER, source TEXT, evidence TEXT, status TEXT
                );
                CREATE TABLE IF NOT EXISTS reflections(
                    run_id TEXT PRIMARY KEY, fingerprint TEXT, details TEXT
                );
                CREATE INDEX IF NOT EXISTS by_recipe ON reflections(fingerprint);
                CREATE TABLE IF NOT EXISTS skill_specs(
                    name TEXT PRIMARY KEY, fingerprint TEXT, recipe TEXT, sources TEXT, origin TEXT, body TEXT
                );
                CREATE INDEX IF NOT EXISTS by_spec ON skill_specs(fingerprint);
            """)
            yield db
    finally:
        db.close()


def validate_name(name):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}", name):
        raise ValueError("名称只接受 1～48 位小写字母、数字、横线或下划线，开头用字母或数字。")


def note(root, name, value, *, task="all", keyword="", version=0, core=False):
    """CAS updates prevent stale clients from reviving or overwriting other edits."""
    validate_name(name)
    if core and keyword:
        raise ValueError("核心偏好不使用匹配词。")
    if value is not None and (not value.strip() or len(value) > 160 or len(keyword) > 32):
        raise ValueError("记录需要 1～160 个字符，匹配词最多 32 个字符。")
    with library(root) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM notes WHERE name=?", (name,)).fetchone()
        if (row["version"] if row else 0) != version:
            raise ValueError("记录版本不符，请先用 memory list 查询。")
        if value is None and not row:
            raise ValueError("没有这条记录。")
        if value is not None and (not row or not row["active"]):
            if db.execute("SELECT COUNT(*) FROM notes WHERE active=1").fetchone()[0] >= 32:
                raise ValueError("已达 32 条偏好上限，请先清理。")
        db.execute("DELETE FROM core_notes WHERE name=?", (name,))
        if core and value is not None:
            if db.execute("SELECT COUNT(*) FROM core_notes").fetchone()[0] >= 4:
                raise ValueError("核心偏好上限 4 条，请先调整旧记录。")
            db.execute("INSERT INTO core_notes VALUES(?)", (name,))
        db.execute("INSERT OR REPLACE INTO notes VALUES(?,?,?,?,?,unixepoch(),?)",
                   (name, task, keyword, value, version + 1, int(value is not None)))
        return dict(db.execute("SELECT * FROM notes WHERE name=?", (name,)).fetchone(), core=core)


def memories(root):
    with library(root) as db:
        return {"preferences": [dict(r) for r in db.execute(
                    "SELECT *,name IN (SELECT name FROM core_notes) AS core FROM notes ORDER BY name")],
                "experiences": [dict(r) for r in db.execute("SELECT * FROM lessons ORDER BY seen DESC,name")],
                "recent_outcomes": [json.loads(r[0]) for r in db.execute(
                    "SELECT facts FROM outcomes ORDER BY rowid DESC LIMIT 10")]}


def lesson_status(root, name, version, status):
    validate_name(name)
    with library(root) as db:
        db.execute("BEGIN IMMEDIATE")
        return experience.set_status(db, name, version, status)


def threshold_version(root):
    if not (root / ".library.sqlite").is_file():
        return 0
    with library(root) as db:
        row = db.execute("SELECT version FROM lessons WHERE name='plan-threshold'").fetchone()
        return row[0] if row else 0


def history(db, run_id):
    row = db.execute("SELECT details FROM reflections WHERE run_id=?", (run_id,)).fetchone()
    return json.loads(row[0]) if row else None


def reflection(root, run_id):
    with library(root) as db:
        return history(db, run_id)


def reflect(root, result, *, use_model=False, model=None):
    """Post-commit hook, independently retryable without re-running publication."""
    if result["status"] != "completed" or not result.get("steps"):
        return
    run_id = result["run_id"]
    with library(root) as db:
        if previous := history(db, run_id):
            return previous
    recipe = None if result["task"] == "agent" else recipes.extract(result)
    # A skill replay is not independent evidence for the procedure it was given.
    key = None if not recipe or result.get("skill") else recipes.signature(recipe)
    found = experience.signals(result)
    picks, selector = experience.choose(found, use_model, model)
    facts = dict(task=result["task"], tool=result["tool"], steps=len(result["steps"]),
                 export_reconciled=result["publication"] == "verified_existing",
                 compressed=any(s["context"]["stage"] != "full" for s in result["steps"]))
    if result["task"] in ("sales", "audit"):
        counts = result["result"]
        facts["had_exclusions"] = bool(counts["invalid"] + counts["duplicate"])
    with library(root) as db:
        db.execute("BEGIN IMMEDIATE")
        if previous := history(db, run_id):
            return previous
        db.execute("INSERT INTO reflections VALUES(?,?,NULL)", (run_id, key))
        db.execute("INSERT OR IGNORE INTO outcomes VALUES(?,?,?,?)",
                   (result["run_id"], result["task"], result["tool"], json.dumps(facts)))
        db.execute("DELETE FROM outcomes WHERE rowid NOT IN (SELECT rowid FROM outcomes ORDER BY rowid DESC LIMIT 64)")
        changes = [experience.remember(db, result["task"], run_id, found[t], experience.sequence(db))
                   for t in picks]
        experience.maintain(db)
        mining = recipes.mine(db, recipe, key) if key else dict(action="skip_replay")
        if recipe is None:
            mining = dict(action="skip_dynamic")
        details = dict(selector=selector, signals=list(found), changes=changes, skill=mining)
        db.execute("UPDATE reflections SET details=? WHERE run_id=?", (json.dumps(details), run_id))
        return details


def search(root, task, question, *, threshold=False, method="hybrid"):
    """Read one consistent snapshot, then release SQLite before running the encoder."""
    if not question.strip():
        raise ValueError("检索问题不能为空。")
    candidates = {}
    with library(root) as db:
        db.execute("BEGIN")
        notes = db.execute("""
            SELECT name,value,version,keyword,name IN (SELECT name FROM core_notes) AS core
            FROM notes WHERE active=1 AND task IN ('all',?)
            ORDER BY (task=?) DESC,core DESC,length(keyword) DESC,updated DESC,name
        """, (task, task))
        core = []
        for row in notes:
            name, value, version, keyword, pinned = row
            entry = dict(name=name, version=version, value=value, layer="core" if pinned else "preference")
            if pinned:
                core.append(entry)
                continue
            if keyword:
                entry["keyword"] = keyword
            candidates["p:" + name] = dict(entry=entry, matched=bool(keyword and keyword in question),
                                           text=keyword + "。" + value if keyword else "")
        lessons = db.execute("""
            SELECT name,summary,version,topic,parameter,source,evidence FROM lessons
            WHERE status='active' AND task=? ORDER BY hits DESC,seen DESC,name
        """, (task,))
        for row in lessons:
            topic = row["topic"]
            candidates["e:" + row["name"]] = dict(
                entry=dict(row, layer="experience"), topic=topic, text=row["summary"],
                matched=bool(re.search(experience.TOPICS[topic][0], question, re.I)))
    selected, info = memory_search.choose(question, candidates, threshold=threshold, method=method)
    return dict(memory=core + selected, memory_search=info)


def for_inference(root, task, question, *, threshold=False):
    result = search(root, task, question, threshold=threshold)
    original = result["memory"]
    result["memory"] = [item for item in original if memory_search.eligible(item)]
    result["memory_search"]["withheld"] = len(original) - len(result["memory"])
    return result


def recall(root, task, question, *, threshold=False):
    with library(root) as db:
        db.execute("BEGIN")
        core = db.execute("""SELECT name,value,version FROM notes JOIN core_notes USING(name)
                            WHERE active=1 AND task IN ('all',?) ORDER BY (task=?) DESC,name""", (task, task))
        data = [dict(row, layer="core") for row in core]
        notes = db.execute("""
            SELECT name,value,version FROM notes
            WHERE active=1 AND task IN ('all',?) AND name NOT IN (SELECT name FROM core_notes)
            AND (keyword='' OR instr(?,keyword)>0)
            ORDER BY (task=?) DESC,length(keyword) DESC,updated DESC,name LIMIT 3
        """, (task, question, task))
        data.extend(dict(row, layer="preference") for row in notes)
        data.extend(experience.recall_lessons(db, task, question, threshold=threshold))
        outcome = db.execute("SELECT facts FROM outcomes WHERE task=? ORDER BY rowid DESC LIMIT 1",
                             (task,)).fetchone()
        if outcome and not data and task != "plan":
            data.append({"previous_run": json.loads(outcome[0])})
        return data


def skill(root, action, name=None, *, source=None, task=None):
    if action != "list":
        validate_name(name)
    with library(root) as db:
        db.execute("BEGIN IMMEDIATE" if action not in ("list", "show", "load") else "BEGIN")
        return recipes.manage(db, action, name, source, task)
