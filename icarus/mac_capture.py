"""Bounded macOS screenshots and conversion from image pixels to Quartz points."""

import io
import re
import secrets
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import AppKit
import Quartz as Q
from PIL import Image

_MAX_PIXELS = 48_000_000
_TTL = 120
_lock = threading.Lock()


@dataclass(frozen=True)
class _Rect:
    x: int
    y: int
    width: int
    height: int

    def contains(self, x, y):
        return self.x <= x < self.x + self.width and self.y <= y < self.y + self.height

    def fits(self, outer):
        return (outer.contains(self.x, self.y) and
                outer.contains(self.x + self.width - 1, self.y + self.height - 1))


@dataclass(frozen=True)
class _Window:
    window_id: int
    pid: int
    layer: int
    rect: _Rect


@dataclass(frozen=True)
class _Mapping:
    capture_id: str
    created: float
    layout: dict
    rect: _Rect
    image_width: int
    image_height: int
    window: _Window | None


# Keep geometry only. A new capture invalidates the previous coordinate system.
_latest: _Mapping | None = None


def _layout():
    error, ids, count = Q.CGGetActiveDisplayList(64, None, None)
    if error or not count:
        raise RuntimeError("No active display")
    layout = {}
    for display_id in ids[:count]:
        b = Q.CGDisplayBounds(display_id)
        rect = _Rect(int(b.origin.x), int(b.origin.y), int(b.size.width), int(b.size.height))
        if rect.width > 0 and rect.height > 0:
            layout[int(display_id)] = rect
    if not layout:
        raise RuntimeError("Cannot determine active display bounds")
    return layout


def displays() -> list[dict]:
    """List display IDs and bounds in global logical points, top left origin."""
    main = Q.CGMainDisplayID()
    return [dict(display_id=i, main=i == main, **vars(r)) for i, r in _layout().items()]


def _visible():
    # Quartz returns windows front to back. Keep overlays for hit testing, but
    # never return window names, text, or nonstandard windows to the caller.
    flags = Q.kCGWindowListOptionOnScreenOnly | Q.kCGWindowListExcludeDesktopElements
    for row in Q.CGWindowListCopyWindowInfo(flags, Q.kCGNullWindowID) or ():
        if row.get(Q.kCGWindowAlpha, 1) <= 0:
            continue
        bounds = row[Q.kCGWindowBounds]
        rect = _Rect(*(int(bounds[k]) for k in ("X", "Y", "Width", "Height")))
        if rect.width > 0 and rect.height > 0:
            yield _Window(int(row[Q.kCGWindowNumber]), int(row[Q.kCGWindowOwnerPID]),
                          int(row[Q.kCGWindowLayer]), rect)


def _pids(bundle_id):
    if (not isinstance(bundle_id, str) or len(bundle_id) > 255 or
            not re.fullmatch(r"[\w-]+(?:\.[\w-]+)+", bundle_id, re.ASCII)):
        raise ValueError("Expected an app bundle ID")
    apps = AppKit.NSRunningApplication.runningApplicationsWithBundleIdentifier_(bundle_id)
    return {int(app.processIdentifier()) for app in apps}


def windows(bundle_id: str) -> list[dict]:
    """List onscreen standard windows of an app in front-to-back order."""
    pids = _pids(bundle_id)
    return [dict(window_id=w.window_id, pid=w.pid, **vars(w.rect))
            for w in _visible() if w.layer == 0 and w.pid in pids]


def _window(window_id):
    for w in _visible():
        if w.window_id == window_id and w.layer == 0:
            return w
    raise ValueError("No visible standard window with that ID. Refresh the window list")


