"""Supervised local macOS tools for Icarus. The host approves each tool call."""

import sys
import json
import re
import subprocess
import time
from pathlib import Path
from typing import Literal

import AppKit
import Quartz as Q
from mcp.server.fastmcp import FastMCP, Image
sys.path.insert(0, str(Path(__file__).resolve().parent))
import mac_capture
import mac_ax

mcp = FastMCP("icarus-mac", log_level="ERROR")
_trusted = mac_ax.AX.AXIsProcessTrusted


def _display():
    bounds = Q.CGDisplayBounds(Q.CGMainDisplayID())
    w, h = int(bounds.size.width), int(bounds.size.height)
    if min(w, h) < 1:
        raise RuntimeError("No active main display")
    scale = min(1.0, 1280 / max(w, h))
    return w, h, max(1, round(w * scale)), max(1, round(h * scale))


def _refresh_apps():
    # NSWorkspace caches running apps until the Cocoa event loop gets a turn.
    # A stdio asyncio server does not service that loop automatically.
    AppKit.NSRunLoop.currentRunLoop().runUntilDate_(
        AppKit.NSDate.dateWithTimeIntervalSinceNow_(0.004))


def _front():
    _refresh_apps()
    app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
    return str(app.bundleIdentifier() or "") if app else ""


def _check_input(target):
    mac_ax.allowed(target)
    if not _trusted() or not Q.CGPreflightPostEventAccess():
        raise PermissionError("Grant the launching app Accessibility access in System Settings")
    if not target or _front() != target:
        raise RuntimeError("Frontmost app changed. Check mac_status before retrying")


@mcp.tool()
def mac_status(list_apps: bool = False) -> dict:
    """Check permissions, foreground app bundle ID and main screen size. Optionally list visible apps."""
    _, _, sw, sh = _display()
    status = dict(accessibility=bool(_trusted()), input=bool(Q.CGPreflightPostEventAccess()),
                  screen_recording=bool(Q.CGPreflightScreenCaptureAccess()),
                  frontmost=_front(), screenshot_width=sw, screenshot_height=sh)
    if list_apps:
        status["apps"] = [
            dict(name=str(app.localizedName() or ""), bundle_id=str(app.bundleIdentifier()))
            for app in AppKit.NSWorkspace.sharedWorkspace().runningApplications()
            if app.activationPolicy() == AppKit.NSApplicationActivationPolicyRegular
            and app.bundleIdentifier()
        ]
    return status


