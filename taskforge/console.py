"""Single-user loopback bridge for the bundled TaskForge console."""

from contextlib import nullcontext
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import shutil
import threading

from filelock import FileLock

from .console_jobs import PRESETS, build_job, public_view
from .library import memories, skill
from .local import BINARY, WEIGHTS, local_model
from .paths import check_folder, check_local, check_run
from .workflow import execute

PAGE = Path("site/index.html")
ROOT = Path("var/console")
ID = re.compile(r"ui-([a-z]+)-[a-f0-9]{12}")


class Console:
    """One active command, paced between durable checkpoints. No background approval."""

    def __init__(self, root=ROOT, *, allow_codex=False):
        self.root = root
        check_folder(root)
        root.mkdir(exist_ok=True, parents=True)
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.busy = False
        self.error = ""
        self.run = None
        self.modes = ["demo"]
        if BINARY.is_file() and WEIGHTS.is_file():
            self.modes.append("local")
        if allow_codex and shutil.which("codex"):
            self.modes.append("codex")
        self.recent = []
        for folder in root.glob("ui-*"):
            if ID.fullmatch(folder.name) and folder.name.split("-")[1] in PRESETS:
                check_run(folder)
                if (folder / "state.sqlite").is_file():
                    self.recent.append(folder.name)
        self.recent.sort(key=lambda key: (root / key / "state.sqlite").stat().st_mtime, reverse=True)
        if self.recent:
            try:
                self.run = self.read(self.recent[0])
            except (ValueError, OSError, RuntimeError):
                self.error = "上次运行未完整保存，请检查本地工作目录。"

    def read(self, key):
        run = public_view(execute(self.root, key, "status"))
        if run["status"] == "completed":
            path = self.root / key / "report.md"
            check_local(path)
            raw = path.read_bytes()
            if sha256(raw).hexdigest() == run["files"]["report.md"]:
                run["preview"] = raw.decode()
        return run

    def state(self):
        with self.lock:
            return dict(run=self.run, busy=self.busy, pausing=self.busy and self.stop.is_set(),
                        error=self.error, modes=self.modes, presets=PRESETS, recent=self.recent[:100])

    def command(self, data):
        if not isinstance(data, dict):
            raise ValueError("需要 JSON 对象。")
        op, key = data.get("op"), data.get("id")
        with self.lock:
            if op == "library":
                return {**memories(self.root), **skill(self.root, "list")}
            if op == "pause" and self.busy and key == self.run["run_id"]:
                self.stop.set()
                return self.state()
            if self.busy:
                raise ValueError("已有任务执行中，请等待当前工具完成或先暂停。")
            if op == "select" and key in self.recent:
                self.run = self.read(key)
                self.error = ""
                return self.state()
            if op == "review" and data.get("decision") in ("approve", "reject", "revoke"):
                if not isinstance(data.get("name"), str):
                    raise ValueError("技能名称无效。")
                skill(self.root, data["decision"], data["name"])
                return self.command({"op": "library"})
            if op == "start":
                job = build_job(data, self.modes)
                key = "ui-" + data["kind"] + "-" + secrets.token_hex(6)
                self.run = dict(run_id=key, mode=job["mode"], task=job["task"],
                                question=job["question"], steps=[], status="running")
            else:
                if not self.run or key != self.run["run_id"]:
                    raise ValueError("任务已切换，请刷新页面。")
                job = None
                if op in ("approve", "reject"):
                    if self.run["status"] != "awaiting_approval" or data.get("digest") != self.run["files"]["report.md"]:
                        raise ValueError("请重新核对待审批报告。")
                elif op == "resume" and self.run["status"] in ("paused", "interrupted"):
                    if self.run["mode"] not in self.modes:
                        raise ValueError("请先准备此任务所需的模型。")
                    if data.get("step") != len(self.run["steps"]):
                        raise ValueError("检查点已变化，请重新查看进度。")
                else:
                    raise ValueError("当前状态不允许该操作。")
            self.busy, self.error = True, ""
            self.stop.clear()
            thread = threading.Thread(target=self.work, args=(key, op, job, data.get("single") is True),
                                      name="taskforge-run", daemon=False)
            thread.start()
            return self.state()

    def work(self, key, op, job, single):
        planning = self.run["task"] == "plan"
        infer = (self.run["mode"] == "local" and op in ("start", "resume")
                 and not (planning and op == "resume"))
        try:
            with local_model() if infer else nullcontext() as model:
                while True:
                    # Keep parallel plan batches intact in continuous mode.
                    limit = 4 if planning and not single else 1
                    result = execute(self.root, key, op, job=job, pause_after=limit, model=model)
                    view = self.read(key) if result["status"] == "completed" else public_view(result)
                    with self.lock:
                        self.run = view
                        if key not in self.recent:
                            self.recent.insert(0, key)
                    if single or view["status"] != "paused" or (planning and op == "start"):
                        break
                    if self.stop.wait(.38):
                        break
                    op, job = "resume", None
        except Exception as exc:
            try:
                current = self.read(key)
            except Exception:
                current = {**self.run, "status": "error"}
            with self.lock:
                self.run = current
                self.error = str(exc)[:240] if isinstance(exc, (ValueError, FileNotFoundError, RuntimeError)) else (
                    f"执行中断（{type(exc).__name__}），请检查输入或模型服务。")
        finally:
            with self.lock:
                self.busy = False


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def log_message(self, *args):
        pass

    def send(self, status, data, html=False):
        body = data if html else json.dumps(data, ensure_ascii=True).encode()
        self.send_response(status)
        self.send_header("Content-Type", ("text/html" if html else "application/json") + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; connect-src 'self'; img-src data:; "
                         "font-src data:; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                         "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def handle_request(self):
        server = self.server
        if self.headers.get_all("Host") != [server.authority]:
            return self.send(403, {"error": "请使用启动时显示的本机地址。"})
        post = self.command == "POST"
        if not post and self.path.split("?")[0] in ("/", "/index.html"):
            return self.send(200, server.page, True)
        origin = self.headers.get("Origin")
        if ((post or origin) and origin != "http://" + server.authority
                or self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin"
                or not secrets.compare_digest(self.headers.get("X-TaskForge", "").encode(), server.token)):
            return self.send(403, {"error": "连接已失效，请刷新工作台。"})
        try:
            if self.path == "/api/state" and not post:
                result = server.console.state()
            elif self.path == "/api/command" and post:
                size = int(self.headers.get("Content-Length", "0"))
                if (not 0 < size <= 5_000_000 or self.headers.get("Transfer-Encoding")
                        or self.headers.get_content_type() != "application/json"):
                    return self.send(400, {"error": "请使用 5 MB 以内的 JSON 请求。"})
                result = server.console.command(json.loads(self.rfile.read(size).decode("utf-8")))
            else:
                return self.send(404, {"error": "未找到该接口。"})
        except (ValueError, RuntimeError) as exc:
            return self.send(400, {"error": str(exc)[:240]})
        except (TypeError, RecursionError, OSError, KeyError):
            return self.send(400, {"error": "请检查请求参数和本机工作目录。"})
        self.send(200, result)

    do_GET = do_POST = handle_request


def make_server(port, console, page=PAGE):
    token = secrets.token_hex(32).encode()
    tag = b'<meta name="taskforge-session" content="' + token + b'">'
    body = page.read_bytes().replace(b"</head>", tag + b"</head>", 1)
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.authority = "127.0.0.1:" + str(server.server_port)
    server.console, server.page, server.token = console, body, token
    return server


def serve(port, allow_codex=False):
    if not 0 <= port <= 65535:
        raise ValueError("端口范围为 0～65535。")
    check_folder(ROOT)
    ROOT.mkdir(exist_ok=True, parents=True)
    check_local(ROOT / ".ui.lock")
    with FileLock(ROOT / ".ui.lock", timeout=0):
        console = Console(allow_codex=allow_codex)
        with make_server(port, console) as server:
            print(f"TaskForge · http://{server.authority}/#studio  (Ctrl+C 停止)", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                console.stop.set()
