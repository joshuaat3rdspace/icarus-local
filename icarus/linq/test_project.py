"""Exercise the private code path with a throwaway repository and fake model."""
import json
import hashlib
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import project


ORIGINAL = "def add(x, y):\n    return x - y\n"
TASK = "fix src/math.py | make addition correct"
PATCH = json.dumps(dict(edits=[dict(old="x - y", new="x + y")]))
REVIEW = json.dumps(dict(passed=True, reason="Adds the two arguments."))


class Projects(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.tmp / "demo"
        self.root.mkdir(mode=0o700)
        self.git("init", "-q")
        self.file = self.track("src/math.py", ORIGINAL)
        self.output = self.tmp / "result"
        self.ask = Mock(side_effect=AssertionError("Unexpected model call"))
        self.cancelled = lambda: False

    def git(self, *args):
        subprocess.run(["/usr/bin/git", *args], env=project._ENV, cwd=self.root,
                       capture_output=True, check=True)

    def track(self, name, body):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
        self.git("add", "--", name)
        return path

    def job(self, task):
        return project.run(self.root, task, self.ask, self.cancelled, self.output)

    def test_review_not_released_by_text(self):
        self.ask.side_effect = ["Private details here."]
        result = self.job("review src/math.py | check addition")
        self.assertNotIn("Private", result)
        self.assertNotIn("math.py", result)
        self.assertLessEqual(len(result), 500)
        self.assertEqual(self.output.read_text(), "Private details here.")
        self.assertEqual(stat.S_IMODE(self.output.stat().st_mode), 0o600)
        self.assertNotIn(str(self.root), self.ask.call_args.args[0])
        self.assertEqual(self.file.read_text(), ORIGINAL)

    def test_fix_is_a_reviewed_patch_never_written_to_source(self):
        self.ask.side_effect = [PATCH, REVIEW]
        result = self.job(TASK)
        self.assertIn("proposed patch", result)
        self.assertNotIn("addition", result)
        self.assertEqual(len(self.ask.call_args_list), 2)
        self.assertIn("x + y", self.ask.call_args_list[1].args[0])
        self.assertIn("+    return x + y", self.output.read_text())
        self.assertEqual(self.file.read_text(), ORIGINAL)
        self.git("apply", "--check", "--", str(self.output))

    def test_retry_after_failed_review(self):
        self.ask.side_effect = [PATCH, json.dumps(dict(passed=False, reason="Recheck this.")),
                                PATCH, REVIEW]
        self.job(TASK)
        self.assertIn("Recheck this.", self.ask.call_args_list[2].args[0])
        self.assertNotIn("Recheck this.", self.ask.call_args_list[3].args[0])

    def test_retry_after_bad_syntax_and_no_final_newline(self):
        self.file.write_text(ORIGINAL.rstrip())
        self.ask.side_effect = [PATCH.replace("x + y", "x +"), PATCH, REVIEW]
        self.job(TASK)
        self.assertEqual(self.ask.call_count, 3)
        self.git("apply", "--check", "--", str(self.output))

    def test_syntax_checks_never_load_the_module(self):
        flag = self.tmp / "loaded"
        # Avoid embedding a long opaque filesystem path in a source fixture.
        target = "+".join(repr(str(flag)[i:i+20]) for i in range(0,len(str(flag)),20))
        cases = {
            "file.py": f"open({target},'w').close()",
            "file.json": '{"version":3}', "file.toml": "value = 2",
            "file.cjs": f"require('fs').writeFileSync({target}, 'x')",
            "file.mjs": "throw Error('foo')", "file.js": "export const x = 1",
            "file.ts": "export const x: number = 1; throw Error('foo')",
        }
        for name, value in cases.items():
            with self.subTest(path=name):
                p = self.track(name, value)
                self.assertIn("passed", self.job(f"test {name}"))
                self.output.unlink()
                p.write_text("}")
                self.assertIn("failed", self.job(f"test {name}"))
                self.output.unlink()
        self.assertFalse(flag.exists())
        self.ask.assert_not_called()

    def test_invalid_or_sensitive_sources_not_passed_to_model(self):
        self.track("src/ignored.py", ORIGINAL)
        (self.root / ".gitignore").write_text("src/ignored.py\n")
        (self.root / "untracked.py").write_text(ORIGINAL)
        self.track("src/config.json", "{}")
        self.track("src/keys.py", ORIGINAL)
        self.track("src/data.py", 'API_KEY="suppressed"')
        self.track("src/data.json", '{"password":"suppressed"}')
        self.track("src/large.py", "x " * project._LIMIT)
        self.track("src/hidden.py", "\u202e")
        self.track("tests/test_math.py", ORIGINAL)
        for task in ("test src/ignored.py", "test untracked.py", "test src/config.json",
                     "review src/keys.py", "review src/data.py", "review src/data.json",
                     "review src/large.py", "review src/hidden.py", "fix tests/test_math.py | skip",
                     "fix src/math.py", "test src/math.py | sh", "test src/math.py;ls",
                     "review src/.env", "review ../src/math.py", "review /etc/hosts",
                     "review src/./math.py", "review src/*.py", "review --help",
                     "review src/math.py\nrm", "execute src/math.py"):
            with self.subTest(task=task):
                self.assertRaises(ValueError, self.job, task)
        self.ask.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_hard_links_and_parent_symlinks_are_never_followed(self):
        os.link(self.file, self.tmp / "other")
        self.assertRaises(ValueError, self.job, "review src/math.py")
        (self.root / "src").rename(self.tmp / "outside")
        (self.root / "src").symlink_to(self.tmp / "outside")
        self.assertRaises(ValueError, self.job, "review src/math.py")
        self.ask.assert_not_called()

    def test_no_output_links_overwrites_or_repo_writes(self):
        self.output.symlink_to(self.tmp / "absent")
        self.assertRaises(ValueError, self.job, "test src/math.py")
        self.output.unlink()
        self.output.write_text("preserve")
        self.assertRaises(ValueError, self.job, "test src/math.py")
        self.assertEqual(self.output.read_text(), "preserve")
        self.output = self.root / "report"
        self.assertRaises(ValueError, self.job, "test src/math.py")
        self.assertFalse(self.output.exists())

    def test_malformed_patches_and_unsupported_model_results(self):
        for value in ("{}", "not JSON", PATCH.replace("x + y","x - y"),
                      PATCH.replace("x - y", "x"), PATCH.replace("x - y", "missing"),
                      PATCH.replace("x + y", "secret='value'"),
                      '{"edits":[],"edits":[]}', '{"edits":[{"old":"x","new":"z","file":"else"}]}'):
            with self.subTest(value=value):
                self.ask.side_effect = [value, value]
                self.assertRaises(RuntimeError, self.job, TASK)
        self.ask.side_effect = [PATCH, REVIEW.replace("true", '"true"'), PATCH, "{}"]
        self.assertRaises(RuntimeError, self.job, TASK)
        self.assertFalse(self.output.exists())
        self.assertEqual(self.file.read_text(), ORIGINAL)

    def test_cancellation_before_work_or_during_review(self):
        self.cancelled = lambda: True
        self.assertRaises(RuntimeError, self.job, TASK)
        self.ask.assert_not_called()
        self.ask.side_effect = [PATCH, REVIEW]
        self.cancelled = lambda: self.ask.call_count == 2
        self.assertRaises(RuntimeError, self.job, TASK)
        self.assertFalse(self.output.exists())
        self.assertEqual(self.file.read_text(), ORIGINAL)

    def test_concurrent_change_or_new_output_preserved(self):
        def mutate(_):
            self.file.write_text("modified")
            return "A review."
        self.ask.side_effect = mutate
        self.assertRaises(RuntimeError, self.job, "review src/math.py")
        self.assertEqual(self.file.read_text(), "modified")
        self.assertFalse(self.output.exists())
        def collide(_):
            self.output.write_text("outside result")
            return "A review."
        self.ask.side_effect = collide
        self.assertRaises(ValueError,self.job,"review src/math.py")
        self.assertEqual(self.output.read_text(), "outside result")

    def test_block_project_git_hooks_and_ambient_git_overrides(self):
        trap = self.tmp / "hook-called"
        hook = self.root / "hook"
        hook.write_text(f"#!/bin/sh\ntouch {trap}\n")
        hook.chmod(0o700)
        self.git("config", "core.fsmonitor", str(hook))
        with patch.dict(os.environ, {"GIT_DIR": "bad", "GIT_INDEX_FILE": "none",
                                     "PYTHONSTARTUP":str(hook), "NODE_OPTIONS":"bad"}):
            self.assertIn("passed", self.job("test src/math.py"))
        self.assertFalse(trap.exists())

    def test_stage_only_approved_private_copy(self):
        self.ask.side_effect = [PATCH, REVIEW]
        self.job(TASK)
        folder = self.tmp / "stage"
        folder.mkdir(mode=0o700)
        digest = project.source_hash(self.root, TASK)
        self.assertEqual(digest,hashlib.sha256(ORIGINAL.encode()).hexdigest())
        result = project.stage(self.root, TASK, self.output.read_text(), folder,
                               expected_source_hash=digest)
        self.assertIn("staged privately", result)
        saved = folder / "src/math.py"
        self.assertEqual(saved.read_text(), ORIGINAL.replace("x - y","x + y"))
        self.assertEqual(stat.S_IMODE(saved.stat().st_mode),0o600)
        self.assertEqual(stat.S_IMODE(saved.parent.stat().st_mode),0o700)
        self.assertEqual(self.file.read_text(), ORIGINAL)
        self.assertRaises(ValueError,project.stage,self.root,TASK,self.output.read_text(),folder)

    def test_canonical_patch_handles_multihunk_insert_delete_final_newline(self):
        old = "".join(f"n{i} = {i}\n" for i in range(100))
        for previous, future in [(old,old[7:]), (old,"x = 2\n"+old),
                                 (old,old.rstrip()), (old.rstrip(),old),
                                 (old,old.replace("n4 ","a ").replace("n76 ","b ")),
                                 ("x = 1","x = 2"), ("x = 1\n","x = 2\n")]:
            delta = project._diff("src/math.py", previous, future)
            self.assertEqual(project._reconstruct("src/math.py",previous,delta),future)

    def test_stage_rejects_unclean_path_changed_source_or_invalid_diff(self):
        folder = self.tmp / "stage"
        folder.mkdir(mode=0o700)
        name = "src/math.py"
        delta = project._diff(name, ORIGINAL, ORIGINAL.replace("x - y","x + y"))
        for malformed in (delta.replace("a/src/", "a/../"), delta.replace("b/src/","b/other/"),
                          delta.replace("x - y","x + y"), delta.replace("x + y","x +"),
                          delta.replace("x + y","secret = 'value'"),delta+delta,
                          delta.replace("@@ -1","@@ -0"), delta+"malformed\n", "",
                          delta[:8], delta.replace("x + y", "x" * 20000)):
            with self.subTest(size=len(malformed)):
                self.assertRaises(ValueError,project.stage,self.root,TASK,malformed,folder)
        self.assertRaises(ValueError,project.stage,self.root,"test src/math.py",delta,folder)
        self.assertRaises(ValueError,project.stage,self.root,TASK,delta,self.root)
        alias = self.tmp / "alias"
        alias.symlink_to(folder)
        self.assertRaises(ValueError,project.stage,self.root,TASK,delta,alias)
        self.assertFalse(any(folder.iterdir()))
        old = ORIGINAL + "\n"*10 + "x = 1\n"
        self.file.write_text(old)
        digest = project.source_hash(self.root,TASK)
        delta = project._diff(name,old,old.replace("x - y","x + y"))
        self.file.write_text(old.replace("x = 1","x = 3"))
        self.assertRaises(ValueError,project.stage,self.root,TASK,delta,folder,
                          expected_source_hash=digest)
        self.assertFalse(any(folder.iterdir()))
        self.assertIn("x = 3",self.file.read_text())