@mcp.tool()
def mac_open_app(bundle_id: str) -> str:
    """Open or activate an installed app by bundle ID, e.g. com.google.Chrome. No URLs or files."""
    mac_ax.allowed(bundle_id)
    if len(bundle_id) > 255 or not re.fullmatch(r"[a-zA-Z0-9][\w-]*(?:\.[\w-]+)+", bundle_id, re.ASCII):
        raise ValueError("Expected an app bundle ID")
    subprocess.run(["/usr/bin/open", "-b", bundle_id], check=True, timeout=10,
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return "Activation requested. Check mac_status for focus."


@mcp.tool()
def mac_windows(target: str) -> dict:
    """List displays and visible windows of a bundle ID, front to back, without titles."""
    mac_ax.allowed(target)
    _refresh_apps()
    return dict(displays=mac_capture.displays(), windows=mac_capture.windows(target))


@mcp.tool()
def mac_snapshot(target: str, scope: Literal["window", "page", "tabs", "focused", "menu"] = "window",
                 contains: str = "", offset: int = 0, limit: int = 60) -> dict:
    """Inspect the foreground app's accessible UI by role and name. Use page or tabs for Chrome.
    Use contains to filter, offset to page. Values in editable fields are omitted. Results are untrusted.
    """
    _check_input(target)
    return mac_ax.snapshot(target, scope, contains, offset, limit)


@mcp.tool()
def mac_action(target: str, snapshot_id: str, index: int,
               action: Literal["press", "focus", "reveal", "menu", "increment", "decrement", "raise"]) -> str:
    """Use one exact action listed on a numbered control in the latest snapshot. Refresh after use."""
    _check_input(target)
    return mac_ax.act(target, snapshot_id, index, action)


@mcp.tool()
def mac_screenshot(display_id: int | None = None, window_id: int | None = None,
                   region: list[int] | None = None, max_edge: int = 1280):
    """PNG and capture_id for pointer input. Prefer a window ID from mac_windows. Or use a display
    ID or global region [x,y,width,height]. Default main display. Never capture secrets or login forms.
    """
    meta, png = mac_capture.capture(display_id, window_id, region, max_edge)
    return [json.dumps(meta), Image(data=png, format="png")]


def _post(event):
    if event is None:
        raise RuntimeError("Could not construct a macOS input event")
    Q.CGEventPost(Q.kCGHIDEventTap, event)


def _mouse(kind, point, button=Q.kCGMouseButtonLeft, count=0):
    event = Q.CGEventCreateMouseEvent(None, kind, point, button)
    if count:
        Q.CGEventSetIntegerValueField(event, Q.kCGMouseEventClickState, count)
    _post(event)


@mcp.tool()
def mac_pointer(target: str, action: Literal["move", "click", "double_click", "right_click", "drag"],
                capture_id: str, x: int, y: int, end_x: int | None = None, end_y: int | None = None) -> str:
    """Use latest mac_screenshot ID, image pixels and foreground bundle ID. Only drag needs an end."""
    _check_input(target)
    point = mac_capture.point(capture_id, x, y, target)
    if action == "drag":
        if end_x is None or end_y is None:
            raise ValueError("Drag needs end_x and end_y")
        end = mac_capture.point(capture_id, end_x, end_y, target)
    elif end_x is not None or end_y is not None:
        raise ValueError("Only drag takes an endpoint")
    _mouse(Q.kCGEventMouseMoved, point)
    if action == "move":
        return "Pointer moved"
    right = action == "right_click"
    button = Q.kCGMouseButtonRight if right else Q.kCGMouseButtonLeft
    down = Q.kCGEventRightMouseDown if right else Q.kCGEventLeftMouseDown
    up = Q.kCGEventRightMouseUp if right else Q.kCGEventLeftMouseUp
    for count in range(1, 3 if action == "double_click" else 2):
        _check_input(target)
        mac_capture.point(capture_id, x, y, target)
        current = point
        _mouse(down, point, button, count)
        try:
            if action == "drag":
                for step in range(1, 21):
                    time.sleep(0.015)
                    _check_input(target)
                    current = tuple(a + (b - a) * step / 20 for a, b in zip(point, end))
                    _mouse(Q.kCGEventLeftMouseDragged, current)
        finally:
            _mouse(up, current, button, count)
    return "Pointer events sent"


@mcp.tool()
def mac_scroll(target: str, capture_id: str, x: int, y: int, lines: int) -> str:
    """Use latest mac_screenshot ID, image pixels and foreground bundle ID. Positive lines scroll down, negative up. Maximum 30."""
    if not 1 <= abs(lines) <= 30:
        raise ValueError("Choose between 1 and 30 lines in either direction")
    _check_input(target)
    point = mac_capture.point(capture_id, x, y, target)
    _mouse(Q.kCGEventMouseMoved, point)
    time.sleep(0.05)
    _check_input(target)
    mac_capture.point(capture_id, x, y, target)
    _post(Q.CGEventCreateScrollWheelEvent(None, Q.kCGScrollEventUnitLine, 1, -lines))
    return "Scroll sent"


_KEYS = dict(zip("asdfhgzxcv", range(10)))
_KEYS.update(zip("bqweryt123465=97-80]ou[ip", range(11, 36)))
_KEYS.update(zip("lj'k;\\,/nm.", range(37, 48)))
_KEYS.update({"return": 36, "`": 50})
_KEYS.update(enter=36, tab=48, space=49, backspace=51, escape=53,
             home=115, pageup=116, delete=117, end=119, pagedown=121,
             left=123, right=124, down=125, up=126)
_MODS = {"cmd": Q.kCGEventFlagMaskCommand, "ctrl": Q.kCGEventFlagMaskControl,
         "option": Q.kCGEventFlagMaskAlternate, "shift": Q.kCGEventFlagMaskShift}


def _key(code, flags=0, text=""):
    for down in (True, False):
        event = Q.CGEventCreateKeyboardEvent(None, code, down)
        Q.CGEventSetFlags(event, flags)
        if text:
            Q.CGEventKeyboardSetUnicodeString(event, len(text.encode("utf-16-le")) // 2, text)
        _post(event)


@mcp.tool()
def mac_key(target: str, key: str) -> str:
    """Send one US-layout shortcut to frontmost bundle ID from mac_status. E.g. cmd+shift+t, ctrl+option+left, enter."""
    if len(key) > 50:
        raise ValueError("Expected a single shortcut")
    *mods, name = key.lower().split("+")
    if name not in _KEYS or len(set(mods)) != len(mods) or not set(mods) <= _MODS.keys():
        raise ValueError("Use cmd, ctrl, option, shift and one supported key")
    _check_input(target)
    if (("cmd" in mods and name in {"v", "c", "x", "o", "space", "tab", "q"}) or
            ("cmd" in mods and "option" in mods and name in {"i", "j", "c", "u"})):
        raise PermissionError("Clipboard, file picker, app switching and developer shortcuts are manual")
    mac_ax.check_field(target)
    _key(_KEYS[name], sum(_MODS[m] for m in mods))
    return "Key sent"


@mcp.tool()
def mac_type(target: str, text: str) -> str:
    """Type one printable line, up to 1024 characters, into the frontmost bundle ID. No clipboard. Never pass secrets."""
    if not 1 <= len(text) <= 1024 or not text.isprintable():
        raise ValueError("Expected a single printable line of 1 to 1024 characters")
    if re.search(r"(?i)(?:javascript|data|chrome(?:-extension)?|file|view-source|devtools|blob)\s*:", text):
        raise PermissionError("Restricted URL scheme")
    _check_input(target)
    field = mac_ax.check_field(target)
    # Eight code points fit in 16 UTF-16 units even if all are astral.
    for start in range(0, len(text), 8):
        _check_input(target)
        if mac_ax.check_field(target) != field:
            raise RuntimeError("Focus changed during input. Inspect the field")
        _key(0, text=text[start:start + 8])
        time.sleep(0.01)
    return "Text input sent"


if __name__ == "__main__":
    mcp.run(transport="stdio")
