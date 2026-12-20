"""Opt-in local video smoke test. Run this script explicitly to start Icarus."""
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from runtime import LOCAL_NETWORK, ROOT, environment

TASK = (
    "Answer in three short lines. First list the square colors in chronological order. "
    "Next report the color and approximate time in seconds of any brief full-screen flash. "
    "Finally transcribe the spoken words verbatim."
)


def make_clip(directory):
    # At 12 fps the flash covers frames 39, 40 and 41, starting at 3.25 seconds.
    video = (
        "color=c=white:s=320x192:r=12:d=6,"
        "drawbox=x=16:y=56:w=80:h=80:c=red:t=fill:enable='lt(n,24)',"
        "drawbox=x=120:y=56:w=80:h=80:c=blue:t=fill:enable='between(n,24,47)',"
        "drawbox=x=224:y=56:w=80:h=80:c=green:t=fill:enable='gte(n,48)',"
        "drawbox=x=0:y=0:w=iw:h=ih:c=yellow:t=fill:enable='between(n,39,41)'"
    )
    env = environment()
    env.update(HOME=directory, TMPDIR=directory)
    for args in [
        ["/usr/bin/say", "-v", "Samantha", "-r", "155", "-o", "voice.aiff",
         "The package arrived at the north gate. The security code is forty two."],
        ["/opt/homebrew/bin/ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", video,
         "-i", "voice.aiff", "-map_metadata", "-1", "-t", "6", "-af", "apad",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "16",
         "-ac", "1", "-ar", "16000", "-c:a", "aac", "sample.mp4"],
    ]:
        subprocess.run(["/usr/bin/sandbox-exec", "-p", LOCAL_NETWORK + "(deny network*)", *args],
                       cwd=directory, env=env, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, check=True, timeout=30)


def verify(stdout):
    # Coverage lists the sampled frames. Only the model's answer counts as evidence.
    answer = re.split(r"^Coverage ", stdout, maxsplit=1, flags=re.M)[0].casefold()
    failures = []
    colors = list(dict.fromkeys(re.findall(r"\b(?:red|blue|green)\b", answer)))
    if colors != ["red", "blue", "green"]:
        failures.append("square color order")
    flash = [re.sub(r"^\s*\d+[.)]\s+", "", line) for line in answer.splitlines()
             if re.search(r"\byellow\b", line)]
    if not flash:
        failures.append("yellow flash")
    elif not any(3.0 <= float(sec.replace(",", ".")) <= 3.75 for line in flash
                 for sec in re.findall(r"(?<![\d.:])(?:00?:){0,2}(0?\d(?:[.,]\d+)?)(?!\d)", line)):
        failures.append("flash timestamp near 3.25 s")
    speech = " ".join(re.findall(r"\w+", answer))
    if not re.search(r"\bpackage arrived at (?:the )?north ?gate\b", speech):
        failures.append("spoken delivery location")
    if not re.search(r"\bsecurity code (?:is )?(?:42|forty two)\b", speech):
        failures.append("spoken code")
    if failures:
        raise RuntimeError("Video smoke check missed " + ", ".join(failures))


def main():
    with TemporaryDirectory(prefix="icarus-media-", dir="/private/tmp") as tmp:
        make_clip(tmp)
        env = environment()
        env.pop("ICARUS_ACTIVE", None)
        start = time.monotonic()
        args = [ROOT / "icarus", "--effort", "low", "video", "sample.mp4", TASK]
        with subprocess.Popen(args, cwd=tmp, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, text=True) as proc:
            try:
                output, _ = proc.communicate(timeout=1200)
            except subprocess.TimeoutExpired:
                proc.terminate()  # Let Icarus shut down its own inference process.
                try:
                    proc.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    proc.kill()
                raise RuntimeError("Video smoke check exceeded 20 minutes") from None
        print(f"Video analysis took {time.monotonic() - start:.1f}s. Exit code {proc.returncode}.")
        print("".join(c for c in output if c.isprintable() or c in "\n\t").strip(), flush=True)
        if proc.returncode:
            raise RuntimeError("Icarus video command failed")
        verify(output)
        print("PASS  Square order, flash color and approximate time, and both spoken phrases.")


if __name__ == "__main__":
    main()
