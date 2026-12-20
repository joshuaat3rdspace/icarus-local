"""Private, on-demand Meta Muse Inference process and bounded offline client."""

import contextlib
import fcntl
import hashlib
import http.client
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import time

ROOT = Path(__file__).resolve().parent
SOURCE_ROOT = (ROOT / ".source").resolve() if (ROOT / ".source").is_symlink() else ROOT
CONFIG = Path.home() / ".config/icarus"
BASE = Path.home() / ".local/share/icarus"
PYTHON = BASE / "venv/bin/python"
SERVER = BASE / "venv/bin/muse-inference"
CLIENT = BASE / "terminal/node_modules/@opencode/cli-darwin-arm64/bin/opencode"
CHROME = BASE / "chrome/node_modules/@playwright/mcp/cli.js"
MODEL = "glimmer_1_5"
VARIANT = "metal-int4-text-vision"
REPO = "meta-models/Muse-Glimmer-1.5-30B-ExecuTorch"
REV = "e290bb1556dce9ffc4d90b19ee819ea3b5ad89f9"
EXPORT = (Path.home() / ".cache/huggingface/hub" / ("models--" + REPO.replace("/", "--"))
          / "snapshots" / REV / VARIANT)
WEIGHTS = {
    "model.pte": (17942371072, "c44f6c107f40b1b1217e1589aecdfa5c02f4017ee93dc3c05e0737730e022dc4"),
    "pos_embed.bin": (6291456, "271ebba764adc9076a3ff1afcf04c8d53aecc38ee7484efaa3f13425f8a7f828"),
}
LOCAL_NETWORK = ('(version 1)(allow default)(deny network-outbound (remote ip "*:*"))'
                 '(allow network-outbound (remote ip "localhost:*"))')


class VerifiedPort(int):
    """A borrower must not send a later turn to a recycled loopback port."""
    def __new__(cls, port, pid):
        instance = super().__new__(cls, port)
        instance.pid = pid
        return instance

    def verify_connection(self, connection):
        connection.connect()
        if not owns_port(self.pid, self):
            raise RuntimeError("The original Icarus server is no longer available. No prompt sent.")


def validate_weights(full=False):
    for name, (size, digest) in WEIGHTS.items():
        path = EXPORT / name
        if not path.is_file() or path.stat().st_size != size:
            raise RuntimeError(f"Missing or incomplete {name}. Run {ROOT}/install.sh to restore it.")
        if full:
            with path.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != digest:
                    raise RuntimeError(f"Invalid checksum for {name}. Refusing to load it.")


def environment():
    # Avoid inheriting cloud credentials, API overrides, proxy settings and debug flags.
    env = {k: os.environ[k] for k in (
        "HOME", "USER", "LOGNAME", "SHELL", "TERM", "TERM_PROGRAM", "TMPDIR", "LANG",
        "LC_ALL", "COLORTERM", "NO_COLOR", "SSH_TTY", "TZ") if k in os.environ}
    env.update(
        PATH=f"{Path.home()}/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", HF_HUB_DISABLE_IMPLICIT_TOKEN="1",
        TRANSFORMERS_OFFLINE="1", DO_NOT_TRACK="1", NO_PROXY="127.0.0.1,localhost",
        ICARUS_ACTIVE="1", PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1", GIT_TERMINAL_PROMPT="0")
    return env


def api(port, path, data=None, timeout=3, timings=None):
    # No URL from the caller, redirects, proxies, or fallback provider.
    client = http.client.HTTPConnection("127.0.0.1", int(port), timeout=timeout)
    try:
        if data is not None and isinstance(port, VerifiedPort):
            port.verify_connection(client)
        headers = {"Content-Type": "application/json"}
        if timings is not None:
            headers["x-muse-inference-timings"] = "1"
        client.request("GET" if data is None else "POST", "/v1/" + path,
                       json.dumps(data) if data is not None else None, headers)
        response = client.getresponse()
        if response.status != 200:
            raise RuntimeError(f"Local Muse returned HTTP {response.status} for {path}.")
        if timings is not None:
            timings.update(json.loads(response.getheader("x-muse-inference-timings", "{}")))
        return json.loads(response.read(4_194_304))
    finally:
        client.close()


def owns_port(pid, port):
    # Check the listener belongs to our server before sending any prompt.
    check = subprocess.run(["/usr/sbin/lsof", "-nP", "-a", "-iTCP:" + str(port),
                            "-sTCP:LISTEN", "-Fpn"], text=True, capture_output=True, timeout=8)
    lines = check.stdout.splitlines()
    pids = [int(line[1:]) for line in lines if line.startswith("p")]
    names = [line[1:] for line in lines if line.startswith("n")]
    return set(pids) == {pid} and set(names) == {f"127.0.0.1:{port}"} and os.getpgid(pid) == pid


def active_port(lock):
    # Only reuse a live Icarus process. Never follow a user-supplied URL.
    lock.seek(0)
    record = lock.read(128).split()
    if len(record) != 2 or not all(item.isdecimal() for item in record):
        raise RuntimeError("Another Icarus session is starting. Retry once it is ready.")
    pid, port = map(int, record)
    if not (1 < pid < 2**31 and 0 < port <= 65535 and owns_port(pid, port)):
        raise RuntimeError("Unverified Icarus session. No prompt sent.")
    program = subprocess.check_output(["/bin/ps", "-p", str(pid), "-o", "args="], text=True)
    if not program.startswith(f"{PYTHON} -IBm muse_inference.launch {EXPORT / 'model.pte'} "):
        raise RuntimeError("Unexpected local program. No prompt sent.")
    if [m["id"] for m in api(port, "models")["data"]] != [MODEL]:
        raise RuntimeError("Unexpected local model. No prompt sent.")
    return VerifiedPort(port, pid)


def terminate_group(proc):
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGTERM)
    try:
        proc.wait(timeout=8)
    except subprocess.TimeoutExpired:
        pass
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()


