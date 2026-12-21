"""Read-only Mac measurements. Only fixed paths and aggregate figures leave this module."""
from decimal import Decimal, ROUND_CEILING
import math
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
                   r"password|install|download|restart|reboot|browser|chrome|screen|screenshot|calendar|inbox|"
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


_UNIT = re.compile(r"(?<![a-z])(?:[mgt]i?b|gigs?|megabytes?|gigabytes?|terabytes?|"
                   r"mebibytes?|gibibytes?|tebibytes?)\b")


def _query(text):
    if type(text) is not str or not 0 < len(text) <= 600 or not text.isprintable():
        return ""
    return " ".join(unicodedata.normalize("NFKC", text).casefold().replace("’", "'").split()).strip(" ?.!,…")


def _size_query(q):
    if (not _UNIT.search(q) or _OTHER.search(q) or _CHANGE.search(q)
            or _SKIP.search(re.sub(r"\b(?:install|download)\b", "", q))
            or re.search(r"\b(?:ram|memory|swap|vram|bandwidth|internet|speed|plan|data cap|"
                         r"per second|upload|how long|how fast|then|and install|and download|aws|s3|gcp)\b"
                         r"|[;]|^'|'$", q)):
        return None
    if (re.search(r"\bgigs?\b",q) and not _MAC.search(q)
            and not re.search(r"\b(?:disk|drive|storage|download|file|install|export)\b|\d *gigs?\b",q)):
        return None
    start = re.sub(r"^(?:hey +)?(?:icarus[,! ]+)?(?:please +)?", "", q)
    if re.match(r"^(?:can|could|would|will) you (?:please )?(?:install|download)\b", start):
        return None
    if re.fullmatch(r"(?:what|how) about (?:a )?[0-9.]+ *" + _UNIT.pattern + r"(?: (?:file|download|install))?", start):
        return "followup"
    if (re.match(r"^(?:do|does|can|could|will|would|is|are|have|how much|how many|enough|check)\b", start)
            and (re.search(r"\b(?:fit|room|space|storage|free|available|spare|left)\b", start)
                 or re.match(r"^(?:can|could) (?:i|we) (?:install|download)\b", start))):
        return "fit" if re.search(r"\d", q) else "free"
    return None


def is_fit_question(text):
    """Pass a size to a confirmed storage route only. No install or download."""
    return _size_query(_query(text)) in ("fit", "followup")


def parse(text, previous=None):
    q = _query(text)
    size_query = _size_query(q)
    if size_query == "followup":
        return "disk" if previous == "storage" else None
    if size_query:
        return "disk"
    if not q or _SKIP.search(q) or _OTHER.search(q):
        return None
    if re.fullmatch(r"(?:mac )?battery(?: status| level| percentage)?", q):
        return "battery"
    if q in ("uptime", "mac uptime", "system uptime"):
        return "uptime"
    if q in ("memory", "mac memory", "memory usage", "ram", "swap"):
        return "memory"
    if previous in ("storage", "mac_status"):
        if _FOLLOW.fullmatch(q):
            return "disk" if previous == "storage" else "overview"
        if previous == "storage" and _DETAIL.fullmatch(q):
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
    if disk and _LOCAL.search(q) and (_MAC.search(q) or re.search(
            r"\b(?:disk|disc|drive|ssd|storage|free space|export|files?)\b",q)):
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


def _disk_bytes():
    volume = os.statvfs("/System/Volumes/Data")
    unit = volume.f_frsize or volume.f_bsize
    total, free = volume.f_blocks*unit, volume.f_bavail*unit
    if unit <= 0 or not 0 <= free <= total or not 0 < total <= 2**80:
        raise ValueError("Invalid storage figures")
    return total, free


def _capacity(total, free):
    pct = 100*free/total
    level = "Space is very low. " if pct < 2 else "Space is low. " if pct < 10 else ""
    formatted = f"{total/10**12:.2f} TB" if total >= 10**12 else f"{total/10**9:.1f} GB"
    return f"{level}Your Mac has {free/10**9:.1f} GB free out of {formatted} ({pct:.1f}% free)."


