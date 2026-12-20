"""Offline connector fixtures. Never read user definitions or contact remote services."""

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

if __package__:
    from . import connectors as bridge
else:
    import connectors as bridge


# Minimal local Node service using stdio only. No packages or installation needed.
_FIXTURE = r"""
const lines = require("node:readline").createInterface({input: process.stdin});
lines.on("line", line => {
  const {id, method, params} = JSON.parse(line);
  if (id === undefined) return;
  let result;
  if (method === "initialize") {
    result = {protocolVersion: params.protocolVersion, capabilities: {tools: {}},
              serverInfo: {name:"local-fixture", version:"1"}};
  } else if (method === "tools/list") {
    result = {tools: ["summary", "browser_tabs", "shell", "run_command"].map(
        name => ({name, description: "fixture", inputSchema:{type:"object", properties:{}}}))};
  } else if (method === "tools/call") {
    const good = process.env.REDASH_FIXTURE === "set" && !process.env.UNRELATED_PARENT_FIXTURE;
    result = {content: [{type:"text", text: good ? "synthetic-ok" : "unexpected"}]};
  } else { process.exit(2); }
  console.log(JSON.stringify({jsonrpc: "2.0", id, result}));
});
"""


class ConnectorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(patch.dict(os.environ, {"UNRELATED_PARENT_FIXTURE": "unused"}))
        self.confirm = self.enterContext(patch.object(bridge, "_confirm", return_value=True))

    def file(self, name, content):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content if isinstance(content, str) else json.dumps(content))
        path.chmod(0o600)
        return path

    def cache(self):
        self.file(".codex/config.toml", """
[mcp_servers.redash]
command = "npx"
args = ["-y", "redash-mcp-fixture"]
env = { REDASH_FIXTURE = "set" }
""")
        folder = ".npm/_npx/123abc/node_modules/redash-mcp-fixture/"
        self.file(folder + "package.json", {"name": "redash-mcp-fixture", "bin": {"only": "index.js"}})
        return self.file(folder + "index.js", _FIXTURE)

    async def test_cached_node_server_real_stdio(self):
        path = self.cache()
        plan = bridge._select("redash")
        self.assertEqual(plan.target, "/opt/homebrew/bin/node")
        self.assertEqual(plan.args, (str(path),))
        self.assertNotIn("REDASH_FIXTURE", str(bridge.inventory()))
        async with bridge.connect("codex:redash") as (session, tools):
            self.assertEqual(list(tools), ["summary"])
            self.assertEqual(tools["summary"]["parameters"]["type"], "object")
            result = await session.call_tool("summary", {})
            self.assertEqual(result.content[0].text, "synthetic-ok")
        self.confirm.assert_called_once()

    async def test_cancel_or_changed_entry_prevents_launch(self):
        script = self.cache()
        self.confirm.return_value = False
        with patch.object(bridge, "_streams") as streams:
            with self.assertRaises(bridge.Unavailable):
                async with bridge.connect("redash"):
                    self.fail()
            self.confirm.side_effect = lambda _: bool(script.write_text("// replaced"))
            with self.assertRaisesRegex(bridge.Unavailable, "changed"):
                async with bridge.connect("redash"):
                    self.fail()
            streams.assert_not_called()

    def test_never_install_missing_or_ambiguous_package(self):
        path = self.cache()
        path.unlink()
        self.assertRaises(bridge.Unavailable, bridge._select, "redash")
        path.write_text(_FIXTURE)
        self.file(".npm/_npx/999/node_modules/redash-mcp-fixture/package.json",
                  {"name": "redash-mcp-fixture", "bin": "second.js"})
        self.file(".npm/_npx/999/node_modules/redash-mcp-fixture/second.js", _FIXTURE)
        self.assertRaises(bridge.Unavailable, bridge._select, "redash")

    def test_blocks_shell_flags_host_only_and_unsafe_parameters(self):
        for name in ("shell", "node_repl", "codex_app", "cua_repl", "computer-history", "browser"):
            self.assertRaises(bridge.Unavailable, bridge._plan, self.home, "codex:" + name, {})
        for entry in ({"command": "node", "args": ["-e", "unused"]},
                      {"command": "npx", "args": ["-y", "unrelated"]},
                      {"command": "bash", "args": []},
                      {"command": "npx", "args": ["-y", "redash-mcp"], "env": {"NODE_OPTIONS": "x"}},
                      {"command": "node", "disabled": True},
                      {"command": "node", "enabled_tools": ["read"]}):
            self.assertRaises(bridge.Unavailable, bridge._plan, self.home, "codex:redash", entry)

    def test_inventory_keeps_sensitive_fields_private(self):
        self.file(".claude.json", {"mcpServers": {
            "service": {"type": "http", "url": "https://docs.example.com/mcp"},
            "auth": {"url": "https://docs.example.com/mcp", "headers": {"Authorization": "example-only"}},
            "embedded": {"url": "https://docs.example.com/mcp?key=example-only"},
            "wrong\nname": {"command": "secret-parameter"},
            "shell": {"command": "node", "args": ["secret-parameter"]}}})
        self.file(".codex/config.toml", '[mcp_servers.service]\nurl="https://docs.example.com/mcp"')
        inventory = str(bridge.inventory())
        for value in ("example-only", "docs.example.com", "Authorization", "secret-parameter", "wrong"):
            self.assertNotIn(value, inventory)
        self.assertIn("host-only", inventory)
        self.assertRaises(bridge.Unavailable, bridge._select, "service")
        self.assertEqual(bridge._select("claude:service").kind, "https")
        self.assertRaises(bridge.Unavailable, bridge._select, "auth")

    def test_enabled_official_plugin_only(self):
        folder = self.home / ".claude/plugins/cache/claude-plugins-official/fixture/v1"
        key = "fixture@claude-plugins-official"
        self.file(".claude/plugins/installed_plugins.json", {"plugins": {
            key: [{"scope": "user", "installPath": str(folder)}]}})
        self.file(folder / ".mcp.json", {"mcpServers": {
            "fixture": {"type": "http", "url": "https://docs.example.com"},
            "other": {"command": "not-a-tool"}}})
        self.assertEqual(bridge.inventory(), [])
        self.file(".claude/settings.json", {"enabledPlugins": {key: True}})
        self.assertEqual(bridge._select("fixture").name, "plugin-fixture:fixture")
        self.assertEqual(len(bridge.inventory()), 1)

    def test_only_deliberate_independent_credentials_and_public_https(self):
        entry = {"url": "https://docs.example.com/mcp", "bearer_token_env_var": "ICARUS_MCP_FIXTURE"}
        with patch.dict(os.environ, {"ICARUS_MCP_FIXTURE": "not-for-display"}):
            self.assertRaises(bridge.Unavailable, bridge._remote, "claude:fixture", entry)
            config = self.file(".config/icarus/mcp.json", {"mcpServers": {"fixture": entry}})
            self.assertNotIn("not-for-display", str(bridge.inventory()))
            self.assertEqual(bridge._select("fixture").env["Authorization"], "ICARUS_MCP_FIXTURE")
            config.chmod(0o644)
            self.assertRaises(bridge.Unavailable, bridge._select, "fixture")
        for raw in ("http://example.com", "https://127.0.0.1", "https://host.local/",
                    "https://example.com:81", "https://example.com#section", "file:///tmp/a"):
            self.assertRaises(bridge.Unavailable, bridge._remote, "claude:fixture", {"url": raw})

    async def test_reject_unsafe_catalog(self):
        tool = Mock(inputSchema={"$ref": "https://docs.example.com/schema"}, outputSchema=None)
        tool.name = "summary"
        session = Mock(list_tools=AsyncMock(return_value=Mock(tools=[tool], nextCursor=None)))
        with self.assertRaises(bridge.Unavailable):
            await bridge._catalog(session)
        self.assertTrue(bridge._schema({"nested": [{"$ref": "#/$defs/id"}]}))

    async def test_large_catalog_pagination_and_bounds(self):
        def item(i):
            value = Mock(inputSchema={"type": "object"}, outputSchema=None, description="x" * 480)
            value.name = f"report_{i}"
            return value
        tools = [item(i) for i in range(67)]
        session = Mock(list_tools=AsyncMock(side_effect=[Mock(tools=tools[:40], nextCursor="two"),
                                                       Mock(tools=tools[40:], nextCursor=None)]))
        self.assertEqual(len(await bridge._catalog(session)), 67)
        huge = item(0)
        huge.inputSchema["description"] = "x"*24000
        for invalid in [tools + [tools[0]], [huge], [item(i) for i in range(257)]]:
            session = Mock(list_tools=AsyncMock(return_value=Mock(tools=invalid, nextCursor=None)))
            with self.assertRaises(bridge.Unavailable):
                await bridge._catalog(session)


if __name__ == "__main__":
    unittest.main()
