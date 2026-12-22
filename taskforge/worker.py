"""Single-host queue. A worker may compute a preview but can never approve or export."""

import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from uuid import uuid4

from .library import validate_name
from .paths import check_folder, check_local, check_run
from .workflow import execute


class LostLease(RuntimeError):
    pass


@contextmanager
def transaction(path):
    check_run(path.parent)
    with closing(sqlite3.connect(path, timeout=2)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
        yield db


def enqueue(root, run_id, job):
    execute(root, run_id, "park", job=job)
    with transaction(root / run_id / "lease.sqlite") as db:
        db.execute("""CREATE TABLE lease(
            id INTEGER PRIMARY KEY CHECK(id=1), owner TEXT, expires REAL,
            attempts INTEGER, state TEXT, heartbeat REAL)""")
        db.execute("INSERT INTO lease VALUES (1,NULL,0,0,'queued',NULL)")
    return {"run_id": run_id, "status": "queued"}


def claim(path, seconds):
    owner = uuid4().hex
    with transaction(path) as db:
        now = time.time()
        changed = db.execute("""
            UPDATE lease SET owner=?, expires=?, heartbeat=?, attempts=attempts+1, state='running'
            WHERE id=1 AND (state='queued' OR (state='running' AND expires<=?))
        """, (owner, now + seconds, now, now))
    return owner if changed.rowcount else None


def heartbeat(path, owner, seconds, state="running"):
    with transaction(path) as db:
        now = time.time()
        changed = db.execute("""
            UPDATE lease SET expires=?, heartbeat=?, state=?
            WHERE id=1 AND owner=? AND state='running' AND expires>?
        """, (now + seconds, now, state, owner, now))
        if not changed.rowcount:
            raise LostLease("租约已过期或已换人，旧进程不能提交状态。")


def details(path):
    with transaction(path) as db:
        return dict(db.execute("SELECT state,attempts,heartbeat,expires FROM lease").fetchone())


def work(root, seconds=30, run_id=None):
    check_folder(root)
    if seconds < 3:
        raise ValueError("租约至少为 3 秒。")
    if run_id:
        validate_name(run_id)
        paths = [root / run_id / "lease.sqlite"]
    else:
        paths = []
        for folder in sorted(root.glob("*")):
            if folder.is_dir():
                check_local(folder, directory=True)
                paths.append(folder / "lease.sqlite")
    for path in paths:
        check_run(path.parent)
        if not path.is_file():
            continue
        validate_name(path.parent.name)
        if not (owner := claim(path, seconds)):
            continue
        stopped = threading.Event()

        def renew():
            heartbeat(path, owner, seconds)

        def keep_alive():
            while not stopped.wait(seconds / 3):
                try:
                    renew()
                except (sqlite3.Error, LostLease):
                    return

        thread = threading.Thread(target=keep_alive, daemon=True)
        thread.start()
        try:
            outcome = execute(root, path.parent.name, "work", guard=renew)
        except Exception:
            # Allow explicit recovery by the CLI. Never spin on permanent input errors.
            heartbeat(path, owner, seconds, "failed")
            raise
        finally:
            stopped.set()
            thread.join()
        heartbeat(path, owner, seconds, "finished")
        outcome["worker"] = details(path)
        return outcome
    return {"status": "idle"}
