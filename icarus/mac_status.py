"""Read-only Mac measurements. Only fixed paths and aggregate figures leave this module."""
import os
from pathlib import Path
import re
import subprocess
import time
import unicodedata


_DISK = re.compile(r"\b(?:disk space|disc space|disk usage|storage space|storage usage|free space|"
                   r"disk storage|startup disk|hard drive|ssd|local storage|drive space|"
                   r"(?:my |our |mac |available |remaining )storage|(?:disk|drive|storage) (?:is |looks )?"
                   r"(?:nearly |almost |too )?(?:full|low|left|free|available|remaining)|"
                   r"(?:out of|low on|short on|running out of|much|enough) (?:disk |storage )?(?:space|storage))\b")
_MAC = re.compile(r"\b(?:mac|macbook|macbook pro|laptop|computer|machine|imac)\b")
_LOCAL = re.compile(r"\b(?:my|our|this|we|i|here|mac|macbook|laptop|computer|machine|right now|"
                    r"check|show|look|available|left|remaining|low|full|running out|free|using)\b")
_OTHER = re.compile(r"\b(?:icloud|google drive|dropbox|onedrive|external|usb|nas|server|remote|cloud|"
                    r"vm|iphone|ipad|android|phone|windows|linux|docker|virtual machine)\b")
_SKIP = re.compile(r"""[|/\\<>\x60"“”@]|\b(?:example|draft|compose|write|rewrite|translate|fictional|quote|"""
                   r"hypothetical|pretend|suppose|search|research|explain what|what does .* mean|"
                   r"do not|don't|ignore|never|tell someone|email|approve|deny|send|post|publish|"
                   r"password|install|restart|reboot|browser|chrome|screen|screenshot|calendar|inbox|"
                   r"run tests|run the|system prompt)\b")
_BREAKDOWN = re.compile(r"\b(?:taking (?:up|the)|using (?:it|up|all|the|my|so|most)|eating|hogging|"
                        r"consuming|biggest|largest|breakdown|break (?:it|that) down|what (?:can|could|should) "
                        r"(?:i|we) (?:remove|delete|clear|clean)|where (?:did|is|has|does)|why (?:is|am|are))\b")
_CHANGE = re.compile(r"\b(?:clean|remove|erase|clear|delete|empty|purge|uninstall|free up|reclaim|wipe)\b")
_DEVICE = r"(?:(?:my|our|this|the) )?(?:mac|macbook(?: pro| air)?|laptop|computer|machine|imac)"
_STATUS = re.compile(r"(?:(?:ok|okay|great|thanks|please|hey|icarus)[,.! ]+)*"
                     r"(?:(?:can|could|would) you (?:please )?)?"
                     rf"(?:(?:what(?: is|'s|s) (?:going on|happening|wrong) (?:with|on|to)|how(?: is|'s|s)|"
                     rf"check(?: on)?) {_DEVICE}(?: doing| performing| running| status| health| performance)?|"
                     rf"(?:why is |is )?{_DEVICE} (?:is )?(?:running )?(?:so )?(?:slow|busy|struggling|sluggish|lagging|ok|okay))"
                     r"(?: right now| now| today| lately)?")
_FOLLOW = re.compile(r"(?:(?:and|what about|how about|ok|okay|great|please|so)[, ]+)*"
                     r"(?:now|right now|again|check again|recheck|refresh|how much (?:now|is left)|"
                     r"is that (?:a lot|bad|enough|better)|is it (?:better|still full)|"
                     r"i (?:just |already )?asked (?:you|about that)|are we (?:still )?low)")
_DETAIL = re.compile(r"(?:(?:and|ok|so|then|please|great)[, ]+)*(?:"
                     r"what(?:'s|s| is) (?:taking up|using|eating|consuming) (?:all )?(?:of )?(?:it|that|the |my )"
                     r"(?: ?space| ?storage| ?most| ?all| ?up)?|what(?:'s|s| is) taking up the most(?: space)?|"
                     r"what (?:can|could|should) (?:i|we) (?:delete|remove|clear|clean up)|"
                     r"break (?:it|that) down|why|what should (?:i|we) do|how (?:can|do) (?:i|we) free (?:some |it )?up(?: space)?"
                     r")")


