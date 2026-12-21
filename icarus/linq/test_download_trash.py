"""Test one-file moves entirely inside a disposable, private home."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import download_trash as trash


class NameChecks(unittest.TestCase):
    def test_invalid_file_selection_rejected_before_folder_access(self):
        names = (
            None, {}, 42, "", " ", ".", ".hidden.pdf", "..", "../../item.zip", "~/Downloads/document.pdf",
            "/tmp/document.pdf", "sibling/clip.mp4", "folder\\clip.mp4", "clip.mp4\n", "clip.mp4 ",
            " loose.txt", "bad\u202ename.mov", "wild*.zip", "clip  *.mov", "report?.pdf", "-f.zip",
            "all files.zip", "newest.mov", "clip; run.mov", "invoice.pdf", "APPROVE aabbccddff.zip",
            "token.zip", "private-key.txt", "mycredentials.csv", "passport.png", "bank statement.pdf",
            "image-123456.png", "example.com.zip", "https://example.invalid", "owner@example.invalid.pdf",
            "file.alias", "file.webloc", "command.sh", "bad.exe.pdf", "a" * 130 + ".mov",
        )
        with patch.object(trash, "_folders") as opened, patch.object(trash, "_exclusive") as native:
            for name in names:
                with self.subTest(kind=type(name).__name__), self.assertRaises(ValueError):
                    trash.propose(name)
            opened.assert_not_called()
            native.assert_not_called()

    def test_unsupported_platform_never_attempts_a_fallback(self):
        with patch.object(sys, "platform", "other"), patch.object(trash, "_folders") as opened:
            with self.assertRaises(ValueError):
                trash.propose("clip.mov")
            opened.assert_not_called()


@unittest.skipUnless(sys.platform == "darwin" and os.getuid() != 0, "macOS owner account required")
class MoveTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.source = self.home / "Downloads"
        self.destination = self.home / ".Trash"
        for path in (self.source, self.destination):
            path.mkdir(mode=0o700)
        self.name = "Session take (2).mov"
        self.file = self.source / self.name
        self.file.write_bytes(b"fixture")
        self.target = self.destination / self.name

    def test_verified_real_exclusive_move_without_reading_contents(self):
        second = self.source / "Separate file.zip"
        second.touch()
        prior = self.file.stat()
        real = os.open

        def directories_only(path, flags, **options):
            self.assertTrue(flags & os.O_DIRECTORY and flags & os.O_NOFOLLOW)
            self.assertIn(path, (self.home, "Downloads", ".Trash"))
            return real(path, flags, **options)

        with patch.object(os, "open", side_effect=directories_only), \
                patch.object(os, "read", side_effect=AssertionError("No file reads")), \
                patch("builtins.open", side_effect=AssertionError("No file reads")):
            spec, preview = trash.propose(self.name)
            self.assertIn(self.name, preview)
            self.assertIn("7 bytes", preview)
            self.assertIn("won't free space until Trash is emptied separately", preview)
            self.assertLessEqual(len(preview), 350)
            self.assertTrue(preview.isprintable())
            self.assertTrue(self.file.exists())
            self.assertFalse(self.target.exists())
            answer = trash.execute(json.loads(json.dumps(spec)), lambda: False)
        self.assertIn(self.name, answer)
        self.assertIn("Finder", answer)
        self.assertNotIn(str(self.home), preview + answer)
        self.assertFalse(self.file.exists())
        self.assertTrue(os.path.samestat(self.target.stat(), prior))
        self.assertTrue(second.exists())
        with self.assertRaises(ValueError):
            trash.execute(spec, lambda: False)

    def test_unverified_spec_and_cancellation(self):
        spec, _ = trash.propose(self.name)
        for invalid in (None, {}, dict(spec, extra=True), dict(spec, size=True), dict(spec, name="../item.zip"),
                        dict(spec, name="other.mov"), dict(spec, ctime_ns=spec["ctime_ns"] + 1)):
            with self.assertRaises(ValueError):
                trash.execute(invalid, lambda: False)
        for values in ((True,), (False, True), (None,)):
            with self.assertRaises(ValueError):
                trash.execute(spec, iter(values).__next__)
        self.assertTrue(self.file.exists())
        self.assertFalse(self.target.exists())

    def test_collision_before_and_after_verification_never_overwrites(self):
        spec, _ = trash.propose(self.name)
        self.target.write_bytes(b"original")
        with self.assertRaises(ValueError):
            trash.propose(self.name)
        with self.assertRaises(ValueError):
            trash.execute(spec, lambda: False)
        self.assertEqual(self.target.read_bytes(), b"original")
        self.target.unlink()
        real = trash._exclusive()

        def collision(source, name, destination, target, flags):
            self.target.write_bytes(b"racing file")
            return real(source, name, destination, target, flags)

        with patch.object(trash, "_exclusive", return_value=collision), self.assertRaises(ValueError):
            trash.execute(spec, lambda: False)
        self.assertEqual(self.target.read_bytes(), b"racing file")
        self.assertTrue(self.file.exists())

    def test_source_replaced_or_modified_during_confirmation(self):
        spec, _ = trash.propose(self.name)
        self.file.rename(self.source / "previous.mov")
        self.file.write_bytes(b"fixture")
        with self.assertRaises(ValueError):
            trash.execute(spec, lambda: False)
        fresh, _ = trash.propose(self.name)
        calls = 0

        def cancelled():
            nonlocal calls
            calls += 1
            if calls == 2:
                self.file.write_bytes(b"changed")
            return False

        with self.assertRaises(ValueError):
            trash.execute(fresh, cancelled)
        self.assertTrue(self.file.exists())
        self.assertFalse(self.target.exists())

    def test_no_case_aliases_symlinks_hardlinks_directories_or_pipes(self):
        (self.source / "linked.mov").symlink_to(self.file)
        (self.source / "folder.mov").mkdir()
        os.mkfifo(self.source / "pipe.mov")
        for name in (self.name.lower(), "linked.mov", "folder.mov", "pipe.mov"):
            with self.assertRaises(ValueError):
                trash.propose(name)
        spec, _ = trash.propose(self.name)
        os.link(self.file, self.source / "other.mov")
        with self.assertRaises(ValueError):
            trash.propose(self.name)
        with self.assertRaises(ValueError):
            trash.execute(spec, lambda: False)
        self.assertFalse(self.target.exists())

    def test_folder_must_remain_private_real_and_unchanged(self):
        for folder in (self.source, self.destination):
            folder.chmod(0o755)
            with self.assertRaises(ValueError):
                trash.propose(self.name)
            folder.chmod(0o700)
            saved = self.home / "saved"
            folder.rename(saved)
            folder.symlink_to(saved)
            with self.assertRaises(ValueError):
                trash.propose(self.name)
            folder.unlink()
            saved.rename(folder)
        spec, _ = trash.propose(self.name)
        self.destination.rename(self.home / "old")
        self.destination.mkdir(mode=0o700)
        with self.assertRaises(ValueError):
            trash.execute(spec, lambda: False)
        self.assertTrue(self.file.exists())
        self.assertFalse(self.target.exists())

    def test_post_move_uncertainty_never_claims_success_or_retries(self):
        spec, _ = trash.propose(self.name)
        real = trash._exclusive()

        def changed(*args):
            result = real(*args)
            self.target.write_bytes(b"changed")
            return result

        with patch.object(trash, "_exclusive", return_value=changed):
            self.assertEqual(trash.execute(spec, lambda: False), trash._UNCERTAIN)
        self.assertTrue(self.target.exists())
        self.assertFalse(self.file.exists())

    def test_permission_and_cancellation_errors_are_sanitized(self):
        spec, _ = trash.propose(self.name)
        out = StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            with patch.object(os, "access", side_effect=PermissionError("PrivateCanary")), \
                    self.assertRaises(ValueError) as error:
                trash.propose(self.name)
            self.assertNotIn("PrivateCanary", str(error.exception))
            with self.assertRaises(ValueError) as error:
                trash.execute(spec, lambda: (_ for _ in ()).throw(OSError("PrivateCanary")))
            self.assertNotIn("PrivateCanary", str(error.exception))
        self.assertEqual(out.getvalue(), "")
        self.assertTrue(self.file.exists())
        self.assertFalse(self.target.exists())


if __name__ == "__main__":
    unittest.main()