@contextlib.contextmanager
def running(reuse=False):
    validate_weights()
    with (BASE / "inference.lock").open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if reuse:
                yield active_port(lock)
                return
            raise RuntimeError("Icarus is in use. Finish that session before loading another copy.") from None
        lock.truncate(0)
        # Use the pinned runtime's agent launcher. Standalone serve keeps old
        # session slots forever, causing HTTP 429 on the next conversation.
        from muse_inference.config import load_settings
        with socket.create_server(("127.0.0.1", 0)) as sock:
            port = sock.getsockname()[1]
            settings = load_settings(dict(host="127.0.0.1", port=port, model_id=MODEL,
                context=32768, default_max_tokens=4096, concurrency=1,
                prefix_cache_entries=1, dflash=True, kv_storage="q4_gs32_zpf16"))
            cmd = [str(PYTHON), "-IBm", "muse_inference.launch", str(EXPORT / "model.pte"),
                   settings.model_dump_json(), str(sock.fileno()), "opencode"]
            proc = subprocess.Popen(["/usr/bin/sandbox-exec", "-p", LOCAL_NETWORK, *cmd],
                                    cwd=BASE, env=environment(), start_new_session=True,
                                    pass_fds=(sock.fileno(),), stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + 300
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError(f"Muse Inference exited during startup ({proc.returncode}). "
                                       "Run icarus doctor --verify and check free memory.")
                try:
                    models = api(port, "models")
                except (OSError, http.client.HTTPException, RuntimeError):
                    time.sleep(.4)
                    continue
                if [m["id"] for m in models["data"]] != [MODEL] or not owns_port(proc.pid, port):
                    raise RuntimeError("Unexpected model or listener. No prompt sent.")
                lock.write(f"{proc.pid} {port}\n")
                lock.flush()
                yield VerifiedPort(port, proc.pid)
                return
            raise RuntimeError("Muse Inference startup timed out.")
        finally:
            lock.truncate(0)
            terminate_group(proc)


def output_limit(effort):
    return 8192 if effort in {"high", "xhigh"} else 4096


def complete(port, messages, effort="low", limit=None, tools=None):
    limit = limit or output_limit(effort)
    payload = dict(model=MODEL, messages=messages, reasoning_effort=effort, max_tokens=limit,
                   stream=False, temperature=1.0, top_p=.95, top_k=64)
    if tools:
        payload["tools"] = tools
    response = api(port, "chat/completions", payload, timeout=900)
    choice = response["choices"][0]
    if choice.get("finish_reason") == "length":
        raise RuntimeError("Local generation reached its limit. Split the request or use lower effort.")
    return choice["message"], response.get("usage", {})


def stream_answer(port, messages, effort):
    """Stream only visible answer text. Discard reasoning and control sequences."""
    data = dict(model=MODEL, messages=messages, reasoning_effort=effort, max_tokens=output_limit(effort),
                stream=True, temperature=1.0, top_p=.95, top_k=64)
    conn = http.client.HTTPConnection("127.0.0.1", int(port), timeout=900)
    try:
        if isinstance(port, VerifiedPort):
            port.verify_connection(conn)
        conn.request("POST", "/v1/chat/completions", json.dumps(data),
                     {"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f"Local Muse returned HTTP {response.status}.")
        finished = False
        for line in response:
            if line.strip() == b"data: [DONE]":
                if finished:
                    return
                break
            if not line.startswith(b"data:"):
                continue
            for choice in json.loads(line[5:]).get("choices", []):
                if choice.get("finish_reason") == "length":
                    raise RuntimeError("Generation limit reached. Try a shorter question.")
                finished |= choice.get("finish_reason") == "stop"
                delta = choice.get("delta") or {}
                if delta.get("tool_calls"):
                    raise RuntimeError("Quick mode has no tools.")
                text = delta.get("content") or ""
                if text:
                    yield "".join(c for c in text if c.isprintable() or c in "\n\t")
        raise RuntimeError("Incomplete response from local Muse.")
    finally:
        conn.close()
