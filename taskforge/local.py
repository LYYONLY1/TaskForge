"""Run a loopback-only llama.cpp server for the lifetime of a single task."""

import secrets
import socket
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
from langchain_openai import ChatOpenAI

MODEL = "Qwen3-0.6B-Q8_0"
BINARY = Path("var/llama/llama-server.exe")
WEIGHTS = Path("var/model") / f"{MODEL}.gguf"


@contextmanager
def local_model():
    if not (BINARY.is_file() and WEIGHTS.is_file()):
        raise FileNotFoundError("请按 README 安装 llama.cpp 与 Qwen 权重，或选择 --mode demo。")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    key = secrets.token_hex(16)
    command = [
        str(BINARY.resolve()), "--host", "127.0.0.1", "--port", str(port), "--offline",
        "--model", str(WEIGHTS.resolve()), "--alias", MODEL, "--api-key", key,
        "-t", "4", "-c", "4096", "-np", "1", "-ngl", "0", "--jinja",
        "--reasoning", "off",
    ]
    with open("var/llama.log", "ab") as log, httpx.Client(trust_env=False, timeout=60) as client:
        server = subprocess.Popen(command, stdout=log, stderr=log,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                if server.poll() is not None:
                    raise RuntimeError("本地模型服务启动失败，详见 var/llama.log。")
                try:
                    response = client.get(url + "/health", timeout=1,
                                          headers={"Authorization": "Bearer " + key})
                    if response.status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(0.25)
            else:
                raise TimeoutError("等待本地模型就绪超时，详见 var/llama.log。")
            yield ChatOpenAI(
                model=MODEL, api_key=key, base_url=url + "/v1", temperature=0,
                max_tokens=192, max_retries=0, use_responses_api=False, http_client=client,
                profile={"max_input_tokens": 4096}, http_socket_options=(),
            )
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()
