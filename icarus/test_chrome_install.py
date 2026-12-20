"""Entirely temporary native-host registration. Chrome and model never start."""

import base64
import contextlib
import hashlib
import io
import json
from pathlib import Path
import shlex
import stat
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from . import chrome_install as install
else:
    import chrome_install as install


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "a user's home"
        self.base = self.home / ".local/share/icarus"
        self.source = self.home / "test source"
        self.python = self.base / "venv/bin/python"
        self.link = self.home / ".local/bin/icarus"
        self.host = self.base / "bridge" / install.NAME
        self.manifest = self.home / install.HOSTS / (install.NAME + ".json")
        for directory in (self.source / "extension", self.link.parent, self.python.parent):
            directory.mkdir(parents=True)
        self.python.write_text("test-only")
        self.python.chmod(0o700)
        for name in ("icarus", "runtime.py", "chrome_install.py", "chrome_host.py", "VERSION"):
            (self.source / name).write_text("fixture")
        (self.source / "icarus").chmod(0o700)
        self.link.symlink_to(self.source / "icarus")
        key = b"synthetic extension fixture"
        extension = hashlib.sha256(key).hexdigest()[:32].translate(
            str.maketrans("0123456789abcdef", "abcdefghijklmnop"))
        self.origin = f"chrome-extension://{extension}/"
        (self.source / "extension_id").write_text(extension)
        (self.source / "extension/manifest.json").write_text(
            json.dumps({"key": base64.b64encode(key).decode("ascii")}))
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.exec = self.enterContext(patch.object(install.os, "execv"))

    def configure(self, op):
        install._configure(op, self.home, self.base, self.source, self.python)

    def launch(self, *args):
        install._launch(self.home, self.base, self.source, self.python, list(args))

    def test_status_install_reinstall_and_remove(self):
        self.configure("status")
        self.assertFalse(self.manifest.parent.exists())
        self.assertFalse(self.host.parent.exists())
        self.configure("install")
        self.assertIn(str(self.source / "extension"), self.output.getvalue())
        config = json.loads(self.manifest.read_text())
        self.assertEqual(config["name"], "local.icarus.bridge")
        self.assertEqual(config["path"], str(self.host))
        self.assertEqual(config["type"], "stdio")
        self.assertEqual(config["allowed_origins"], [self.origin])
        self.assertEqual(stat.S_IMODE(self.manifest.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.host.stat().st_mode), 0o700)
        self.assertEqual(shlex.split(self.host.read_text().splitlines()[-1]),
                         ["exec", str(self.python), "-IB", str(self.source / "chrome_install.py"), "$@"])
        state = self.manifest.stat()
        self.configure("status")
        self.configure("install")
        self.assertEqual(self.manifest.stat(), state)
        self.configure("remove")
        self.configure("remove")
        self.assertFalse(self.host.exists() or self.manifest.exists())
        self.assertTrue(self.link.is_symlink())
        self.exec.assert_not_called()

    def test_host_accepts_only_exact_origin(self):
        for args in ([], ["https://example.org"], [self.origin, "extra"], [self.origin.rstrip("/")]):
            self.assertRaises(ValueError, self.launch, *args)
        self.exec.assert_not_called()
        self.launch(self.origin)
        self.exec.assert_called_once_with(self.python, [str(self.python), "-IB",
                                         str(self.source / "chrome_host.py"), self.origin])

    def test_conflicting_registration_preserved(self):
        self.manifest.parent.mkdir(parents=True)
        self.manifest.write_text("different owner")
        for op in ("install", "remove", "status"):
            self.assertRaises(ValueError, self.configure, op)
        self.assertEqual(self.manifest.read_text(), "different owner")
        self.assertFalse(self.host.exists())
        self.manifest.unlink()
        self.manifest.symlink_to(self.python)
        self.assertRaises(ValueError, self.configure, "install")
        self.assertTrue(self.manifest.is_symlink())

    def test_conflict_and_partial_failure(self):
        real_create = install._create

        def fail(path, data, mode):
            if path == self.manifest:
                raise OSError("simulated failure")
            real_create(path, data, mode)

        with patch.object(install, "_create", side_effect=fail):
            self.assertRaises(OSError, self.configure, "install")
        self.assertFalse(self.host.exists())
        self.configure("install")
        self.host.chmod(0o755)
        self.assertRaises(ValueError, self.configure, "remove")
        self.assertTrue(self.manifest.exists())

    def test_identity_and_unrelated_launcher_rejected(self):
        self.link.unlink()
        self.link.symlink_to(self.python)
        self.assertRaises(ValueError, self.configure, "install")
        self.assertRaises(ValueError, self.launch, self.origin)
        self.link.unlink()
        self.link.symlink_to(self.source / "icarus")
        (self.source / "extension_id").write_text("a" * 32)
        self.assertRaises(ValueError, self.configure, "install")
        self.assertRaises(ValueError, self.launch, self.origin)
        self.exec.assert_not_called()

    def test_active_upgrade_follows_link_and_rejects_drift(self):
        release = self.base / "releases/test"
        release.mkdir(mode=0o700, parents=True)
        hashes = {}
        for name in ("icarus", "chrome_host.py", "runtime.py", "VERSION", "extension_id"):
            data = (self.source / name).read_bytes()
            (release / name).write_bytes(data)
            hashes[name] = hashlib.sha256(data).hexdigest()
        (release / "icarus").chmod(0o700)
        (release / ".installed.json").write_text(json.dumps(hashes))
        self.link.unlink()
        self.link.symlink_to(release / "icarus")
        self.assertRaises(ValueError, self.launch, self.origin)
        (release / ".source").symlink_to(self.source)
        self.launch(self.origin)
        self.assertEqual(self.exec.call_args.args[1][2], str(release / "chrome_host.py"))
        (release / "chrome_host.py").write_text("changed")
        self.assertRaises(ValueError, self.launch, self.origin)
        self.exec.assert_called_once()


if __name__ == "__main__":
    unittest.main()
