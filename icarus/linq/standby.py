"""A short lease on the normal, verified Muse runtime. Never accepts a prompt."""
from contextlib import contextmanager, suppress
import os
from pathlib import Path
import selectors
import stat
import subprocess
import sys
import time


class Standby:
    """Single-consumer helper for the serial phone worker or local chat."""
    def __init__(self):
        self.proc=None

    def close(self):
        proc,self.proc=self.proc,None
        if proc is None: return
        # EOF requests voluntary release after any borrower finishes. We never
        # signal a model process or another foreground client's process group.
        with suppress(OSError): proc.stdin.close()
        with suppress(OSError): proc.stdout.close()
        try:
            proc.wait(timeout=13)
        except subprocess.TimeoutExpired:
            import threading
            threading.Thread(target=proc.wait,daemon=True).start()

    def _pulse(self):
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.stdin.write(b".")
                self.proc.stdin.flush()
                return True
            except OSError: pass
        return False

    def _start(self,launcher,cancelled):
        if self._pulse(): return
        self.close()
        home=Path.home()
        if launcher!=home/".local/bin/icarus" or not launcher.is_symlink(): return
        target=launcher.resolve(strict=True)
        runtime=target.with_name("runtime.py")
        if target.name!="icarus" or runtime.resolve(strict=True)!=runtime: return
        for path in (launcher.parent,target.parent,target,runtime):
            info=path.stat()
            if info.st_uid!=os.getuid() or info.st_mode&0o022: return
        if not stat.S_ISREG(runtime.stat().st_mode) or cancelled(): return
        self.proc=subprocess.Popen([sys.executable,"-IB",str(runtime),"--phone-standby"],
            cwd=home,env=dict(HOME=str(home),LANG="en_US.UTF-8",PATH="/usr/bin:/bin",ICARUS_NO_MEMORY="1"),
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            close_fds=True,bufsize=0,umask=0o077)
        deadline=time.monotonic()+120
        with selectors.DefaultSelector() as ready:
            ready.register(self.proc.stdout,selectors.EVENT_READ)
            while not cancelled() and time.monotonic()<deadline:
                if ready.select(.25):
                    if os.read(self.proc.stdout.fileno(),16)==b"READY\n": return
                    break
                if self.proc.poll() is not None: break
        self.close()

    @contextmanager
    def use(self,launcher,cancelled):
        try:
            self._start(launcher,cancelled)
        except (OSError,RuntimeError,subprocess.SubprocessError):
            self.close()  # Ordinary single-request inference is still available.
        try:
            if cancelled(): raise ValueError("Cancelled")
            yield
        finally:
            if cancelled() or not self._pulse(): self.close()