def parse(text, previous=None):
    if type(text) is not str or not 0 < len(text) <= 600 or not text.isprintable():
        return None
    q = " ".join(unicodedata.normalize("NFKC", text).casefold().replace("’", "'").split()).strip(" ?.!,…")
    if not q or _SKIP.search(q) or _OTHER.search(q):
        return None
    if previous in ("storage", "mac_status"):
        if _FOLLOW.fullmatch(q):
            return "disk" if previous == "storage" else "overview"
        if _DETAIL.fullmatch(q):
            return "sizes"
    if q in ("disk", "disk space", "storage", "free space", "check storage", "storage status"):
        return "disk"
    if q in ("mac status", "computer status", "mac health", "system status"):
        return "overview"
    if re.fullmatch(r"(?:what(?: is|'s|s) (?:taking up|eating|using|hogging)|what takes up) "
                    r"(?:(?:the most|so much|all|my|most|the|all my) )?(?:disk )?(?:space|storage)"
                    r"(?: here| right now| on "+_DEVICE+r")?",q):
        return "sizes"
    disk = _DISK.search(q) or (_MAC.search(q) and re.search(r"\b(?:space|storage|disk|full|drive)\b",q))
    if disk and _LOCAL.search(q):
        if _CHANGE.search(q):
            return "advice"
        if _BREAKDOWN.search(q):
            return "sizes"
        return "disk"
    if _CHANGE.search(q):
        return None
    if _STATUS.fullmatch(q):
        return "overview"
    return None


def _capacity():
    volume = os.statvfs("/System/Volumes/Data")
    unit = volume.f_frsize or volume.f_bsize
    total, free = volume.f_blocks*unit, volume.f_bavail*unit
    if unit <= 0 or not 0 <= free <= total or not total:
        raise ValueError("Invalid storage figures")
    pct = 100*free/total
    level = "Space is very low. " if pct < 2 else "Space is low. " if pct < 10 else ""
    formatted = f"{total/10**12:.2f} TB" if total >= 10**12 else f"{total/10**9:.1f} GB"
    return f"{level}Your Mac has {free/10**9:.1f} GB free out of {formatted} ({pct:.1f}% free)."


_FOLDERS = (("Local models",".cache/huggingface"), ("Build data","Library/Developer/Xcode/DerivedData"),
            ("Simulators","Library/Developer/CoreSimulator"), ("Caches","Library/Caches"),
            ("Icarus runtime",".local/share/icarus"), ("App archives","Library/Developer/Xcode/Archives"))


def _sizes():
    # No arbitrary path, shell, network, file contents or output from stderr.
    # Bound per-folder and aggregate latency. Never label a failed read as zero.
    home = Path.home()
    deadline = time.monotonic()+10
    found = []
    for label, relative in _FOLDERS:
        remaining = deadline-time.monotonic()
        if remaining <= 0:
            break
        path = home/relative
        try:
            if path.resolve(strict=True)!=path or not path.is_dir() or path.stat().st_uid!=os.getuid():
                continue
            result = subprocess.run(["/usr/bin/du","-skxP",str(path)], cwd="/", timeout=min(2,remaining),
                      env={"PATH":"/usr/bin:/bin","LC_ALL":"C"}, stdin=subprocess.DEVNULL,
                      stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=True)
            count, sep, _ = result.stdout.partition(b"\t")
            if sep and count.isdigit() and len(count)<=16:
                found.append((int(count)*1024, label))
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            continue
    return sorted(found,reverse=True)


def report(kind):
    if kind not in ("disk","overview","sizes","advice"):
        raise ValueError("Unsupported local measurement")
    try:
        message = _capacity()
    except (OSError,ValueError):
        return "I couldn't measure your Mac's startup disk. Check System Settings > General > Storage."
    if kind == "overview":
        try:
            load = os.getloadavg()[0]
            if os.cpu_count():
                message += f" One-minute system load is {load:.1f} on {os.cpu_count()} logical CPUs."
        except OSError:
            pass
    if kind == "sizes":
        rows = _sizes()
        if rows:
            parts = [f"{label} {size/10**9:.1f} GB" for size,label in rows[:4]]
            message += " Selected folder estimates include " + ", ".join(parts) + ". Actual savings may differ."
        else:
            message += " I couldn't measure the selected folders in time."
        return message+" See all categories in System Settings > General > Storage. Nothing was deleted."
    if kind == "advice":
        return message+" I haven't changed anything. Review large items first in System Settings > General > Storage. Ask what's taking up space for an estimate."
    return message+" I can check what's taking up space."
