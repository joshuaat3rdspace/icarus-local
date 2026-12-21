"""Fixed CLI checks for an authenticated owner. The caller owns one-shot approval."""
import hashlib
import json
import os
import re
import stat
import subprocess

import worker


# No phone text, model output, or serialized argument list enters argv.
_CHECKS = {
    "version": (("--version",), "Read the installed Icarus version on this Mac. Offline."),
    "doctor": (("doctor",), "Check installed components, workflows and model file sizes offline. "
               "Return a summary only. No permission changes."),
    "verify": (("doctor", "--verify"), "Run the offline health check including Muse and speech "
               "model checksums. Reads large files. No permission changes."),
    "chrome": (("chrome", "status"), "Check the local Chrome bridge registration only. "
               "No browser, page or account access."),
    "benchmark": (("benchmark",), "Load Muse on this Mac and time three fixed offline trials. "
                  "Uses memory and GPU for up to three minutes. Return timings only."),
    "updates": (("update",), "Contact GitHub for the pinned public Icarus repository and verify "
                "signed releases in temporary storage. No installation or rollback."),
}
_INTENTS = {
    "version": r"(?:--version|version|(?:show|check)(?: me)? (?:your |the )?(?:icarus )?version|"
               r"what(?: is|'s) (?:your |the )?(?:installed )?(?:icarus )?version|"
               r"what version(?: of icarus)? is (?:installed|icarus)|"
               r"what version(?: of icarus)? (?:am i|are (?:you|we)|is icarus) (?:running|using|on))",
    "doctor": r"(?:(?:run |start )?(?:an? |the |your )?(?:icarus )?(?:doctor|diagnostics|health check)|"
              r"check (?:your |icarus(?:'s?)? )health|is icarus (?:healthy|working))",
    "verify": r"(?:(?:run )?(?:icarus )?doctor --verify|(?:verify|check) (?:the )?"
              r"(?:(?:icarus|muse|local) )?model (?:files|checksums|integrity)|"
              r"(?:run )?(?:a |the )?(?:full|deep) (?:icarus )?health check)",
    "chrome": r"(?:(?:check |show (?:me )?)?(?:the )?(?:icarus )?chrome (?:bridge |extension )?status|"
              r"check (?:the |your )?(?:icarus )?chrome (?:bridge|extension|connection)|"
              r"is (?:the |your )?(?:icarus )?chrome (?:bridge|extension) (?:registered|connected|installed))",
    "benchmark": r"(?:(?:run )?(?:a |the )?(?:(?:icarus|muse) )?(?:benchmark|speed test)|"
                 r"benchmark (?:icarus|muse)|how fast (?:is (?:icarus|muse)|are you))",
    "updates": r"(?:icarus update|check (?:icarus )?for (?:any )?(?:signed )?(?:icarus )?updates?|"
               r"(?:is icarus|are you) up to date|are there (?:any )?(?:icarus )?updates(?: available)?)",
}


def parse(text):
    """Whole, single-sentence owner requests only. Never parse a command line."""
    if type(text) is not str or not 0 < len(text) <= 180 or not text.isprintable():
        return None
    text = text.replace("’", "'")
    if not text.isascii():
        return None
    request = re.sub(r" +", " ", text.strip().lower())
    request = re.sub(r"(?:,? please)?[.!?]?$", "", request)
    if request != "icarus update":
        request = re.sub(r"^(?:hey )?icarus[,!:]? ", "", request)
    request = re.sub(r"^(?:please )?(?:(?:can|could|would|will) you (?:please )?)?", "", request)
    for check, pattern in _INTENTS.items():
        if request == "diagnostics " + check or re.fullmatch(pattern, request):
            return "diagnostics", check
    return None


# Pin the small installed launcher shared by both distributions. Bind each
# approval to the local implementation and reject updates during the preview.
_LAUNCHER_SHA256 = "958bdff189bc56aa46616f3013b2a867ac607b955a0927f82bda3ea753480359"
_COMMON = ("icarus", "icarus.py", "runtime.py", "VERSION", "local_memory.py", "voice.py")
_DOCTOR = ("media.py", "speech.py", "mac_mcp.py", "mac_ax.py", "mac_capture.py")
_EXTRA = {"doctor": _DOCTOR, "verify": _DOCTOR, "chrome": ("chrome_install.py",),
          "updates": ("updater.py", "UPDATE_REMOTE", "UPDATE_SIGNER")}
_UNAVAILABLE = "Cannot verify the installed Icarus launcher. Check it on the Mac."


