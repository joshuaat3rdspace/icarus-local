"""Small, single-use macOS accessibility snapshots. No browser profile or debugger."""
from collections import deque
from dataclasses import dataclass
import re
import secrets
import time
from urllib.parse import urlsplit

import ApplicationServices as AX
import AppKit

EDITABLE = {"AXTextField", "AXTextArea", "AXComboBox", "AXSearchField", "AXSecureTextField"}
BLOCKED = {"com.apple.keychainaccess", "com.apple.passwords", "com.apple.systempreferences",
           "com.apple.securityagent", "com.apple.terminal", "com.googlecode.iterm2",
           "com.apple.scripteditor2", "com.apple.automator", "com.1password.1password",
           "com.bitwarden.desktop", "com.apple.localAuthentication.uiagent".lower()}
CHROME = "com.google.Chrome"
ACTIONS = {"press": "AXPress", "menu": "AXShowMenu", "increment": "AXIncrement",
           "decrement": "AXDecrement", "reveal": "AXScrollToVisible", "raise": "AXRaise"}
PRIVATE = re.compile(r"(?i)\b(?:password|passcode|passphrase|pin|recovery code|one.time code|"
                     r"verification code|secret|api.key|private.key|access.token|security code|cvv|cvc)\b")
URL = re.compile(r"(?i)\b(?:https?|file|chrome|data|javascript|blob):[^\s]+")
TOKEN = re.compile(r"(?i)\b(?:bearer\s+\S+|[\w.+/=-]{32,}|(?:token|session|cookie|auth|code|key)\s*[=:]\s*\S+)")
_last = None


def allowed(target):
    if (not isinstance(target, str) or len(target) > 255 or
            not re.fullmatch(r"[\w-]+(?:\.[\w-]+)+", target, re.ASCII)):
        raise ValueError("Expected an app bundle ID")
    if target.lower() in BLOCKED:
        raise PermissionError("Use that application manually")


def _get(node, name):
    error, value = AX.AXUIElementCopyAttributeValue(node, name, None)
    return None if error else value


def _name(value):
    return value if isinstance(value, str) else ""


def _origin(value):
    try:
        url = urlsplit(value)
        if url.scheme in {"http", "https"} and url.hostname:
            host = url.hostname.encode("idna").decode("ascii")
            if re.fullmatch(r"[a-zA-Z0-9.-]+", host):
                return f"{url.scheme}://{host}" + (f":{url.port}" if url.port else "")
    except (UnicodeError, ValueError):
        pass
    return "[local or restricted URL]"


def _safe(text):
    text = " ".join("".join(c if c.isprintable() else " " for c in text[:2048]).split())
    return TOKEN.sub("[hidden]", URL.sub(lambda m: _origin(m.group(0)), text))[:180]


def _identity(node):
    role = _name(_get(node, "AXRole"))
    sub = _name(_get(node, "AXSubrole"))
    if "Secure" in sub or "Secure" in role or _get(node, "AXProtectedContent"):
        return role, "protected", True
    title = _name(_get(node, "AXTitle"))
    description = _name(_get(node, "AXDescription"))
    if PRIVATE.search(title) or PRIVATE.search(description):
        return role, "protected", True
    label = title or description
    # Never request text-field or combo-box values, including ordinary form fields.
    if role in {"AXStaticText", "AXHeading"} and not label:
        label = _name(_get(node, "AXValue"))
    if PRIVATE.search(label):
        return role, "protected", True
    return role, label, False


def _children(node, maximum=256):
    code, values = AX.AXUIElementCopyAttributeValues(node, "AXChildren", 0, maximum, None)
    return [] if code else list(values or ())


def _session(target):
    allowed(target)
    if not AX.AXIsProcessTrusted():
        raise PermissionError("Accessibility permission required for the launching application")
    front = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
    if not front or front.bundleIdentifier() != target:
        raise RuntimeError("Wrong foreground application. Check mac_status")
    pid = int(front.processIdentifier())
    app = AX.AXUIElementCreateApplication(pid)
    AX.AXUIElementSetMessagingTimeout(app, 0.6)
    win = _get(app, "AXFocusedWindow")
    if win is None:
        raise RuntimeError("No accessible focused window")
    return app, win, (pid, win, _get(win, "AXTitle"), _get(win, "AXDocument"))


def _actions(node):
    code, names = AX.AXUIElementCopyActionNames(node, None)
    available = [name for name, value in ACTIONS.items() if not code and value in (names or [])]
    code, can_focus = AX.AXUIElementIsAttributeSettable(node, "AXFocused", None)
    if not code and can_focus:
        available.append("focus")
    return available


@dataclass
class _View:
    token: str
    target: str
    context: tuple
    created: float
    elements: dict


