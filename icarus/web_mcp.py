"""Expose only interactive, isolated Chrome tools. Run as a local stdio MCP."""
import asyncio
from contextlib import asynccontextmanager
import json
import math
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

import jsonschema
from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client
from mcp.server import Server
from mcp.server.stdio import stdio_server

# The CLI runs this script with -I. Import siblings from its installation, never cwd.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from runtime import CHROME
from web_proxy import allowed_hostname, proxy

# Restrict both discovery and dispatch, including callers that skip discovery.
# Never forward arbitrary script evaluation, filenames, CDP, network logs, uploads
# or process controls. Names and arguments newly added upstream stay unavailable.
_FIELDS = {
    "navigate": "url", "navigate_back": "", "close": "",
    "tabs": "action index url", "resize": "width height",
    "snapshot": "target depth boxes", "take_screenshot": "element target type scale",
    "find": "text maxResults", "wait_for": "time text textGone",
    "click": "element target doubleClick button modifiers", "hover": "element target",
    "drag": "startElement startTarget endElement endTarget",
    "type": "element target text submit slowly", "press_key": "key",
    "select_option": "element target values", "fill_form": "fields",
    "handle_dialog": "accept promptText",
    "mouse_move_xy": "x y", "mouse_click_xy": "x y button clickCount",
    "mouse_drag_xy": "startX startY endX endY", "mouse_wheel": "deltaX deltaY",
}
ALLOWED = {"browser_" + name: set(fields.split()) for name, fields in _FIELDS.items()}
KEY = re.compile(r"(?:Shift\+)?(?:ArrowLeft|ArrowRight|ArrowUp|ArrowDown|Enter|Escape|Tab|"
                 r"Home|End|Space|PageUp|PageDown|Backspace|Delete|[a-zA-Z0-9])")


def check_url(url):
    """Check syntax here. DNS and redirects are checked at the separate proxy."""
    if (not isinstance(url, str) or len(url) > 4096 or not url.isascii()
            or not url.isprintable() or " " in url or "\\" in url):
        raise ValueError("Use a public HTTPS URL")
    parts = urlsplit(url)
    host = parts.hostname or ""
    if (parts.scheme != "https" or not allowed_hostname(host)
            or parts.netloc.lower() not in {host, host + ":443"}):
        raise ValueError("Use a public HTTPS domain on port 443")


def catalog(tools):
    result = {}
    for tool in tools:
        if tool.name not in ALLOWED:
            continue
        fields = ALLOWED[tool.name]
        source = tool.inputSchema
        props = {key: value for key, value in source["properties"].items() if key in fields}
        required = source.get("required", [])
        if not set(required) <= props.keys():
            continue  # Fail closed if an update requires another field.
        schema = dict(type="object", properties=props, additionalProperties=False)
        if required:
            schema["required"] = required
        description = tool.description
        if "url" in props:
            description = (description or "") + " Use a public HTTPS domain only, without credentials."
        result[tool.name] = types.Tool(name=tool.name, description=description, inputSchema=schema)
    return result


def validate(tools, name, args):
    if name not in ALLOWED or name not in tools or len(json.dumps(args, allow_nan=False)) > 16384:
        raise ValueError("Unsupported browser tool or arguments")
    jsonschema.Draft202012Validator(tools[name].inputSchema).validate(args)
    if "url" in args:
        check_url(args["url"])
    if name == "browser_tabs":
        action = args["action"]
        if (("url" in args and action != "new") or ("index" in args and action not in {"select", "close"})
                or (action == "select" and "index" not in args)):
            raise ValueError("Invalid tab selection")
    if name == "browser_press_key" and not KEY.fullmatch(args["key"]):
        raise ValueError("Use navigation keys, one character, or Shift with one key")
    if name == "browser_fill_form":
        if not 1 <= len(args["fields"]) <= 32 or any(
                set(field) - {"element", "target", "name", "type", "value"} for field in args["fields"]):
            raise ValueError("Invalid fields")
    for key, (minimum, maximum) in {
        "index": (0, 255), "depth": (1, 64), "width": (200, 2560), "height": (200, 2560),
        "maxResults": (1, 100), "clickCount": (1, 3), "time": (0, 15),
        "deltaX": (-8192, 8192), "deltaY": (-8192, 8192),
        **{k: (0, 8192) for k in ("x", "y", "startX", "startY", "endX", "endY")},
    }.items():
        if key in args and (not minimum <= args[key] <= maximum
                            or (key != "time" and math.floor(args[key]) != args[key])):
            raise ValueError("Invalid dimensions or range")


def gateway(session, tools):
    server = Server("icarus-web")
    lock = asyncio.Lock()

    @server.list_tools()
    async def list_tools():
        return list(tools.values())

    @server.call_tool(validate_input=False)
    async def call_tool(name, arguments):
        try:
            validate(tools, name, arguments)
        except (TypeError, ValueError, RecursionError, jsonschema.ValidationError):
            raise ValueError("Unsupported browser arguments. Use public HTTPS domains, "
                             "approved controls and no filenames or scripts.") from None
        try:
            async with lock:
                result = await asyncio.wait_for(session.call_tool(name, arguments), timeout=45)
        except Exception:
            raise RuntimeError("Chrome request failed. Check the active tab before retrying.") from None
        if result.isError:
            raise RuntimeError("Chrome could not complete this action. Refresh the snapshot and verify the target.")
        return [item for item in result.content if item.type in ("text", "image")]

    return server


def parameters(directory, proxy_url, *, headless=False):
    if not re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]{0,4}", proxy_url):
        raise ValueError("Expected a local proxy")
    return StdioServerParameters(
        command="/opt/homebrew/bin/node",
        args=[str(CHROME), "--browser", "chrome", "--isolated", "--sandbox", "--ignore-roots",
              "--no-webmcp", "--block-service-workers", "--codegen", "none", "--caps", "vision",
              "--proxy-server", proxy_url, "--proxy-bypass", "<-loopback>",
              "--output-dir", directory, "--output-max-size", "33554432",
              "--redact-url-params", "access_token,id_token,refresh_token,token,code,auth,key,password,secret",
              *(["--headless"] if headless else [])],
        cwd=directory, env={"HOME": directory, "TMPDIR": directory,
                            "PATH": "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"})


@asynccontextmanager
async def isolated_chrome(*, headless=False):
    with TemporaryDirectory(prefix="icarus-web-") as directory, open("/dev/null", "w") as errors:
        async with proxy() as proxy_url:
            config = parameters(directory, proxy_url, headless=headless)
            async with stdio_client(config, errlog=errors) as streams, ClientSession(*streams) as session:
                await session.initialize()
                yield session


async def main():
    async with isolated_chrome() as session:
        tools = catalog((await session.list_tools()).tools)
        server = gateway(session, tools)
        async with stdio_server() as streams:
            await server.run(*streams, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
