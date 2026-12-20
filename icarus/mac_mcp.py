"""Supervised local macOS tools for Icarus. The host approves each tool call."""

import ctypes
import io
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Literal

import AppKit
import Quartz as Q
from mcp.server.fastmcp import FastMCP, Image
from PIL import Image as PIL

mcp = FastMCP("icarus-mac", log_level="ERROR")
_trusted = ctypes.CDLL(
    "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices"
).AXIsProcessTrusted
_trusted.restype = ctypes.c_bool
_trusted.argtypes = []


def _display():
    bounds = Q.CGDisplayBounds(Q.CGMainDisplayID())
    w, h = int(bounds.size.width), int(bounds.size.height)
    if min(w, h) < 1:
        raise RuntimeError("No active main display")
    scale = min(1.0, 1280 / max(w, h))
    return w, h, max(1, round(w * scale)), max(1, round(h * scale))


def _point(x, y):
    w, h, sw, sh = _display()
    if not (0 <= x < sw and 0 <= y < sh):
        raise ValueError(f"Coordinates outside {sw} by {sh} screenshot")
    return int((x + 0.5) * w / sw), int((y + 0.5) * h / sh)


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
    if len(bundle_id) > 255 or not re.fullmatch(r"[a-zA-Z0-9][\w-]*(?:\.[\w-]+)+", bundle_id, re.ASCII):
        raise ValueError("Expected an app bundle ID")
    subprocess.run(["/usr/bin/open", "-b", bundle_id], check=True, timeout=10,
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return "Activation requested. Check mac_status for focus."


@mcp.tool()
def mac_screenshot() -> Image:
    """Capture the main display. Use returned image pixels from top left with mac_pointer and mac_scroll."""
    if not Q.CGPreflightScreenCaptureAccess():
        raise PermissionError("Grant the launching app Screen Recording in System Settings")
    _, _, sw, sh = _display()
    # Use the system capture utility because CGDisplayCreateImage is unavailable on newer SDKs.
    with tempfile.TemporaryDirectory(prefix="icarus-capture-") as tmp:
        path = Path(tmp) / "main.png"
        subprocess.run(["/usr/sbin/screencapture", "-x", "-m", "-t", "png", str(path)],
                       check=True, timeout=10, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with PIL.open(path) as raw:
            frame = raw.convert("RGB").resize((sw, sh), PIL.Resampling.LANCZOS)
    buf = io.BytesIO()
    frame.save(buf, "JPEG", quality=88, subsampling=0)
    return Image(data=buf.getvalue(), format="jpeg")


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
                x: int, y: int, end_x: int | None = None, end_y: int | None = None) -> str:
    """Use the frontmost bundle ID from mac_status and main screenshot pixels. Only drag needs an end."""
    point = _point(x, y)
    if action == "drag":
        if end_x is None or end_y is None:
            raise ValueError("Drag needs end_x and end_y")
        end = _point(end_x, end_y)
    elif end_x is not None or end_y is not None:
        raise ValueError("Only drag takes an endpoint")
    _check_input(target)
    _mouse(Q.kCGEventMouseMoved, point)
    if action == "move":
        return "Pointer moved"
    right = action == "right_click"
    button = Q.kCGMouseButtonRight if right else Q.kCGMouseButtonLeft
    down = Q.kCGEventRightMouseDown if right else Q.kCGEventLeftMouseDown
    up = Q.kCGEventRightMouseUp if right else Q.kCGEventLeftMouseUp
    for count in range(1, 3 if action == "double_click" else 2):
        _check_input(target)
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
def mac_scroll(target: str, x: int, y: int, lines: int) -> str:
    """Use the frontmost bundle ID from mac_status and main screenshot pixels. Positive lines scroll down, negative up. Maximum 30."""
    if not 1 <= abs(lines) <= 30:
        raise ValueError("Choose between 1 and 30 lines in either direction")
    point = _point(x, y)
    _check_input(target)
    _mouse(Q.kCGEventMouseMoved, point)
    time.sleep(0.05)
    _check_input(target)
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
    _key(_KEYS[name], sum(_MODS[m] for m in mods))
    return "Key sent"


@mcp.tool()
def mac_type(target: str, text: str) -> str:
    """Type one printable line, up to 1024 characters, into the frontmost bundle ID. No clipboard. Never pass secrets."""
    if not 1 <= len(text) <= 1024 or not text.isprintable():
        raise ValueError("Expected a single printable line of 1 to 1024 characters")
    # Eight code points fit in 16 UTF-16 units even if all are astral.
    for start in range(0, len(text), 8):
        _check_input(target)
        _key(0, text=text[start:start + 8])
        time.sleep(0.01)
    return "Text input sent"


if __name__ == "__main__":
    mcp.run(transport="stdio")