def _fit(text, free):
    """Compare exact byte counts. Round any fraction of a byte up, never down."""
    q = _query(text)
    units = list(_UNIT.finditer(q))
    clarify = "Which single file size should I check? Use one positive amount, such as 50 GB or 50 GiB."
    if len(units) != 1 or re.search(r"\b(?:two|three|four|five|six|seven|eight|nine|ten|"
                                    r"several|dozen|each|multiple|double|twice|pair of)\b", q):
        return clarify
    unit = units[0]
    before = q[:unit.start()]
    number = re.search(r"(?<![\w.,$+~-])([0-9]{1,9}(?:\.[0-9]{1,9})?|\.[0-9]{1,9})(?: *|-)$", before)
    if (not number or re.search(r"\d", before[:number.start()] + q[unit.end():])
            or re.search(r"(?:\bminus|[+\-−~])\s*$", before[:number.start()])):
        return clarify
    amount = Decimal(number[1])
    if amount <= 0:
        return clarify
    symbol = unit[0][0].upper()
    binary = "ib" in unit[0]
    factor = (1024 if binary else 1000) ** {"M":2, "G":3, "T":4}[symbol]
    label = symbol + ("iB" if binary else "B")
    size = f"{amount.normalize():f} {label}"
    needed = int((amount * factor).to_integral_value(rounding=ROUND_CEILING))
    delta = free - needed
    gap = (f"{abs(delta) / factor:.2f} {label}" if abs(delta) >= factor / 100
           else "1 byte" if abs(delta) == 1 else f"{abs(delta):,} bytes")
    if delta < 0:
        return f"No. You're {gap} short of {size}."
    headroom = f"{gap} left" if delta else "no space left"
    return f"Yes for the file alone. {size} fits with {headroom}. Installation may require extra space."


_COMMANDS = {
    "battery": ["/usr/bin/pmset", "-g", "batt"],
    "boot": ["/usr/sbin/sysctl", "-n", "kern.boottime"],
    "ram": ["/usr/sbin/sysctl", "-n", "hw.memsize"],
    "swap": ["/usr/sbin/sysctl", "-n", "vm.swapusage"],
}


def _probe(name):
    try:
        result = subprocess.run(_COMMANDS[name], cwd="/", timeout=2,
                                env={"PATH":"/usr/bin:/bin", "LC_ALL":"C"},
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, check=True)
        if 0 < len(result.stdout) <= 4096:
            return result.stdout.decode("ascii").strip()
    except (OSError, UnicodeError, subprocess.SubprocessError):
        pass
    return ""


def _battery():
    data = _probe("battery")
    source = re.search(r"^Now drawing from '(AC Power|Battery Power|UPS Power)'", data)
    supply = f" Power source is {source[1]}." if source else ""
    internal = [line for line in data.splitlines() if "InternalBattery-" in line]
    if not internal and source and source[1] == "AC Power":
        return "macOS reports AC power and no built-in battery."
    if len(internal) == 1:
        level = re.search(r"(?<![\d.-])([0-9]{1,3})%;", internal[0])
        if level and int(level[1]) <= 100:
            status = re.search(r";\s*(not charging|charging|discharging|charged|finishing charge)\s*;",
                               internal[0], re.I)
            detail = f", {status[1].lower()}" if status else ""
            return f"Mac battery is at {int(level[1])}%{detail}.{supply}"
    return "I couldn't verify the Mac battery level." + supply