def _identity(check):
    link = worker._LAUNCHER
    target = link.resolve(strict=True)
    root = target.parent
    if (link != worker._HOME / ".local/bin/icarus" or not link.is_absolute()
            or link.parent.resolve() != link.parent or not link.is_symlink()
            or link.lstat().st_uid != os.getuid() or target.name != "icarus"
            or not os.access(target, os.X_OK)):
        raise ValueError(_UNAVAILABLE)
    for directory in (link.parent, root):
        info = directory.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise ValueError(_UNAVAILABLE)
    files = {}
    for name in _COMMON + _EXTRA.get(check, ()):
        with os.fdopen(os.open(root / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
            info = os.fstat(f.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_mode & 0o022 or info.st_nlink != 1 or not 0 < info.st_size <= 2_000_000):
                raise ValueError(_UNAVAILABLE)
            data = f.read(info.st_size + 1)
            if len(data) != info.st_size:
                raise ValueError(_UNAVAILABLE)
            files[name] = hashlib.sha256(data).hexdigest()
    if files["icarus"] != _LAUNCHER_SHA256:
        raise ValueError(_UNAVAILABLE)
    inputs = [str(target), files, check, _CHECKS[check]]
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()


def propose(arg):
    if type(arg) is not str or arg not in _CHECKS:
        raise ValueError("Unknown diagnostic.")
    try:
        return {"check": arg, "identity": _identity(arg)}, _CHECKS[arg][1]
    except (OSError, RuntimeError):
        raise ValueError(_UNAVAILABLE) from None


_VERSION = r"v[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}"
_CHROME = {
    "Icarus native host registered. Verify extension activation in Chrome.":
        "Chrome bridge registered. Extension activation still needs checking in Chrome.",
    "Incomplete native host registration. Run icarus chrome install.":
        "Chrome bridge registration is incomplete. Check it on the Mac.",
    "Icarus native host not registered.": "Chrome bridge is not registered on this Mac.",
}


def _summary(check, output):
    """Only fixed responses and strictly typed fields can leave the Mac."""
    if type(output) is not str or not 0 < len(output) <= 4096:
        return None
    if check == "version" and re.fullmatch(_VERSION, output):
        return f"Installed Icarus version {output}."
    if check == "chrome":
        return _CHROME.get(output)
    if check == "updates":
        latest = re.fullmatch(rf"Latest signed release is ({_VERSION})\.", output)
        if latest:
            return f"Icarus {latest[1]} is the latest signed release."
        newer = re.fullmatch(rf"Signed code update available from ({_VERSION}) to ({_VERSION})\. "
                             r"Run icarus update --apply\.", output)
        if newer:
            return f"Signed update available from {newer[1]} to {newer[2]}. Review on the Mac. Nothing installed."
    lines = output.split("\n")
    if check in ("doctor", "verify") and len(lines) == 5:
        version = re.fullmatch(rf"Icarus ({_VERSION}) · .+", lines[0])
        counts = re.fullmatch(r"([0-9]{1,4}) skills, ([0-9]{1,4}) roles\. .+", lines[1])
        deep = check == "verify"
        model = "Model SHA-256 verified" if deep else "Model files present and sizes match"
        speech = "FFmpeg and offline Whisper ready" + (" · speech model SHA-256 verified" if deep else "")
        if (version and counts and lines[2].startswith("This host's macOS permissions ")
                and lines[3:] == [model, speech]):
            detail = "Muse and speech checksums verified." if deep else "Muse file sizes match."
            return (f"Icarus {version[1]} component checks passed. {counts[1]} skills and "
                    f"{counts[2]} roles. Offline media tools present. {detail}")
    if check == "benchmark" and len(lines) == 4:
        startup = re.fullmatch(r"Server startup ([0-9]{1,3}\.[0-9]{2}s)", lines[0])
        times = []
        for i, line in enumerate(lines[1:], 1):
            trial = re.fullmatch(rf"Trial {i} PASS  ([0-9]{{1,3}}\.[0-9]{{2}}s)  "
                                 r"cached_tokens=[0-9]{1,6}  (?:(?:ttft_ms|prefill_tok_s|decode_tok_s)"
                                 r"=[0-9]{1,7}\.[0-9] ?){0,3}", line)
            if not trial:
                return None
            times.append(trial[1])
        if startup:
            return f"All 3 Muse answer checks passed. Startup {startup[1]}. Trials {', '.join(times)}."
    return None


def execute(spec, cancelled):
    if cancelled():
        raise RuntimeError("Diagnostic cancelled.")
    if type(spec) is not dict or spec != propose(spec.get("check"))[0]:
        raise ValueError("Diagnostic approval changed.")
    check = spec["check"]
    if cancelled():
        raise RuntimeError("Diagnostic cancelled.")
    try:
        # Reuse the bridge's isolated cwd, minimal environment, fixed launcher,
        # time limit, cancellation and discarded stderr. No owner input on stdin.
        output = worker._invoke(b"", _CHECKS[check][0], 4096, cancelled)
    except (OSError, ValueError, subprocess.SubprocessError):
        output = None
    if cancelled():
        raise RuntimeError("Diagnostic cancelled.")
    if spec != propose(check)[0]:
        raise ValueError("Diagnostic installation changed.")
    result = _summary(check, output)
    if result:
        return result
    if check == "updates":
        return "Could not verify signed releases. Check the connection and idle Icarus on the Mac. Nothing installed."
    if check == "benchmark":
        return "Could not verify all three trials. Check that Icarus is idle and the Mac has enough memory."
    return "Could not verify the diagnostic result. Check Icarus on the Mac."