def _read(options, rect, max_edge):
    with tempfile.TemporaryDirectory(prefix="icarus-capture-") as tmp:
        path = Path(tmp) / "capture.png"
        try:
            subprocess.run(["/usr/sbin/screencapture", "-x", "-t", "png", *options, str(path)],
                           check=True, timeout=30, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise RuntimeError("Screen capture timed out. Check focus before retrying.") from None
        except (subprocess.CalledProcessError, OSError):
            raise RuntimeError("Screen capture failed. Check the window and recording permission.") from None
        with Image.open(path, formats=["PNG"]) as raw:
            if raw.width * raw.height > _MAX_PIXELS:
                raise ValueError("Capture too large. Use a smaller region")
            # Reject a clipped image, window shadow or wrong monitor instead
            # of assigning its pixels to an unrelated area of the desktop.
            if abs(raw.width * rect.height - raw.height * rect.width) > rect.width + rect.height:
                raise RuntimeError("Capture geometry mismatch. Use a smaller visible region")
            raw.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
            frame = raw.convert("RGB")
            frame.info.clear()
    buf = io.BytesIO()
    frame.save(buf, "PNG", compress_level=3)
    return frame.width, frame.height, buf.getvalue()


def capture(display_id: int | None = None, window_id: int | None = None,
            region: list[int] | None = None, max_edge: int = 1280) -> tuple[dict, bytes]:
    """Capture one display, one window or [x,y,width,height] in global points. Return metadata and PNG."""
    global _latest
    if sum(v is not None for v in (display_id, window_id, region)) > 1:
        raise ValueError("Choose one of display_id, window_id or region")
    if any(type(v) is not int or not 0 < v < 2**32 for v in (display_id, window_id)
           if v is not None):
        raise ValueError("Expected a positive display or window ID")
    if type(max_edge) is not int or not 320 <= max_edge <= 2048:
        raise ValueError("Choose max_edge from 320 through 2048")
    if not Q.CGPreflightScreenCaptureAccess():
        raise PermissionError("Grant the launching app Screen Recording in System Settings")
    with _lock:
        _latest = None
        layout = _layout()
        window = None
        if window_id is not None:
            window = _window(window_id)
            rect = window.rect
            options = ["-o", "-a", f"-l{window_id}"]
        else:
            if region is not None:
                if (not isinstance(region, list) or len(region) != 4 or
                        any(type(n) is not int for n in region) or min(region[2:]) <= 0):
                    raise ValueError("Expected [x, y, positive width, positive height] in global points")
                rect = _Rect(*region)
                display_id = next((i for i, d in layout.items() if rect.fits(d)), None)
                if display_id is None:
                    raise ValueError("Region must fit inside one active display")
            else:
                if display_id is None:
                    display_id = int(Q.CGMainDisplayID())
                if display_id not in layout:
                    raise ValueError("Unknown display ID")
                rect = layout[display_id]
            # Do not rely on screencapture's display ordinal matching Quartz.
            options = [f"-R{rect.x},{rect.y},{rect.width},{rect.height}"]
        if rect.width * rect.height > _MAX_PIXELS:
            raise ValueError("Capture too large. Use a smaller region")
        width, height, png = _read(options, rect, max_edge)
        if _layout() != layout or (window and _window(window_id) != window):
            raise RuntimeError("Display or window changed during capture. Retake the screenshot")
        token = secrets.token_hex(6)
        _latest = _Mapping(token, time.monotonic(), layout, rect, width, height, window)
        meta = dict(capture_id=token, image_width=width, image_height=height,
                    expires_in_seconds=_TTL, **vars(rect))
        if window:
            meta.update(window_id=window.window_id, pid=window.pid)
        else:
            meta.update(display_id=display_id)
        return meta, png


def point(capture_id: str, x: int, y: int, target: str | None = None) -> tuple[int, int]:
    """Map an image pixel to a visible global point. Refuse expired or covered targets."""
    with _lock:
        m = _latest
        if (not m or capture_id != m.capture_id or time.monotonic() - m.created >= _TTL
                or _layout() != m.layout):
            raise RuntimeError("Stale screenshot. Retake the screenshot before input")
        if (type(x) is not int or type(y) is not int or
                not (0 <= x < m.image_width and 0 <= y < m.image_height)):
            raise ValueError(f"Coordinates outside {m.image_width} by {m.image_height} image")
        # Pixel centers and floor division keep negative display origins exact.
        px = m.rect.x + (2 * x + 1) * m.rect.width // (2 * m.image_width)
        py = m.rect.y + (2 * y + 1) * m.rect.height // (2 * m.image_height)
        if not any(r.contains(px, py) for r in m.layout.values()):
            raise RuntimeError("Point is offscreen")
        if m.window or target is not None:
            hit = next((w for w in _visible() if w.rect.contains(px, py)), None)
            if (not hit or (m.window and hit != m.window) or
                    (target is not None and hit.pid not in _pids(target))):
                raise RuntimeError("Window moved, changed or is covered. Check focus and capture again")
        return px, py
