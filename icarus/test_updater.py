"""Synthetic signed-tag and activation fixtures. No Git, signing keys or network."""

import contextlib
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

if __package__:
    from . import updater as up
else:
    import updater as up

_SIGNER = b"ssh-ed25519 " + b"A" * 68
_KEY = "a" * 40
_COMMIT = "b" * 40
_PAYLOAD = (f"object {_COMMIT}\ntype commit\ntag v2.1.1\ntagger Example\n\nTest\n").encode()
_TAG = _PAYLOAD + b"-----BEGIN SSH SIGNATURE-----\nfixture\n-----END SSH SIGNATURE-----\n"


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.run = self.enterContext(patch.object(up.subprocess, "run", return_value=Mock(returncode=0)))

    def verify(self):
        return up._verify_tag(self.tmp, "v2.1.1", _KEY, _SIGNER)

    def test_verify_exact_signed_bytes(self):
        with patch.object(up, "_git", side_effect=[_KEY.encode(), _TAG]):
            self.assertEqual(self.verify(), _COMMIT)
        cmd = self.run.call_args.args[0]
        self.assertEqual(cmd[:3], ["/usr/bin/ssh-keygen", "-Y", "verify"])
        self.assertEqual(cmd[cmd.index("-n") + 1], "git")
        self.assertEqual(self.run.call_args.kwargs["input"], _PAYLOAD)
        self.assertEqual((self.tmp / "allowed").read_bytes(),
                         b'icarus namespaces="git" ' + _SIGNER + b"\n")
        self.assertEqual((self.tmp / "signature").read_bytes(), _TAG[len(_PAYLOAD):])

    def test_reject_moved_unsigned_renamed_and_untrusted_tag(self):
        for results in [[b"c" * 40], [_KEY.encode(), _PAYLOAD],
                        [_KEY.encode(), _TAG.replace(b"v2.1.1", b"v2.1.0")]]:
            with patch.object(up, "_git", side_effect=results):
                self.assertRaises(ValueError, self.verify)
        self.run.assert_not_called()
        self.run.return_value.returncode = 1
        with patch.object(up, "_git", side_effect=[_KEY.encode(), _TAG]):
            self.assertRaisesRegex(ValueError, "signature", self.verify)

    def test_isolated_git_process(self):
        with patch.dict(os.environ, {"GIT_SSH_COMMAND": "unused", "GH_TOKEN": "unused"}):
            up._git(self.tmp, "ls-remote")
        cmd = self.run.call_args.args[0]
        self.assertEqual(cmd[0], "/usr/bin/git")
        self.assertIn("core.hooksPath=/dev/null", cmd)
        env = self.run.call_args.kwargs["env"]
        self.assertEqual(env["GIT_ALLOW_PROTOCOL"], "https")
        self.assertEqual(env["GIT_CONFIG_GLOBAL"], "/dev/null")
        self.assertNotIn("GH_TOKEN", env)
        self.assertNotIn("GIT_SSH_COMMAND", env)

    def test_only_stable_versions_and_verified_commits(self):
        (self.tmp / "UPDATE_SIGNER").write_bytes(_SIGNER)
        (self.tmp / "UPDATE_REMOTE").write_text("https://github.com/example/icarus-local.git")
        refs = b"".join(f"{_KEY}\trefs/tags/{t}\n".encode()
                        for t in ["v2.1.0", "v2.2.0", "v2.10.0", "v3.0.0-rc1", "v3.0.00"])
        with patch.object(up, "_git", side_effect=[b"", refs, b""]), \
                patch.object(up, "_verify_tag", side_effect=["first", "last"]) as verify, \
                patch.object(up, "_tree", side_effect=[{"VERSION": ("100644", v)}
                     for v in [b"v2.1.0", b"v2.10.0"]]):
            self.assertEqual(up._fetch(self.tmp, "v2.1.0")[0], "v2.10.0")
        self.assertEqual([c.args[1] for c in verify.call_args_list], ["v2.1.0", "v2.10.0"])
        (self.tmp / "UPDATE_REMOTE").write_text("file:///tmp/other")
        self.assertRaises(ValueError, up._fetch, self.tmp, "v2.1.0")

    def test_checked_objects_not_checkout(self):
        names = sorted(up._REQUIRED)
        listing = b"".join(f"100644 blob {_KEY}      1\ticarus/{name}\0".encode() for name in names)
        response = f"{_KEY} blob 1\nx\n".encode() * len(names)
        with patch.object(up, "_git", side_effect=[listing, response]):
            self.assertEqual(up._tree(self.tmp, _COMMIT)["runtime.py"], ("100644", b"x"))
        for invalid in [listing.replace(b"100644", b"120000"), listing + listing,
                        listing.replace(b"icarus/", b"icarus/../"), listing.split(b"\0")[0]]:
            with patch.object(up, "_git", return_value=invalid):
                self.assertRaises(ValueError, up._tree, self.tmp, _COMMIT)
        with patch.object(up, "_git", side_effect=[listing, response[:-1]]):
            self.assertRaises(ValueError, up._tree, self.tmp, _COMMIT)


class TransactionTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = base / "source"
        self.link = base / "icarus"
        self.releases = base / "releases"
        self.old = {n: ("100755" if n == "icarus" else "100644", b"fixture")
                    for n in up._REQUIRED | {"web_proxy.py", "terminal.py"}}
        self.old["VERSION"] = ("100644", b"v2.1.0\n")
        for name, (mode, data) in self.old.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            path.chmod(0o700 if mode == "100755" else 0o600)
        self.link.symlink_to(self.root / "icarus")
        self.new = dict(self.old)
        self.new["VERSION"] = ("100644", b"v2.1.1\n")
        self.new["web_proxy.py"] = ("100644", b"new")
        self.test = self.enterContext(patch.object(up, "_test"))
        self.fetch = self.enterContext(patch.object(up, "_fetch",
                                                    return_value=("v2.1.1", self.old, self.new)))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def update(self, *, apply=True, rollback=False, personal=False):
        up._transaction(self.link.resolve().parent, self.root, self.releases, self.link,
                        personal, apply and not rollback, rollback)

    def test_read_only_and_downgrade(self):
        self.update(apply=False)
        self.test.assert_not_called()
        self.assertFalse(self.releases.exists())
        self.fetch.return_value = ("v2.0.9", self.old, self.new)
        self.assertRaisesRegex(ValueError, "downgrade", self.update)
        self.assertEqual(self.link.resolve(), self.root / "icarus")

    def test_public_activation_and_offline_rollback(self):
        self.new["terminal.py"] = ("100644", b"updated")
        self.update()
        active = self.link.resolve().parent
        self.assertEqual(active.parent, self.releases)
        self.assertEqual((active / ".source").resolve(), self.root)
        self.assertEqual((active / "terminal.py").read_bytes(), b"updated")
        self.assertEqual((self.root / "terminal.py").read_bytes(), b"fixture")
        self.fetch.side_effect = AssertionError("Offline rollback attempted network")
        self.update(rollback=True)
        self.assertEqual(self.link.resolve(), self.root / "icarus")
        self.assertEqual([c.args[0] for c in self.test.call_args_list], [active, self.root])

    def test_personal_overlay_survives_two_updates(self):
        (self.root / "terminal.py").write_bytes(b"custom")
        (self.root / "private.md").write_bytes(b"personal")
        self.update(personal=True)
        first = self.link.resolve().parent
        self.assertEqual((first / "terminal.py").read_bytes(), b"custom")
        self.assertFalse((first / "private.md").exists())
        self.assertEqual((self.root / "private.md").read_bytes(), b"personal")
        latest = dict(self.new)
        latest["VERSION"] = ("100644", b"v2.1.2\n")
        self.fetch.return_value = ("v2.1.2", self.new, latest)
        self.update(personal=True)
        second = self.link.resolve().parent
        self.assertEqual((second / ".source").resolve(), self.root)
        self.update(rollback=True, personal=True)
        self.assertEqual(self.link.resolve().parent, first)
        self.update(rollback=True, personal=True)
        self.assertEqual(self.link.resolve().parent, self.root)

    def test_personal_overlay_conflict_and_local_edits(self):
        (self.root / "terminal.py").write_bytes(b"custom")
        self.assertRaisesRegex(ValueError, "local changes", self.update)
        self.new["terminal.py"] = ("100644", b"new")
        self.assertRaisesRegex(ValueError, "local changes", self.update, personal=True)
        self.assertFalse(self.releases.exists())

    def test_dependencies_layout_and_symlinks(self):
        for name in ["UPDATE_SIGNER", "install.sh", "requirements.lock", "terminal/package-lock.json"]:
            with patch.dict(self.new, {name: ("100644", b"changed")}):
                self.assertRaises(ValueError, self.update)
        path = self.root / "web_proxy.py"
        path.unlink()
        self.assertRaises(ValueError, self.update)
        path.symlink_to("runtime.py")
        self.assertRaises(ValueError, self.update)
        del self.new["web_proxy.py"]
        self.assertRaises(ValueError, self.update)
        self.test.assert_not_called()

    def test_failed_checks_and_stale_input_leave_active_copy(self):
        self.test.side_effect = RuntimeError("test failure")
        self.assertRaises(RuntimeError, self.update)
        self.assertEqual(self.link.resolve(), self.root / "icarus")
        self.assertFalse(any(self.releases.iterdir()))
        self.test.side_effect = lambda stage: (stage / "terminal.py").write_bytes(b"changed")
        self.assertRaisesRegex(ValueError, "changed during", self.update)
        self.test.side_effect = lambda stage: (self.root / "web_proxy.py").write_bytes(b"changed")
        self.assertRaisesRegex(ValueError, "changed during", self.update)
        self.assertEqual(self.link.resolve(), self.root / "icarus")
        self.assertFalse(any(self.releases.iterdir()))

    def test_rollback_rejects_changed_original(self):
        self.update()
        active = self.link.resolve().parent
        (self.root / "terminal.py").write_bytes(b"new custom")
        self.assertRaisesRegex(ValueError, "Previous installation changed", self.update, rollback=True)
        self.assertEqual(self.link.resolve().parent, active)


if __name__ == "__main__":
    unittest.main()
