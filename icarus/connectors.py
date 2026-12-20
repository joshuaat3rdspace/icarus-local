"""Opt-in access to one installed MCP definition. No client login caches or installers."""

import asyncio
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import tomllib
from urllib.parse import urlsplit

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

if __package__:
    from . import web_proxy
else:
    import web_proxy

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
_HOST = {"shell", "node_repl", "codex_app", "cua_repl", "computer-history", "browser",
         "chrome", "computer-use", "terminal", "playwright", "filesystem", "claude-code"}
_LOCAL = {"redash", "google-sheets"}
_RESTRICTED = re.compile(
    r"(?:^|[_.-])(?:browser|chrome|computer|mac|desktop|shell|terminal|bash|exec|eval|script|"
    r"javascript|python|code|filesystem|repl|command|password|credentials|secret|token|screenshot)"
    r"(?:[_.-]|$)", re.I)


class Unavailable(ValueError):
    pass


def _need(test, reason):
    if not test:
        raise Unavailable(reason)


def _load(path, *, private=False):
    if not path.exists():
        return {}
    info = path.stat()
    _need(path.resolve() == path and path.is_file() and info.st_size <= 24_000_000 and
          info.st_uid == os.getuid() and info.st_mode & (0o077 if private else 0o022) == 0,
          "check ownership, permissions or file size")
    parser = tomllib.loads if path.suffix == ".toml" else json.loads
    value = parser(path.read_text(encoding="utf-8"))
    _need(isinstance(value, dict), "expected a settings object")
    return value


def _definitions(home):
    """Only user-level settings, explicit personal project settings and enabled plugin metadata."""
    definitions, notices = {}, []

    def read(label, relative, private=False):
        try:
            return _load(home / relative, private=private)
        except (ValueError, OSError, RecursionError):
            notices.append(f"{label} settings unavailable. Check format, file ownership and permissions.")
            return {}

    def add(source, mapping, disabled=()):
        if not isinstance(mapping, dict):
            return
        for name, entry in mapping.items():
            if isinstance(name, str) and _NAME.fullmatch(name) and isinstance(entry, dict):
                definitions[source + ":" + name] = ({"disabled": True} if name in disabled else entry)

    codex = read("Codex", ".codex/config.toml")
    add("codex", codex.get("mcp_servers"))
    plugins = codex.get("plugins", {})
    if isinstance(plugins, dict):
        for plugin, settings in plugins.items():
            if isinstance(settings, dict) and settings.get("enabled") is True:
                host = {"unified-computer-use": "cua_repl", "computer-history": "computer-history",
                        "codex-app-tools": "codex_app"}.get(plugin.partition("@")[0])
                if host:
                    definitions.setdefault("codex:" + host, {})
    claude = read("Claude", ".claude.json")
    settings = read("Claude preferences", ".claude/settings.json")
    project = {}
    if isinstance(claude.get("projects"), dict):
        # The phone service has an isolated copy of this module, without the
        # model runtime. Resolve its checkout without importing project code.
        source = Path(__file__).resolve().parent
        if source == Path.home() / ".local/share/icarus/linq/app":
            source = (Path.home() / ".local/bin/icarus").resolve(strict=True).parent
        if (source / ".source").is_symlink():
            source = (source / ".source").resolve(strict=True)
        selected = claude["projects"].get(str(source.parent))
        if isinstance(selected, dict):
            project = selected
    disabled = {name for scope in (claude, settings, project)
                if isinstance(scope.get("disabledMcpServers"), list)
                for name in scope["disabledMcpServers"] if isinstance(name, str)}
    add("claude", claude.get("mcpServers"), disabled)
    add("project", project.get("mcpServers"), disabled)
    enabled = settings.get("enabledPlugins", {})
    installed = read("Claude plugins", ".claude/plugins/installed_plugins.json").get("plugins", {})
    if isinstance(enabled, dict) and isinstance(installed, dict):
        for ident, rows in installed.items():
            label, _, marketplace = ident.partition("@")
            if (marketplace != "claude-plugins-official" or not _NAME.fullmatch(label)
                    or enabled.get(ident) is not True or not isinstance(rows, list)):
                continue
            for row in rows:
                if not isinstance(row, dict) or not isinstance(row.get("installPath"), str):
                    continue
                folder = Path(row["installPath"])
                if (row.get("scope") == "user" and folder.parent ==
                        home / ".claude/plugins/cache" / marketplace / label):
                    doc = read(label, folder / ".mcp.json")
                    # Only declarative HTTPS endpoints from plugins. Never run plugin scripts.
                    servers = doc.get("mcpServers")
                    if isinstance(servers, dict):
                        add("plugin-" + label, {n: d for n, d in servers.items()
                                                if isinstance(d, dict) and "url" in d}, disabled)
    add("icarus", read("Icarus", ".config/icarus/mcp.json", private=True).get("mcpServers"))
    return definitions, notices


