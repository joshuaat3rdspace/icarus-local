"""Real standalone OpenCode and stdio MCP, with loopback-only model and fake Ergo.

No real account, AWS config, network service, model, desktop or dialog is used.
"""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runtime
import terminal


QUESTION = "What is the capital of France?"
TOOL = "ergo_consult_ergo"
PROFILE = "fixture-only"
REPLY = "synthetic-bedrock-answer"


def fixture_server():
    """Retain the real tool schema, input checks, confirmation logic and parser."""
    import ergo_mcp as ergo

    def fake_run(args, payload, timeout):
        if args[0] == "/usr/bin/osascript" and payload.endswith(QUESTION):
            return b"APPROVED"
        if args[:3] == [ergo.AWS, "bedrock-runtime", "converse"]:
            path = Path(args[args.index("--cli-input-json") + 1].removeprefix("file://"))
            request = json.loads(path.read_text())
            if request["messages"] == [{"role": "user", "content": [{"text": QUESTION}]}]:
                return json.dumps({"output": {"message": {"content": [{"text": REPLY}]}}}).encode()
        raise ValueError("Unexpected fixture request")

    with patch.object(ergo, "HOME", Path.cwd()), patch.object(ergo, "_run", side_effect=fake_run):
        ergo.mcp.run(transport="stdio")


class DesktopBridgeTests(unittest.TestCase):
    @patch.dict(os.environ, {"ICARUS_BEDROCK_PROFILE": PROFILE})
    def test_ergo_round_trip(self):
        requests = []

        class Stub(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                if self.path != "/v1/chat/completions":
                    self.send_error(404)
                    return
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                tools = {t["function"]["name"]: t["function"] for t in payload.get("tools", [])}
                requests.append(tools)
                # The first request can race cold MCP startup. Ask for one harmless
                # check per step in our empty temporary workspace until it is ready.
                if any(m.get("tool_call_id") == "call_fixture" for m in payload["messages"]):
                    ok = any(m["role"] == "tool" and REPLY in str(m.get("content"))
                             for m in payload["messages"])
                    delta = dict(content="fixture-passed" if ok else "fixture-failed")
                    reason = "stop"
                elif len(requests) > 20:
                    delta, reason = dict(content="missing MCP"), "stop"
                else:
                    if TOOL in tools:
                        name, call_id, args = TOOL, "call_fixture", {"question": QUESTION}
                    else:
                        time.sleep(1)
                        name, call_id, args = "glob", f"wait_{len(requests)}", {"pattern": "ready.txt"}
                    delta = dict(tool_calls=[dict(index=0, id=call_id, type="function",
                                                  function=dict(name=name, arguments=json.dumps(args)))])
                    reason = "tool_calls"
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for part, finish in [({"role": "assistant"}, None), (delta, None), ({}, reason)]:
                    chunk = dict(id="fixture", object="chat.completion.chunk", created=1000,
                                 model=runtime.MODEL, choices=[dict(index=0, delta=part, finish_reason=finish)])
                    self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                self.wfile.write(b"data: [DONE]\n\n")

        with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(("127.0.0.1", 0), Stub) as httpd:
            home = Path(tmp).resolve()
            (home / ".aws").mkdir()
            (home / ".aws/config").write_text(f"[profile {PROFILE}]\n")
            port = httpd.server_port
            with patch.object(terminal, "BASE", home):
                command, env = terminal.launch(port, {}, False, "low", "Fixture.", ergo=True)
            cfg = json.loads(env["OPENCODE_CONFIG_CONTENT"])
            cfg["plugins"] = terminal.config(port, {}, False, "low", "", ergo=True)["plugins"]
            cfg["skills"] = []
            servers = cfg["mcp"]["servers"]
            self.assertEqual(set(servers), {"ergo"})
            servers["ergo"]["command"] = [str(runtime.PYTHON), "-IB", str(Path(__file__).resolve()), "--fixture"]
            # The non-interactive client cannot ask. Grant only this test double.
            self.assertNotIn(terminal.rule(TOOL, "*", "allow"), cfg["permissions"])
            cfg["permissions"].append(terminal.rule(TOOL, "*", "allow"))
            env.update(HOME=str(home), TMPDIR=str(home), OPENCODE_CONFIG_CONTENT=json.dumps(cfg))
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            try:
                result = subprocess.run(
                    ["/usr/bin/sandbox-exec", "-p", runtime.LOCAL_NETWORK, *command,
                     "run", "--model", cfg["model"], "--archived", "--title", "Fixture"],
                    input="Test the fixture.", text=True, env=env, cwd=home,
                    capture_output=True, timeout=75)
            finally:
                httpd.shutdown()
                thread.join()
        self.assertEqual(result.returncode, 0)
        self.assertIn("fixture-passed", result.stdout)
        self.assertTrue(any("question" in tools[TOOL]["parameters"]["properties"]
                            for tools in requests if TOOL in tools))
        for tools in requests:
            self.assertTrue(set(tools) <= {TOOL, "read", "glob", "grep", "list", "skill"},
                            f"Unexpected permissions {sorted(tools)}")


if __name__ == "__main__":
    if sys.argv[1:] == ["--fixture"]:
        fixture_server()
    else:
        unittest.main()
