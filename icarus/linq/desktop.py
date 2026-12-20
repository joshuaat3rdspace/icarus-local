"""A fixed set of Mac actions. The caller verifies and consumes an owner approval.

The browser sees only an inert local document, never the requested URL. There
is no navigation in a signed-in profile, UI input, screen capture or model.
"""
import asyncio
import html
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading

import research


_APPS = {
    "Chrome": ("/Applications/Google Chrome.app", "com.google.Chrome"),
    "Calculator": ("/System/Applications/Calculator.app", "com.apple.calculator"),
    "Clock": ("/System/Applications/Clock.app", "com.apple.clock"),
    "Dictionary": ("/System/Applications/Dictionary.app", "com.apple.Dictionary"),
}
_NAMES = {name.lower():name for name in _APPS}
_NAMES["google chrome"] = "Chrome"
_PAGE = re.compile(
    r"(?:(?:open )?(?:google )?chrome (?:(?:at|to) )?(https://\S+)"
    r"|open (https://\S+) in (?:google )?chrome)",re.I|re.ASCII)
_DENY_PATH = re.compile(
    r"(?:^|[/._+-])(?:accept|action|admin|api|authorize|auth|billing|callback|cart|checkout|"
    r"delete|download|edit|export|hook|import|invite|join|keys|logout|login|oauth2?|optout|"
    r"payment|private|profile|redirect|reset|settings|sign[inout]+|sso|submit|token|"
    r"unsubscribe|verify|webhook|write)(?:$|[/._+-])",re.I)
_BLOCKED = "I couldn't verify that desktop action. Nothing was opened."
_FAILED = "The Mac could not confirm opening the app. Check it locally before trying again."
_CANCELLED = "Desktop request cancelled."


def propose(task: str) -> dict | None:
    """Produce a canonical authorization record without any network or OS actions."""
    if type(task) is not str or not task.isascii() or not task.isprintable() or len(task)>300:
        return None
    task = task.strip()
    match = re.fullmatch(r"(?:open|launch|activate) ([a-z ]+)",task,re.I|re.ASCII)
    if match and (name := _NAMES.get(match[1].lower())):
        detail = " Chrome may restore existing windows." if name=="Chrome" else ""
        return dict(app=name,url="",preview=f"Open or activate {name} on the Mac."+detail)
    match = _PAGE.fullmatch(task)
    if not match:
        return None
    url = match[1] or match[2]
    try:
        host,path = research._target(url)
    except ValueError:
        return None
    if _DENY_PATH.search(host) or _DENY_PATH.search(path) or not re.fullmatch(
            r"/(?:[A-Za-z0-9_()+~-]+/)*(?:[A-Za-z0-9_()+~-]+(?:\.html?)?)?",path):
        return None
    # Break auto-link recognition. The messaging client must not prefetch the
    # destination when displaying the approval request.
    display = url.replace("https://","https[:]//").replace(".","[.]")
    preview = ("Fetch one public HTTPS page and show its inert text in Chrome on the Mac. "
               "Chrome may restore windows. "+display)
    if len(preview)>350:
        return None
    return dict(app="Chrome",url=url,preview=preview)


def _run(command):
    return subprocess.run(command,env={"HOME":str(Path.home()),"PATH":"/usr/bin:/bin","LANG":"en_US.UTF-8"},
                          cwd="/",stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL,close_fds=True,shell=False,
                          check=False,timeout=15).returncode==0


def _trusted(name):
    path,identifier = _APPS[name]
    app = Path(path)
    if not app.is_dir() or app.resolve()!=app:
        return False
    rule = ('anchor apple generic and certificate leaf[subject.OU] = "EQHXZ8M8AV"'
            if name=="Chrome" else "anchor apple")
    return _run(["/usr/bin/codesign","--verify","--strict","-R",
                 f'=identifier "{identifier}" and {rule}',path])


def _document(url):
    host,path = research._target(url)
    loop = asyncio.new_event_loop()
    try:
        mime,body = loop.run_until_complete(research._fetch(host,path))
    finally:
        loop.close()
    if mime==b"text/html":
        body=research._html(body)
    lines = [" ".join("".join(ch if ch.isprintable() else " " for ch in row).split())
             for row in body[:90000].splitlines()]
    visible = "\n".join(row for row in lines if row)[:40000]
    if not visible:
        raise ValueError("Empty article")
    return ('<!doctype html><meta charset="utf-8">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
            'base-uri \'none\'; form-action \'none\'">'
            '<meta name="referrer" content="no-referrer"><title>Icarus text preview</title>'
            '<h1>Icarus text preview</h1><p>Untrusted public excerpt from '
            +html.escape(host)+'. The site cannot run scripts here. Text may be incomplete.</p><hr><p>'
            +html.escape(visible).replace("\n","<br>")+'</p>')


def _open_preview(path,document,cancelled):
    # The OS and Chrome see only a neutral filename. The temporary directory
    # stays private and is removed after the browser has had time to open it.
    folder = tempfile.TemporaryDirectory(dir="/private/tmp",prefix="icarus-preview-")
    handed_off = False
    try:
        page = Path(folder.name)/"preview.html"
        with page.open("x",encoding="utf-8") as out:
            os.fchmod(out.fileno(),0o600)
            out.write(document)
        if cancelled():
            return _CANCELLED
        if not _run(["/usr/bin/open","-a",path,str(page)]):
            return _FAILED
        cleanup = threading.Timer(45,folder.cleanup)
        cleanup.daemon = True
        cleanup.start()
        handed_off = True
        return "macOS accepted a Chrome tab request for a text-only public preview. No live site was opened."
    finally:
        if not handed_off:
            folder.cleanup()


def execute(spec: dict, cancelled) -> str:
    """Only for use after a fresh authorization over the exact canonical spec."""
    if type(spec) is not dict or set(spec)!={"app","url","preview"} or any(
            type(x) is not str for x in spec.values()):
        return _BLOCKED
    name,url = spec["app"],spec["url"]
    request = f"open {url} in Chrome" if url else "open "+name
    if name not in _APPS or propose(request)!=spec:
        return _BLOCKED
    if cancelled():
        return _CANCELLED
    try:
        if not _trusted(name):
            return _BLOCKED
        path = _APPS[name][0]
        if cancelled():
            return _CANCELLED
        if url:
            document = _document(url)
            return _open_preview(path,document,cancelled)
        if not _run(["/usr/bin/open","-a",path]):
            return _FAILED
        return f"macOS accepted the request to open {name}."
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,research.h11.ProtocolError):
        return _FAILED