@dataclass(repr=False)
class _Plan:
    name: str
    kind: str
    display: str
    target: str
    args: tuple = ()
    env: dict = field(default_factory=dict)
    fingerprint: str = ""


def _npm(home, service, args):
    _need(len(args) == 2 and args[0] in ("-y", "--yes") and
          re.fullmatch(r"(?:@[a-z0-9_-][a-z0-9._-]*/)?[a-z0-9_-][a-z0-9._-]*", args[1])
          and service in args[1] and "mcp" in args[1], "use a reviewed local server entry point")
    package = args[1]
    candidates = []
    for manifest in (home / ".npm/_npx").glob("*/node_modules/" + package + "/package.json"):
        desc = _load(manifest)
        bins = desc.get("bin")
        if isinstance(bins, dict) and len(bins) == 1:
            bins = next(iter(bins.values()))
        if desc.get("name") == package and isinstance(bins, str):
            script = manifest.parent / bins
            if script.is_file() and script.resolve().is_relative_to(manifest.parent):
                candidates.append(script.resolve())
    _need(len(candidates) == 1, "need exactly one matching installed package. No installation attempted")
    return candidates[0]


def _local(home, name, service, entry):
    _need(service in _LOCAL, "unreviewed local server. Use its original client")
    _need(not entry.get("cwd") and not entry.get("env_vars"), "requires a client-specific launch context")
    cmd, args = entry.get("command"), entry.get("args", [])
    _need(isinstance(cmd, str) and isinstance(args, list) and all(isinstance(a, str) for a in args),
          "invalid server command")
    env = entry.get("env", {})
    _need(isinstance(env, dict) and all(
        re.fullmatch(service.split("-")[0].upper() + r"_[A-Z0-9_]+", k)
        and isinstance(v, str) and "\0" not in v for k, v in env.items()),
        "unrecognized server environment. Use original client")
    if cmd in ("npx", "/opt/homebrew/bin/npx"):
        script = _npm(home, service, args)
    elif cmd in ("node", "/opt/homebrew/bin/node") and len(args) == 1:
        script = Path(args[0])
        _need(script.is_absolute() and script.is_file(), "configured script missing. Repair in original client")
        _need(service in str(script).lower(), "unrecognized service script")
    else:
        raise Unavailable("unsupported launcher. Use original client")
    node = Path("/opt/homebrew/bin/node")
    info = script.stat()
    _need(node.is_file() and os.access(node, os.X_OK) and script.resolve() == script
          and script.suffix in (".js", ".cjs", ".mjs") and stat.S_ISREG(info.st_mode)
          and info.st_uid in (0, os.getuid()) and not info.st_mode & 0o022
          and info.st_size <= 16_000_000, "unsafe or missing local entry point")
    digest = hashlib.sha256(script.read_bytes()).hexdigest()
    return _Plan(name, "stdio", "installed Node service", str(node), (str(script),), dict(env), digest)


def _remote(name, entry):
    _need(entry.get("type", "http") in ("http", "streamable-http", "streamableHttp")
          and isinstance(entry["url"], str), "requires Streamable HTTP")
    raw = entry["url"]
    url = urlsplit(raw)
    _need(re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::443)?(?:/[a-zA-Z0-9/_-]*)?", raw)
          and len(raw) < 400 and web_proxy.allowed_hostname(url.hostname),
          "use a public HTTPS endpoint without embedded credentials or query parameters")
    _need(not any(entry.get(k) for k in ("headers", "http_headers", "env_http_headers", "oauth",
                                        "authentication", "auth", "bearer_token", "scopes")),
          "client authentication is private. Configure a dedicated Icarus endpoint")
    env = {}
    key = entry.get("bearer_token_env_var")
    if key is not None:
        _need(name.startswith("icarus:") and isinstance(key, str)
              and re.fullmatch(r"ICARUS_MCP_[A-Z0-9_]+", key), "use a dedicated Icarus token reference")
        _need(key in os.environ, "dedicated Icarus token unavailable")
        env["Authorization"] = key
    return _Plan(name, "https", url.hostname, raw, env=env)


def _plan(home, name, entry):
    service = name.split(":")[-1]
    _need(service not in _HOST and not _RESTRICTED.search(service), "host-only. Use the original client")
    _need(entry.get("enabled", True) is True and entry.get("disabled", False) is False,
          "disabled in original client")
    _need(not any(entry.get(k) for k in ("disabled_tools", "enabled_tools", "tools")),
          "tool restrictions are client-specific. Use the original client")
    plan = _remote(name, entry) if "url" in entry else _local(home, name, service, entry)
    public = [name, plan.kind, plan.target, plan.args, sorted(plan.env), plan.fingerprint]
    plan.fingerprint = hashlib.sha256(json.dumps(public).encode()).hexdigest()[:12]
    return plan