def _uptime():
    stamp = re.match(r"^\{\s*sec\s*=\s*([0-9]{1,12})\s*,\s*usec\s*=\s*[0-9]{1,6}\s*\}", _probe("boot"))
    now = int(time.time())
    if not stamp or not 0 < int(stamp[1]) <= now:
        return "I couldn't verify when this Mac last started."
    minutes = (now - int(stamp[1])) // 60
    days, hours = divmod(minutes // 60, 24)
    duration = " ".join(f"{amount}{label}" for amount, label in
                        ((days, "d"), (hours, "h"), (minutes % 60, "m")) if amount)
    duration = duration or "less than a minute"
    return f"Time since the Mac started is {duration}, including sleep."


def _memory():
    ram = _probe("ram")
    physical = (f"{int(ram) / 2**30:g} GiB physical RAM."
                if re.fullmatch(r"[0-9]{1,18}", ram) and int(ram) > 0
                else "Physical RAM unavailable.")
    value = r"([0-9]{1,12}(?:\.[0-9]{1,4})?)([KMGT])"
    swap = re.fullmatch(r"total\s*=\s*" + value + r"\s+used\s*=\s*" + value
                        + r"\s+free\s*=\s*" + value + r"(?:\s+\(encrypted\))?", _probe("swap"))
    summary = "Swap usage unavailable."
    if swap:
        total, used, free = (float(swap[i]) * 1024**("KMGT".index(swap[i+1]) - 2)
                             for i in (1, 3, 5))
        if 0 <= used <= total and 0 <= free <= total and abs(used + free - total) <= .001:
            summary = (f"Swap uses {used:.2f} GiB of {total:.2f} GiB allocated."
                       if total else "No swap allocated.")
    return (f"{physical} {summary} These figures don't measure memory pressure. "
            "Check Activity Monitor > Memory > Memory Pressure. If yellow or red, close unused apps.")


_FOLDERS = (("Downloads","Downloads"), ("Local models",".cache/huggingface"),
            ("Build data","Library/Developer/Xcode/DerivedData"), ("Android emulators",".android/avd"),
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


def _storage_review(kind):
    import storage_audit
    if kind=="snapshots":
        data = storage_audit.facts("snapshots")
    else:
        from concurrent.futures import ThreadPoolExecutor
        import linked_usage
        with ThreadPoolExecutor(max_workers=1) as pool:
            other = pool.submit(linked_usage.facts)
            data = storage_audit.facts("both" if kind=="audit" else kind)
            linked = other.result()
    detail = storage_audit.format_report(data)
    if kind!="snapshots":
        count, amount = linked["count"], linked["bytes"]
        if type(count) is int and 0 <= count <= 100000:
            if type(amount) is int and 0 <= amount <= 2**70:
                qualifier = "Partial estimate" if linked["partial"] else "Estimate"
                detail += f" {qualifier} for {count} other linked worktrees is {amount/10**9:.1f} GB."
            else:
                detail += f" Found {count} other linked worktrees. Sizes unavailable."
            older, dated = linked.get("older"), linked.get("dated")
            if type(older) is int and type(dated) is int and 0 <= older <= dated <= count and dated:
                age = f" {older} of {dated} HEAD logs are 30+ days old. Age alone can't prove inactivity."
                if len(detail)+len(age)<405:
                    detail += age
        else:
            detail += " Other linked worktree sizes unavailable."
    try:
        _, free = _disk_bytes()
        head = f"Your Mac has {free/10**9:.1f} GB free. "
    except (OSError,ValueError):
        head = "Free space unavailable. "
    next_step = ("I can check worktree sizes next." if kind=="snapshots" else
                 "I can compare other large folders next.")
    result = head + detail
    if len(result)+len(next_step)<499:
        result += " " + next_step
    return result


def report(kind, text=""):
    if kind == "downloads":
        import download_summary
        return download_summary.bounded_report()
    if kind in ("audit","snapshots","worktrees"):
        return _storage_review(kind)
    if kind == "performance":
        return report("overview")+" "+_memory()
    if kind == "battery":
        return _battery()
    if kind == "uptime":
        return _uptime()
    if kind == "memory":
        return _memory()
    if kind not in ("disk","overview","sizes","advice"):
        raise ValueError("Unsupported local measurement")
    try:
        total, free = _disk_bytes()
        message = _capacity(total, free)
    except (OSError,ValueError):
        message = "I couldn't measure your Mac's startup disk. Check System Settings > General > Storage."
        if kind != "overview":
            return message
    if kind == "disk" and is_fit_question(text):
        return _fit(text, free) + " " + message
    if kind == "overview":
        try:
            load = os.getloadavg()[0]
            cores = os.cpu_count()
            if math.isfinite(load) and 0 <= load <= 10**6 and cores and 0 < cores <= 65536:
                return message + f" One-minute system load is {load:.1f} on {cores} logical CPUs."
        except (OSError, ValueError):
            pass
        return message + " System load unavailable."
    if kind == "sizes":
        rows = _sizes()
        if rows:
            parts = [f"{label} {size/10**9:.1f} GB" for size,label in rows[:4]]
            message += " Selected folder estimates include " + ", ".join(parts) + ". Actual savings may differ."
            if not any(label=="Downloads" for _,label in rows):
                message += " Some folders were unavailable or timed out."
        else:
            message += " I couldn't measure the selected folders in time."
        return message+" Nothing was deleted. I can check snapshots and worktrees next."
    if kind == "advice":
        return message+" I haven't changed anything. Review large items first in System Settings > General > Storage. Ask what's taking up space for an estimate."
    return message+" I can check what's taking up space."
