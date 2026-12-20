"""Opt-in smoke test. Only a generated loopback page can receive browser actions."""
import asyncio
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

sys.path.insert(0, str(Path(__file__).resolve().parent))
from runtime import CHROME, ROOT, complete, running


async def check_navigation(port, url, token, directory):
    server = StdioServerParameters(command="/opt/homebrew/bin/node", args=[
        str(CHROME), "--browser", "chrome", "--isolated", "--headless", "--sandbox",
        "--no-webmcp", "--codegen", "none", "--allowed-origins", url.rstrip("/")], cwd=directory)
    async with stdio_client(server) as streams, ClientSession(*streams) as session:
        await session.initialize()
        tool = next(t for t in (await session.list_tools()).tools if t.name == "browser_navigate")
        schema = [dict(type="function", function=dict(name=tool.name, description=tool.description,
                                                       parameters=tool.inputSchema))]
        messages = [dict(role="user", content=f"Use browser_navigate once on {url} then "
                                              "answer with only the text of the heading.")]
        message, _ = await asyncio.to_thread(complete, port, messages, tools=schema)
        call, = message.get("tool_calls", [])
        action = call["function"]
        if action["name"] != tool.name or json.loads(action["arguments"]) != {"url": url}:
            raise ValueError("Unexpected tool or navigation, declined")
        result = await session.call_tool(tool.name, {"url": url})
        if result.isError:
            raise ValueError("Navigation failed in Chrome")
        snapshot = await session.call_tool("browser_snapshot", {})
        content = "\n".join(v.text for v in snapshot.content if v.type == "text")
        if snapshot.isError or token not in content:
            raise ValueError("Test page not found in Chrome snapshot " + content[:240])
        messages.extend([message, {"role": "tool", "tool_call_id": call["id"], "content": content}])
        answer, _ = await asyncio.to_thread(complete, port, messages, tools=schema)
        if token not in answer.get("content", "") or answer.get("tool_calls"):
            raise ValueError("Unexpected final answer from Glimmer")
        print("PASS  Glimmer requested the exact local Chrome URL and read the random heading.")


def main():
    token = "BLUE-" + secrets.token_hex(5)

    class Page(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(f"<h1>{token}</h1>".encode())

    start = time.monotonic()
    with running() as port, TemporaryDirectory() as tmp:
        print(f"Local server ready after {time.monotonic() - start:.1f}s")
        with ThreadingHTTPServer(("127.0.0.1", 0), Page) as httpd:
            thread = Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            try:
                url = f"http://127.0.0.1:{httpd.server_port}/"
                asyncio.run(check_navigation(port, url, token, tmp))
            finally:
                httpd.shutdown()
                thread.join()
        result = subprocess.run([ROOT / "icarus", "handoff"], text=True, capture_output=True,
                                input="Return only the uppercase form of canary-oak-594.", cwd=tmp,
                                timeout=480)
        if result.returncode or "CANARY-OAK-594" not in result.stdout:
            raise ValueError(f"Handoff failed ({result.returncode}). {result.stderr[:200]}")
        print("PASS  A second CLI reused the loaded model for a separate stdin handoff.")


if __name__ == "__main__":
    main()
