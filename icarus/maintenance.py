"""Two fixed maintenance proposals shared by Terminal and the paired phone.

Parsing never grants authority. Only the interactive owner or the phone's
one-time approval handler may send a prepared spec to execute().
"""
import os
import re
import sys
import threading
import time

import cache_service
import download_trash


_PREFIX = (r"(?:(?:hey )?icarus,? )?(?:please )?"
           r"(?:(?:can|could|will|would) you (?:please )?)?")
_SUFFIX = r"(?:,? please)?[.?!]?"
_FLAGS = re.ASCII | re.IGNORECASE
_CLEAN = re.compile(_PREFIX + (
    r"(?:(?:free up|reclaim|clear up) (?:some )?(?:disk |storage )?space"
    r"(?: on (?:my|this|the) (?:mac|macbook|computer))?"
    r"|(?:prune|clean up) (?:(?:my|the|your) )?(?:local )?uv cache)"
) + _SUFFIX, _FLAGS)
_MOVE = re.compile(_PREFIX + r"move (.+?) from (?:my |the )?downloads(?: folder)? "
                   r"to (?:the )?trash" + _SUFFIX, _FLAGS)
_FIX = re.compile(_PREFIX + r"fix (?:it|that|this)" + _SUFFIX, _FLAGS)
_CHECK = threading.Lock()
_WAIT_SECONDS = 7
_TTL = 300
_WAITING = ("I couldn't check Downloads in time. Look for a folder access prompt on the Mac. "
            "I didn't move anything.")
_INVALID = "Ask me to prune the uv cache or move one exact filename from Downloads to Trash."
_STALE = "That file or folder changed since the preview. I didn't move anything. Ask for a new preview."
_CANCELLED = "Cancelled before starting. Nothing changed."
_UNCERTAIN = "I couldn't verify the result. Check on the Mac before retrying."


def parse(text, storage=False):
    """Match one direct request, preserving the exact spelling of a filename."""
    if type(text) is not str or len(text) > 300 or not text.isprintable():
        return None
    text = text.strip(" ")
    if _CLEAN.fullmatch(text) or (storage is True and _FIX.fullmatch(text)):
        return "uv_prune", ""
    match = _MOVE.fullmatch(text)
    if match:
        name = match.group(1)
        try:
            download_trash._filename(name)
        except ValueError:
            return None
        return "trash_one", name
    return None


def _download(name):
    # A macOS privacy prompt can suspend a folder open indefinitely. The only
    # work permitted here is a read. A late result cannot authorize a move.
    download_trash._filename(name)
    if not _CHECK.acquire(blocking=False):
        raise ValueError(_WAITING)
    result = []

    def inspect():
        try:
            result.append(download_trash.propose(name))
        except Exception:
            pass
        finally:
            _CHECK.release()

    try:
        job = threading.Thread(target=inspect, daemon=True)
        job.start()
    except RuntimeError:
        _CHECK.release()
        raise ValueError(_WAITING) from None
    job.join(_WAIT_SECONDS)
    if job.is_alive():
        raise ValueError(_WAITING)
    if not result:
        raise ValueError("I couldn't verify that exact file or an unused name in Trash. "
                         "Check Downloads and Trash in Finder.")
    spec, preview = result[0]
    if type(spec) is not dict or spec.get("name") != name:
        raise ValueError(_STALE)
    return spec, preview


def propose(kind, arg):
    """Read-only. The caller must bind this exact kind and spec to one preview."""
    if type(kind) is not str or type(arg) is not str:
        raise ValueError(_INVALID)
    if kind == "uv_prune" and arg == "":
        spec, preview = cache_service.propose()
    elif kind == "trash_one":
        spec, preview = _download(arg)
    else:
        raise ValueError(_INVALID)
    if (type(spec) is not dict or not spec or type(preview) is not str
            or not preview.isprintable() or not 1 <= len(preview) <= 350):
        raise ValueError("I couldn't prepare a clear preview. Nothing changed.")
    return spec, preview


def execute(kind, spec, cancelled):
    """Recheck the approved target. Never put a mutation in a detached worker."""
    if type(kind) is not str or type(spec) is not dict or not callable(cancelled):
        return _INVALID
    spec = spec.copy()
    try:
        if cancelled() is not False:
            return _CANCELLED
        if kind == "trash_one":
            try:
                expected, _ = propose(kind, spec.get("name"))
            except ValueError as exc:
                return str(exc)
            if expected != spec:
                return _STALE
            if cancelled() is not False:
                return _CANCELLED
            return download_trash.execute(spec, cancelled)
        if kind == "uv_prune":
            return cache_service.execute(spec, cancelled)
        return _INVALID
    except Exception:
        return _UNCERTAIN


def interactive(kind, arg, preview_only=False):
    """Confirm one local action on a human Terminal, outside any agent run."""
    if ("ICARUS_ACTIVE" in os.environ or not sys.stdin.isatty() or not sys.stdout.isatty()):
        print("Open Icarus directly in an interactive Terminal to review maintenance.")
        return 1
    try:
        spec, preview = propose(kind, arg)
    except ValueError as exc:
        print(str(exc))
        return 1
    print(preview)
    if preview_only:
        return 0
    deadline = time.monotonic() + _TTL
    try:
        answer = input("Type APPLY within five minutes or press Return to cancel. ")
    except (KeyboardInterrupt, EOFError):
        answer = ""
    if answer != "APPLY" or time.monotonic() >= deadline:
        print(_CANCELLED)
        return 1
    result = execute(kind, spec, lambda: False)
    print(result)
    return 0 if result.startswith(("Moved ", "uv finished pruning offline.")) else 1
