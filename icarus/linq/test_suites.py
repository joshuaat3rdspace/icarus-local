"""Real disposable macOS suite and synthetic approval failures. No account."""
from pathlib import Path
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import suites


class Locker:
    def __init__(self, root):
        self.project = root

    def root(self, alias):
        if alias != "icarus":
            raise AssertionError("Unexpected alias")
        return self.project


@unittest.skipUnless(sys.platform=="darwin", "Requires the installed macOS sandbox")
class SuiteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.tmp / "icarus-local"
        self.root.mkdir(mode=0o700)
        self.src = self.root / "icarus"
        self.src.mkdir(mode=0o700)
        public = Path(__file__).resolve().parents[2]
        if public.name!="icarus-local":
            public=public.parent / "icarus-local"
        # Copy only files from the exact reviewed release into the fixture.
        _, sources = suites._inputs(Locker(public), "icarus")
        for name,data in sources.items():
            (self.src/name).write_bytes(data)
        self.locker = Locker(self.root)
        self.spec,self.prompt = suites.propose(self.locker,"icarus")

    def execute(self):
        return suites.execute(self.locker,self.spec,lambda:False)

    def test_real_isolated_run_ignores_unpinned_project_code(self):
        self.assertIn("7 pinned",self.prompt)
        self.assertNotIn(str(self.root),self.prompt)
        (self.src / "sitecustomize.py").write_text("raise SystemExit(16)")
        (self.src / "unittest.py").write_text("raise SystemExit(17)")
        with patch.dict(os.environ, {"PYTHONPATH":str(self.src),"CLOUD_CREDENTIAL":"synthetic"}):
            self.assertIn("7 pinned Ultra supervisor tests passed",self.execute())
        self.assertFalse((self.src / "__pycache__").exists())
        self.assertFalse((self.root / "work").exists())

    def test_sandbox_enforces_private_scratch_only(self):
        outside = self.tmp / "outside"
        outside.write_text("synthetic")
        probe = """
import os, socket, subprocess, sys
from pathlib import Path
if "CLOUD_CREDENTIAL" in os.environ:
    sys.exit(5)
def require_denied(action):
    try:
        action()
    except PermissionError:
        return
    sys.exit(6)
require_denied(lambda: Path(OUTSIDE_FIXTURE).read_text())
require_denied(lambda: Path("src/test.py").write_text("x"))
require_denied(lambda: socket.socket().bind(("127.0.0.1",0)))
require_denied(lambda: subprocess.run(["/usr/bin/true"]))
Path("work/test.txt").write_text("ok")
""".replace("OUTSIDE_FIXTURE",repr(str(outside)))
        with patch.dict(os.environ,{"CLOUD_CREDENTIAL":"synthetic"}),patch.object(suites,"_RUN",probe):
            self.spec,_ = suites.propose(self.locker,"icarus")
            self.assertIn("passed",self.execute())

    def test_forgery_wrong_alias_or_mutation_never_executes(self):
        self.assertRaises(ValueError,suites.propose,self.locker,"other")
        with patch.object(suites,"_invoke") as invoke:
            for changed in (dict(self.spec,digest="bad"),dict(self.spec,identity="wrong"),
                            dict(self.spec,argv=["bad"]), dict(self.spec,suite="other"), {}):
                with self.assertRaises(ValueError):
                    suites.execute(self.locker,changed,lambda:False)
            (self.src / "checks.py").write_text("pass")
            self.assertRaises(ValueError,self.execute)
            self.assertRaises(ValueError,suites.propose,self.locker,"icarus")
            invoke.assert_not_called()

    def test_reject_symlinks_hardlinks_and_changed_checkout(self):
        item = self.src / "runtime.py"
        twin = self.tmp / "copy"
        os.link(item,twin)
        self.assertRaises(ValueError,self.execute)
        item.unlink()
        item.symlink_to(twin)
        self.assertRaises(ValueError,self.execute)
        item.unlink()
        twin.rename(item)
        self.root.rename(self.tmp / "old")
        self.root.mkdir(mode=0o700)
        (self.tmp / "old/icarus").rename(self.root / "icarus")
        self.assertRaises(ValueError,self.execute)

    def test_race_during_suite_does_not_return_success(self):
        def changed(directory, _):
            (self.src / "runtime.py").write_text("pass")
            return 0
        with patch.object(suites,"_invoke",side_effect=changed):
            self.assertRaises(ValueError,self.execute)

    def test_no_execution_if_cancelled_no_fallback_on_timeout(self):
        self.assertRaises(RuntimeError,suites.execute,self.locker,self.spec,lambda:True)
        with patch.object(suites,"_TIMEOUT",0):
            self.assertRaises(RuntimeError,self.execute)
        with patch.object(suites,"_invoke",return_value=4):
            self.assertIn("failed",self.execute())
        with patch.object(suites,"_invoke",return_value=1):
            self.assertRaises(RuntimeError,self.execute)