def inventory() -> list[str]:
    home = Path.home()
    definitions, notices = _definitions(home)
    rows = []
    for name, entry in sorted(definitions.items()):
        try:
            plan = _plan(home, name, entry)
            status = ("installed stdio" if plan.kind == "stdio" else
                      "HTTPS with dedicated token" if plan.env else "HTTPS, may need separate sign-in")
            rows.append(f"{name}  {status}  {plan.fingerprint}")
        except Unavailable as error:
            rows.append(f"{name}  {error}")
        except (OSError, ValueError, TypeError, RuntimeError):
            rows.append(f"{name}  invalid definition. Check the original client")
    return rows + notices


def _select(name):
    home = Path.home()
    definitions, _ = _definitions(home)
    keys = [k for k in definitions if k == name or k.split(":")[-1] == name]
    _need(len(keys) == 1, "Use one exact connector from icarus mcp, including its source if ambiguous")
    try:
        return _plan(home, keys[0], definitions[keys[0]])
    except Unavailable:
        raise
    except (OSError, ValueError, TypeError, RuntimeError):
        raise Unavailable("Invalid connector definition. Check the original client") from None


def _confirm(plan):
    _need(sys.stdin.isatty() and sys.stdout.isatty(), "Use an interactive terminal to connect")
    print(f"{plan.name}  {plan.kind}  {plan.display}")
    print("This starts the service with its configured access. It can contact external systems.")
    print("Check the source configuration first. Approval covers one session only.")
    try:
        reply = input(f"Type {plan.fingerprint} to connect or press Return to cancel › ")
    except EOFError:
        return False
    return reply == plan.fingerprint


@contextmanager
def _quiet():
    # Library errors can include request metadata or malformed server messages.
    loggers = [logging.getLogger(n) for n in ("mcp.client.stdio", "mcp.client.streamable_http",
                                              "mcp.shared.session", "httpx", "httpcore")]
    levels = [log.level for log in loggers]
    try:
        for log in loggers:
            log.setLevel(logging.CRITICAL + 1)
        yield
    finally:
        for log, level in zip(loggers, levels):
            log.setLevel(level)


@asynccontextmanager
async def _streams(plan):
    if plan.kind == "stdio":
        with tempfile.TemporaryDirectory(prefix="icarus-mcp-") as tmp, open(os.devnull, "w") as log:
            env = dict(HOME=tmp, TMPDIR=tmp, PATH="/usr/bin:/bin:/opt/homebrew/bin", **plan.env)
            server = StdioServerParameters(command=plan.target, args=list(plan.args), env=env, cwd=tmp)
            async with stdio_client(server, errlog=log) as streams:
                yield streams
    else:
        headers = {}
        if plan.env:
            token = os.getenv(plan.env["Authorization"], "")
            _need(re.fullmatch(r"[!-~]{1,8192}", token), "dedicated Icarus token unavailable")
            headers["Authorization"] = "Bearer " + token
        async with web_proxy.proxy() as url, httpx.AsyncClient(
            proxy=url, trust_env=False, follow_redirects=False, headers=headers,
            timeout=httpx.Timeout(45, connect=15), limits=httpx.Limits(max_connections=4)
        ) as client, streamable_http_client(plan.target, http_client=client) as streams:
            yield streams[:2]


def _schema(value):
    if isinstance(value, list):
        return all(_schema(item) for item in value)
    if isinstance(value, dict):
        return all((k not in ("$ref", "$dynamicRef") or isinstance(v, str) and v.startswith("#"))
                   and _schema(v) for k, v in value.items())
    return True


async def _catalog(session):
    result, budget, cursor = {}, 500_000, None
    for _ in range(4):
        page = await session.list_tools(cursor=cursor)
        for t in page.tools:
            if (not _NAME.fullmatch(t.name) or _RESTRICTED.search(t.name)
                    or not _schema(t.inputSchema) or not _schema(t.outputSchema)):
                continue
            tool = dict(name=t.name, description=(t.description or "")[:500], parameters=t.inputSchema)
            size = len(json.dumps(tool))
            budget -= size
            _need(size <= 24_000 and budget >= 0 and len(result) < 256 and t.name not in result,
                  "Tool catalog too large or ambiguous. Use a scoped service")
            result[t.name] = tool
        cursor = page.nextCursor
        if not cursor:
            _need(result, "No eligible tools exposed by this service")
            return result
    raise Unavailable("Too many tool pages. Use a scoped service")


@asynccontextmanager
async def connect(name):
    plan = _select(name)
    _need(_confirm(plan), "Connection cancelled")
    _need(_select(name) == plan, "Connector changed during approval. Inspect it again")
    try:
        with _quiet():
            async with _streams(plan) as streams, ClientSession(*streams) as session:
                async with asyncio.timeout(40):
                    await session.initialize()
                    tools = await _catalog(session)
                yield session, tools
    except Exception:
        raise RuntimeError("Connector failed or closed. Verify the service and independent access. "
                           "Host sign-in sessions are not reused.") from None
