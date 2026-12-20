"""Exercise the local Playwright MCP and isolated Chrome with a loopback form."""

import asyncio
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread


async def check_chrome(origin, token, directory):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    cli = Path.home() / ".local/share/icarus/chrome/node_modules/@playwright/mcp/cli.js"
    server = StdioServerParameters(
        command="node",
        args=[str(cli), "--browser", "chrome", "--isolated", "--headless",
              "--sandbox", "--no-webmcp", "--codegen", "none", "--allowed-origins", origin],
        cwd=directory,
    )
    async with stdio_client(server) as streams, ClientSession(*streams) as session:
        await session.initialize()

        async def call(tool, **args):
            result = await session.call_tool(tool, args)
            text = "\n".join(item.text for item in result.content if item.type == "text")
            if result.isError:
                raise RuntimeError(f"{tool} failed. {text[:500]}")
            return text

        try:
            await call("browser_navigate", url=origin + "/")
            await call("browser_type", target="#value", text=token)
            await call("browser_click", target="#send")
            if f"Received {token}" not in await call("browser_snapshot"):
                raise AssertionError("Chrome did not display the expected form response")
        finally:
            await call("browser_close")


def main():
    token = secrets.token_hex(12)

    class Fixture(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path == "/":
                page = ('<form action="/check"><input id="value" name="value">'
                        '<button id="send">Check</button></form>')
            elif self.path == f"/check?value={token}":
                page = f"<h1>Received {token}</h1>"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(page.encode())

    with TemporaryDirectory() as tmp, ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as httpd:
        origin = f"http://127.0.0.1:{httpd.server_port}"
        thread = Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            asyncio.run(asyncio.wait_for(check_chrome(origin, token, tmp), timeout=45))
        finally:
            httpd.shutdown()
            thread.join()
    print("PASS  Chrome MCP opened an isolated tab, typed, clicked, verified and closed.")


if __name__ == "__main__":
    main()
