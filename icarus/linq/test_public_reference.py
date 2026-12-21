"""The public Icarus reference is exact, immutable and separate from changes."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.append(str(Path(__file__).resolve().parents[1]))
import agent_files
import agent_session
import agent_acp
import agent_checks
import project
import public_reference as refs


class PublishedSources(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.base / "icarus-local"
        self.root.mkdir(mode=0o700)
        self.work = self.base / "work"
        self.work.mkdir(mode=0o700)
        self.store = Mock()
        self.store.root.return_value = self.root
        self.store.roots.return_value = {"icarus": {"path": str(self.root)}}
        self.file = self.root / "sample.py"
        self.data = b"# Public example of a shell command. Never execute.\nanswer = 42\n"
        self.file.write_bytes(self.data)
        self.git("init", "-q")
        self.git("add", "sample.py")
        self.enterContext(patch.dict(refs.PUBLISHED, {"sample.py":hashlib.sha256(self.data).hexdigest()}, clear=True))
        self.copy = self.work / refs.DIRECTORY / "sample.py.txt"

    def git(self, *args):
        subprocess.run(["/usr/bin/git", *args], cwd=self.root, env=project._ENV,
                       stdin=subprocess.DEVNULL, capture_output=True, check=True)

    def load(self, alias="icarus"):
        return agent_files.populate(self.store, alias, self.work)

    def test_reference_only_session_and_exact_bytes(self):
        state = agent_session.Session(self.store, "icarus")
        self.addCleanup(state.folder.cleanup)
        self.assertEqual(state.before, {})
        self.assertEqual(state.references, 1)
        self.assertIn("read-only", state.status())
        self.assertFalse(state.changes())
        self.assertEqual(self.load(), {})
        self.assertEqual(self.copy.read_bytes(), self.data)
        self.assertEqual(self.copy.stat().st_mode & 0o777, 0o400)
        self.assertFalse((self.work / "sample.py").exists())

    def test_changed_even_if_otherwise_eligible_does_not_become_editable(self):
        self.file.write_text("answer = 43\n")
        self.assertEqual(self.load(), {})
        self.assertFalse(self.copy.exists())
        (self.work / "sample.py").write_text("answer = 44\n")
        for name in ("sample.py", "icarus_refs/sample.py.txt"):
            with self.assertRaises(ValueError):
                agent_files.prepare(self.store, "icarus", self.work, {name: "answer = 43\n"}, name)

    def test_alias_name_links_and_file_budget(self):
        self.assertEqual(self.load("different"), {})
        self.assertFalse(self.copy.exists())
        with patch.object(agent_files, "_MAX_BYTES", 10):
            self.assertEqual(self.load(), {})
            self.assertFalse(self.copy.exists())
        os.link(self.file, self.base / "other")
        self.assertEqual(self.load(), {})
        self.file.unlink()
        self.file.symlink_to(self.base / "other")
        self.assertEqual(self.load(), {})
        self.assertFalse(self.copy.exists())

    @unittest.skipUnless(sys.platform == "darwin", "macOS containment")
    def test_native_profile_denies_write_unlink_and_rename(self):
        self.load()
        cmd, _ = agent_acp._launch(self.base, 42123)
        cmd = cmd[:cmd.index("-p")+2]
        cmd[cmd.index("-D")+1] = "CLIENT=/bin"
        for action in (["/bin/rm", str(self.copy)], ["/bin/mv",str(self.copy.parent),str(self.base/"moved")],
                       ["/bin/sh","-c",'echo changed > "$1"', "probe", str(self.copy)]):
            proc = subprocess.run([*cmd,*action], cwd=self.work, env=project._ENV, capture_output=True, timeout=5)
            self.assertNotEqual(proc.returncode, 0)
            self.assertEqual(self.copy.read_bytes(), self.data)
        subprocess.run([*cmd,"/bin/sh","-c","echo ok > control"], cwd=self.work, env=project._ENV,
                       capture_output=True, timeout=5, check=True)
        self.assertEqual((self.work/"control").read_text(), "ok\n")

    @unittest.skipUnless(sys.platform == "darwin", "macOS containment")
    def test_reference_folder_excluded_from_tests(self):
        self.load()
        (self.copy.parent / "test_shadow.py").write_text("raise RuntimeError()")
        with self.assertRaisesRegex(ValueError, "No eligible"):
            agent_checks.run(self.work, lambda: False, baseline={})


if __name__ == "__main__":
    unittest.main()
