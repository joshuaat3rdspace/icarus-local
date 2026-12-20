"""Exercise isolated Chrome through MCP using only disposable loopback pages."""

import asyncio
import base64
import io
import secrets
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mcp.shared.memory import create_connected_server_and_client_session
import web_mcp
import web_proxy


async def check_chrome(origin, token, directory):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    cli = web_mcp.CHROME
    server = StdioServerParameters(
        command="/opt/homebrew/bin/node",
        args=[str(cli), "--browser", "chrome", "--isolated", "--headless",
              "--sandbox", "--no-webmcp", "--codegen", "none", "--caps", "vision",
              "--output-dir", directory, "--allowed-origins", origin],
        cwd=directory,
    )
    async with stdio_client(server) as streams, ClientSession(*streams) as upstream:
        await upstream.initialize()
        tools = web_mcp.catalog((await upstream.list_tools()).tools)
        async with create_connected_server_and_client_session(web_mcp.gateway(upstream, tools)) as client:
            await check_actions(origin, token, upstream, client)


async def check_actions(origin, token, upstream, session):
    from PIL import Image

    async def call(tool, **args):
        result = await session.call_tool(tool, args)
        if result.isError:
            text = "\n".join(item.text for item in result.content if item.type == "text")
            raise RuntimeError(f"{tool} failed. {text[:500]}")
        return result.content

    async def expect_page(heading):
        items = await call("browser_snapshot")
        if not any(item.type == "text" and heading in item.text for item in items):
            raise AssertionError(f"Active tab did not show {heading!r}")

    async def expect_color(rgb):
        # Inspect the actual MCP image, not its filename or the page markup.
        # Wheel dispatch returns before the compositor has necessarily painted.
        for _ in range(5):
            items = await call("browser_take_screenshot", type="png", scale="css")
            image, = [item for item in items if item.type == "image"]
            with Image.open(io.BytesIO(base64.b64decode(image.data, validate=True))) as frame:
                if image.mimeType != "image/png" or frame.format != "PNG":
                    raise AssertionError("Expected a PNG screenshot")
                point = (frame.width // 2, frame.height // 2)
                pixel = frame.convert("RGB").getpixel(point)
                if pixel == rgb:
                    return dict(x=point[0], y=point[1])
            await asyncio.sleep(0.1)
        raise AssertionError(f"Expected screenshot color {rgb}, got {pixel}")

    async def fixture(path):
        # The gateway rejects loopback URLs. Only the synthetic fixture driver
        # can seed each tab. All interactions use the production policy.
        result = await upstream.call_tool("browser_navigate", {"url": origin + path})
        if result.isError:
            raise AssertionError("Fixture navigation failed")

    try:
        if not (await session.call_tool("browser_navigate", {"url": origin})).isError:
            raise AssertionError("Gateway accepted a loopback URL")
        await fixture("/")
        await call("browser_type", target="#value", text=token + "x")
        await call("browser_press_key", key="Backspace")
        await call("browser_click", target="#send")
        await expect_page(f"Received {token}")

        await call("browser_tabs", action="new")
        await fixture("/visual")
        point = await expect_color((30, 81, 190))
        await call("browser_mouse_move_xy", **point)
        await call("browser_mouse_wheel", deltaX=0, deltaY=4096)
        point = await expect_color((0, 122, 90))
        await call("browser_mouse_click_xy", **point)
        await expect_page("Visual click verified")
        await call("browser_tabs", action="select", index=0)
        await expect_page(f"Received {token}")
        await call("browser_tabs", action="close", index=1)
        await expect_page(f"Received {token}")
    finally:
        await call("browser_close")


async def check_proxy():
    # Drive the lower-level browser to ensure even a request that bypasses
    # the gateway's URL guard cannot use Chrome's implicit loopback exception.
    connections = []

    def probe(reader, writer):
        connections.append(True)
        writer.close()

    async with await asyncio.start_server(probe, "127.0.0.1", 0) as listener:
        url = f"http://127.0.0.1:{listener.sockets[0].getsockname()[1]}/proxy-probe"
        with (patch.object(web_proxy, "_host", wraps=web_proxy._host) as seen,
              patch.object(web_proxy, "_connect", side_effect=OSError)):
            async with web_mcp.isolated_chrome(headless=True) as session:
                result = await session.call_tool("browser_navigate", {"url": url})
                await session.call_tool("browser_close", {})
            if connections or not any(url.encode() in item.args[0] for item in seen.call_args_list):
                raise AssertionError("Chrome missed its mandatory proxy for loopback traffic")
            if not result.isError and "403" not in str(result):
                raise AssertionError("Chrome did not report a blocked local request")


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
            elif self.path == "/visual":
                page = ('<!doctype html><body style="margin:0">'
                        '<div style="height:100vh;background:#1e51be"></div>'
                        '<a href="/done" aria-label="Finish" '
                        'style="display:block;height:100vh;background:#007a5a"></a>')
            elif self.path == "/done":
                page = "<h1>Visual click verified</h1>"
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
            asyncio.run(asyncio.wait_for(check_chrome(origin, token, tmp), timeout=90))
        finally:
            httpd.shutdown()
            thread.join()
    print("PASS  Chrome gateway verified tabs, typing, keyboard, clicks, scrolling and screenshot pixels.")
    asyncio.run(asyncio.wait_for(check_proxy(), timeout=90))
    print("PASS  Chrome proxy blocked a loopback request before it reached the test server.")


if __name__ == "__main__":
    main()
