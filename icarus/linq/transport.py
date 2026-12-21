"""Private pipe to Linq's verified listener. No inbound port or remote forwarding."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import signal

ROOT = Path.home()/".local/share/icarus/linq"
NODE = "/opt/homebrew/bin/node"
SCRIPT = Path(__file__).resolve().with_name("relay.mjs")


@contextmanager
def listener(token):
    env = {"HOME":str(ROOT/"cli-home"), "NO_UPDATE_NOTIFIER":"1", "NO_COLOR":"1",
           "LINQ_TELEMETRY":"0", "PATH":"/opt/homebrew/bin:/usr/bin:/bin",
           "ICARUS_RELAY_PARENT":str(os.getpid())}
    with subprocess.Popen([NODE, SCRIPT], cwd=ROOT/"client", env=env, umask=0o077,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          start_new_session=True, close_fds=True) as proc:
        try:
            proc.stdin.write(token.encode("ascii"))
            proc.stdin.close()
            yield proc
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGTERM)
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def unique(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("Ambiguous envelope")
    return value


def events(proc):
    while True:
        line = proc.stdout.readline(65537)
        if not line:
            return
        if len(line) > 65536 or not line.endswith(b"\n"):
            raise ValueError("Frame size")
        data = json.loads(line, object_pairs_hook=unique)
        if not isinstance(data,dict) or len(data)!=1:
            raise ValueError("Invalid envelope")
        if (isinstance(data.get("received"),dict) or data.get("notice") in ("ready","offline","resubscribe")
                or (type(data.get("binding")) is str and re.fullmatch(r"[a-f0-9]{64}",data["binding"]))):
            yield data
        else:
            raise ValueError("Unknown frame")
