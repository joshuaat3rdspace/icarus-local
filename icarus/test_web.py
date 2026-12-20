"""Browser gateway policy tests. No network, installed browser or user session."""
import unittest
from unittest.mock import AsyncMock

from mcp import types
from mcp.shared.memory import create_connected_server_and_client_session

if __package__:
    from . import web_mcp as web
else:
    import web_mcp as web


def tool(name, fields):
    props = {key: {"type": value} for key, value in fields.items()}
    return types.Tool(name="browser_" + name, inputSchema=dict(type="object", properties=props))


def catalog():
    return web.catalog([
        tool("navigate", {"url": "string"}),
        tool("tabs", {"url": "string", "index": "number", "action": "string",
                      "isolatedContext": "string"}),
        tool("snapshot", {"target": "string", "filename": "string", "future": "string"}),
        tool("take_screenshot", {"scale": "string", "filename": "string"}),
        tool("press_key", {"key": "string"}),
        tool("fill_form", {"fields": "array"}),
        tool("resize", {"width": "number", "height": "number"}),
        tool("evaluate", {"function": "string"}),
        tool("run_code_unsafe", {"code": "string"}),
        tool("file_upload", {"paths": "array"}),
        tool("network_requests", {}), tool("future_command", {}),
    ])


class GatewayTests(unittest.TestCase):
    def test_public_https_only(self):
        for url in ["https://example.com/a?b=1#test", "HTTPS://EXAMPLE.COM:443/"]:
            web.check_url(url)
        for url in [
            "http://example.com", "file:///etc/passwd", "javascript:void(0)", "data:text/plain,test",
            "https://localhost", "https://sample.local", "https://test.internal", "https://proxy.lan",
            "https://192.168.1.1", "https://[::1]", "https://1.0.0.1", "https://2130706433",
            "https://0177.0.0.1", "https://127.1", "https://0x7f000001", "https://127%2e0%2e0%2e1",
            "https://example.com:8888", "https://example.com@localhost", "https://user@" + "example.com",
            "https://example.com\\@localhost", "https://example.com\n", "https://example.com/a b",
            "https://example.com./", "https://sub..example.com", "https://example.com/" + "x" * 4096,
        ]:
            with self.subTest(url=url[:40]), self.assertRaises(ValueError):
                web.check_url(url)

    def test_capability_allowlist(self):
        tools = catalog()
        self.assertEqual(set(tools), {"browser_" + x for x in (
            "navigate", "tabs", "snapshot", "take_screenshot", "press_key", "fill_form", "resize")})
        self.assertEqual(set(tools["browser_snapshot"].inputSchema["properties"]), {"target"})
        self.assertNotIn("filename", tools["browser_take_screenshot"].inputSchema["properties"])
        self.assertNotIn("isolatedContext", tools["browser_tabs"].inputSchema["properties"])
        self.assertTrue(all(item.inputSchema["additionalProperties"] is False for item in tools.values()))

    def test_isolation_and_proxy_configuration(self):
        url = "http://127.0.0.1:42000"
        server = web.parameters("/temporary", url)
        self.assertEqual(server.cwd, "/temporary")
        self.assertEqual(server.env["HOME"], server.cwd)
        for flag in ["--isolated", "--ignore-roots", "--sandbox", "--no-webmcp", "--block-service-workers"]:
            self.assertIn(flag, server.args)
        for flag, value in [("--proxy-server", url), ("--proxy-bypass", "<-loopback>"),
                            ("--caps", "vision"), ("--output-dir", server.cwd)]:
            self.assertEqual(server.args[server.args.index(flag) + 1], value)
        for flag in ["--no-sandbox", "--ignore-https-errors", "--allow-unrestricted-file-access",
                     "--extension", "--cdp-endpoint", "--user-data-dir", "--storage-state"]:
            self.assertNotIn(flag, server.args)
        with self.assertRaises(ValueError):
            web.parameters("/temporary", "http://example.com:42000")


class GatewayDispatchTests(unittest.IsolatedAsyncioTestCase):
    async def test_unauthorized_calls_never_reach_browser(self):
        browser = AsyncMock()
        async with create_connected_server_and_client_session(web.gateway(browser, catalog())) as client:
            # A client may send a tool name directly without calling list_tools.
            for name, args in [
                ("evaluate", {"function": "noop"}), ("run_code_unsafe", {"code": "noop"}),
                ("file_upload", {"paths": ["private"]}), ("network_requests", {}),
                ("navigate", {"url": "file:///private"}), ("tabs", {"action": "new", "url": "https://127.0.0.1"}),
                ("tabs", {"action": "select", "index": -1}), ("tabs", {"action": "select"}),
                ("tabs", {"action": "new", "isolatedContext": "other"}),
                ("take_screenshot", {"filename": "private"}), ("snapshot", {"future": "anything"}),
                ("fill_form", {"fields": [{"filename": "private"}]}),
                ("press_key", {"key": "Meta+V"}), ("resize", {"height": 100000, "width": 512}),
            ]:
                with self.subTest(tool=name):
                    reply = await client.call_tool("browser_" + name, args)
                    self.assertTrue(reply.isError)
                    self.assertNotIn("private", str(reply))
            browser.call_tool.assert_not_called()

    async def test_images_and_text_forwarded_errors_scrubbed(self):
        browser = AsyncMock()
        blocks = [types.TextContent(type="text", text="sample"),
                  types.ImageContent(type="image", mimeType="image/png", data="AA==")]
        browser.call_tool.return_value = types.CallToolResult(content=blocks)
        async with create_connected_server_and_client_session(web.gateway(browser, catalog())) as client:
            name, args = "browser_take_screenshot", {"scale": "css"}
            reply = await client.call_tool(name, args)
            self.assertFalse(reply.isError)
            self.assertEqual(reply.content, blocks)
            browser.call_tool.assert_awaited_once_with(name, args)
            browser.call_tool.side_effect = RuntimeError("private sample")
            reply = await client.call_tool("browser_snapshot", {})
            self.assertTrue(reply.isError)
            self.assertNotIn("private sample", str(reply))


if __name__ == "__main__":
    unittest.main()
