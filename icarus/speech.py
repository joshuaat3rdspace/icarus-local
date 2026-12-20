"""Time-coded local speech from generated PCM audio. Never fetch a Whisper checkpoint."""
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import wave

from runtime import LOCAL_NETWORK, environment, terminate_group

def _whisper_cli(home: Path) -> Path:
    venv = home / ".local/share/icarus/speech-venv"
    # A pre-installer setup can use its pipx CLI. Never silently replace a broken install.
    if venv.exists() or venv.is_symlink():
        return venv / "bin/whisper"
    return home / ".local/bin/whisper"


WHISPER = _whisper_cli(Path.home())
MODEL = Path.home() / ".cache/whisper/base.pt"
# SHA-256 from the OpenAI Whisper package's multilingual base model manifest.
SHA256 = "ed3a0b6b1c0edf879ad9b11b1af5a0e6ab5db9205f891f668f8b0e6c6326e34e"
MODEL_BYTES = 145262807
RATE = 16000
MAX_FRAMES = RATE * 15 * 60
TIMEOUT = 600
_SANDBOX = LOCAL_NETWORK + r"""
(deny network*)
(deny file-write*)
(allow file-write* (subpath (param "TEMP")) (literal "/dev/null"))
(deny file-read* (regex #"/([.]env[^/]*|[.](git|aws|ssh|gnupg|netrc|npmrc))(/|$)")
                 (regex #"/[^/]*(credential|secret|password)[^/]*[.](json|txt|toml|yaml|yml)$")
                 (regex #"[.](key|pem|p12|pfx)$"))
"""


def _verify_model(path: Path):
    with path.open("rb") as f:
        if os.fstat(f.fileno()).st_size != MODEL_BYTES or hashlib.file_digest(f, "sha256").hexdigest() != SHA256:
            raise RuntimeError("Cached Whisper base.pt failed verification.")


def _verify():
    if not WHISPER.is_file() or not os.access(WHISPER, os.X_OK) or not MODEL.is_file():
        raise RuntimeError("Offline Whisper CLI or cached base.pt is unavailable.")
    _verify_model(MODEL)


def _stamp(ms):
    return f"{ms // 60000:02}:{ms // 1000 % 60:02}.{ms % 1000:03}"


def _transcript(file, duration_ms):
    # Whisper CLI can exit successfully even when decoding failed for the input.
    if not file.is_file() or file.is_symlink() or file.stat().st_size > 4 * 1024**2:
        raise RuntimeError("Offline Whisper produced no usable transcript.")
    segments = json.loads(file.read_bytes())["segments"]
    if not isinstance(segments, list):
        raise ValueError
    lines = []
    for segment in segments:
        start, end, text = segment["start"], segment["end"], segment["text"]
        if (not isinstance(text, str) or not math.isfinite(start) or not math.isfinite(end)
                or start < 0 or start > end):
            raise ValueError
        start = round(1000 * start)
        end = min(round(1000 * end), duration_ms)
        clean = " ".join("".join(c if c.isprintable() else " " for c in text).split())
        if clean and end > start:
            lines.append(f"[{_stamp(start)}-{_stamp(end)}] {clean}")
    return "\n".join(lines)


def transcribe(wav_path: Path) -> str:
    """Return estimated segment times relative to audio start, or '' for no detected speech."""
    try:
        if (wav_path.is_symlink() or not wav_path.is_file()
                or wav_path.stat().st_size > 2 * MAX_FRAMES + 65536):
            raise RuntimeError("Expected a generated WAV up to 15 minutes.")
        with wave.open(str(wav_path), "rb") as source:
            frames = source.getnframes()
            if (source.getframerate() != RATE or source.getnchannels() != 1
                    or source.getsampwidth() != 2 or not 0 < frames <= MAX_FRAMES):
                raise RuntimeError("Expected 16 kHz mono 16-bit PCM up to 15 minutes.")
            pcm = source.readframes(frames)
        if len(pcm) != frames * 2:
            raise RuntimeError("Incomplete WAV audio.")
        if not pcm.strip(b"\x00"):
            return ""
        _verify()
        with TemporaryDirectory(prefix="icarus-speech-", dir="/private/tmp") as tmp:
            # Strip all source metadata, including the filename, before launching the CLI.
            with wave.open(str(Path(tmp) / "clip.wav"), "wb") as out:
                out.setparams((1, 2, RATE, frames, "NONE", "not compressed"))
                out.writeframes(pcm)
            env = environment()
            env.update(HOME=tmp, TMPDIR=tmp, XDG_CACHE_HOME=tmp, NUMBA_CACHE_DIR=tmp,
                       PATH="/opt/homebrew/bin:/usr/bin:/bin")
            # A verified explicit checkpoint path skips Whisper's model download code.
            args = ["/usr/bin/sandbox-exec", "-D", f"TEMP={tmp}", "-p", _SANDBOX,
                    str(WHISPER), "clip.wav", "--model", str(MODEL), "--device", "cpu",
                    "--task", "transcribe", "--threads", "4", "--fp16", "False",
                    "--temperature_increment_on_fallback", "None", "--beam_size", "1",
                    "--condition_on_previous_text", "False", "--output_format", "json",
                    "--verbose", "False"]
            with subprocess.Popen(args, cwd=tmp, env=env, start_new_session=True,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL) as proc:
                try:
                    status = proc.wait(timeout=TIMEOUT)
                finally:
                    if proc.returncode is None:
                        terminate_group(proc)
            if status:
                raise RuntimeError("Offline Whisper could not transcribe the audio.")
            return _transcript(Path(tmp) / "clip.json", (frames + 15) // 16)
    except subprocess.TimeoutExpired:
        raise RuntimeError("Offline Whisper timed out.") from None
    except (OSError, ValueError, EOFError, TypeError, KeyError, OverflowError, wave.Error):
        raise RuntimeError("Offline audio or transcript unavailable or invalid.") from None