def snapshot(target, scope="window", contains="", offset=0, limit=60):
    global _last
    _last = None
    if scope not in {"window", "page", "tabs", "focused", "menu"}:
        raise ValueError("Invalid snapshot scope")
    if not (0 <= offset <= 2000 and 1 <= limit <= 100 and len(contains) <= 100):
        raise ValueError("Use offset 0..2000, limit 1..100 and up to 100 search characters")
    app, window, context = _session(target)
    root = {"menu": "AXMenuBar", "focused": "AXFocusedUIElement"}.get(scope)
    start = _get(app, root) if root else window
    if start is None:
        raise RuntimeError("Requested UI is unavailable")
    deadline = time.monotonic() + 6
    todo = deque([(start, None, 0)])
    matches = visited = 0
    rows, refs = [], {}
    query = contains.casefold()
    truncated = False
    while todo and visited < 2200 and time.monotonic() < deadline:
        node, page, depth = todo.popleft()
        visited += 1
        role, label, protected = _identity(node)
        if role == "AXWebArea":
            if scope == "tabs":
                continue
            page = node
        tab = role in {"AXRadioButton", "AXTab"} or _get(node, "AXSubrole") == "AXTabButton"
        if depth < 40 and not protected:
            children = _children(node)
            truncated |= len(children) == 256
            todo.extend((child, page, depth + 1) for child in children)
        if (not role or (scope == "page" and page is None) or
                (scope == "tabs" and not tab) or
                (not label and role in {"AXGroup", "AXUnknown", "AXSplitGroup", "AXScrollArea"}
                 and scope != "focused")):
            continue
        clean = _safe(label)
        if query and query not in (role + " " + clean).casefold():
            continue
        matches += 1
        if matches <= offset:
            continue
        if len(rows) >= limit:
            truncated = True
            break
        index = len(rows) + 1
        row = dict(index=index, role=role, label=clean)
        if not protected:
            if _get(node, "AXFocused"):
                row["focused"] = True
            if tab or role == "AXCheckBox":
                row["selected"] = bool(_get(node, "AXValue"))
            if _get(node, "AXEnabled") is not None and not _get(node, "AXEnabled"):
                row["disabled"] = True
            else:
                actions = _actions(node)
                if actions:
                    row["actions"] = actions
                    refs[index] = (node, role, label, page, _get(page, "AXURL") if page is not None else None)
            if role in ("AXWebArea", "AXLink"):
                url = _get(node, "AXURL")
                if url:
                    row["origin"] = _origin(str(url))
        rows.append(row)
    if _session(target)[2] != context:
        raise RuntimeError("Window changed during inspection. Repeat mac_snapshot")
    _last = _View(secrets.token_hex(6), target, context, time.monotonic(), refs)
    return dict(snapshot_id=_last.token, target=target, scope=scope, elements=rows,
                truncated=bool(truncated or todo), next_offset=offset + len(rows) if rows else None)


def act(target, snapshot_id, index, action):
    global _last
    view, _last = _last, None
    if (not view or view.target != target or snapshot_id != view.token or
            time.monotonic() - view.created > 120 or index not in view.elements):
        raise RuntimeError("Stale or unavailable control. Repeat mac_snapshot")
    app, win, context = _session(target)
    node, role, label, page, url = view.elements[index]
    if (context != view.context or _identity(node) != (role, label, False) or
            (page is not None and _get(page, "AXURL") != url) or
            (own := _get(node, "AXWindow")) is not None and own != win):
        raise RuntimeError("Window, page or control changed. Repeat mac_snapshot")
    if action not in _actions(node) or _get(node, "AXEnabled") == False:
        raise ValueError("Action unavailable for this control")
    if action == "focus":
        error = AX.AXUIElementSetAttributeValue(node, "AXFocused", True)
    else:
        error = AX.AXUIElementPerformAction(node, ACTIONS[action])
    if error:
        raise RuntimeError("Application did not confirm action. Inspect state before retrying")
    return "Action requested. Verify with a fresh mac_snapshot before further input."


def check_field(target):
    app, _, context = _session(target)
    node = _get(app, "AXFocusedUIElement")
    if node is None:
        raise PermissionError("Unknown or protected input. Use this control manually")
    # A browser can expose a focused child inside a protected text control.
    # Ordinary web areas and documents still support navigation shortcuts.
    current = node
    for _ in range(40):
        role, _, protected = _identity(current)
        if protected or not role or (current == node and role == "AXUnknown"):
            raise PermissionError("Unknown or protected input. Use this control manually")
        if role in {"AXWindow", "AXApplication"}:
            break
        current = _get(current, "AXParent")
        if current is None:
            break
    else:
        raise PermissionError("Unable to verify input hierarchy. Use this control manually")
    return context, node
