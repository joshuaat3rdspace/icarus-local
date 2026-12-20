"""No real Icarus item is queried. Opt in to a random temporary generic password."""
import os
from pathlib import Path
import secrets
import subprocess
import sys
import unittest
from unittest.mock import patch

if __package__:
    from . import vault
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import vault


class VaultTests(unittest.TestCase):
    def setUp(self):
        self.service = b"local.icarus.linq.test." + secrets.token_hex(16).encode("ascii")
        self.enterContext(patch.object(vault, "_SERVICE", self.service))

    def test_data_limits_before_keychain_access(self):
        with patch.object(vault, "_keychain") as native:
            for value in (None, 123, "", b"", b"x"*8193, bytearray(b"x")):
                with self.assertRaises(ValueError):
                    vault.seal(value)
            native.assert_not_called()
            vault.seal(b"z"*8192)
            self.assertEqual(native.call_count, 1)

    def test_errors_do_not_expose_material(self):
        with patch.object(vault, "_keychain", side_effect=OSError("synthetic private data")):
            for call in (vault.exists, vault.open_sealed, lambda: vault.seal(b"fixture")):
                with self.assertRaisesRegex(vault.VaultError, "^Could not complete the Keychain operation[.]$"):
                    call()
        for status in (-25299, -25300, -25308, -50):
            with self.assertRaises(vault.VaultError):
                vault._checked(status)

    def test_access_denied_is_distinct_from_absence(self):
        with patch.object(vault, "_keychain", side_effect=vault.VaultError("denied")):
            with self.assertRaisesRegex(vault.VaultError, "denied"):
                vault.exists()

    @unittest.skipUnless(sys.platform == "darwin" and os.environ.get("ICARUS_LINQ_TEST_VAULT") == "1",
                         "Requires opt-in for a temporary Keychain fixture")
    def test_temporary_keychain_item(self):
        self.assertFalse(vault.exists())
        with self.assertRaisesRegex(vault.VaultError, "missing"):
            vault.open_sealed()
        data = b"\0" + secrets.token_bytes(8190) + b"\0"
        vault.seal(data)
        try:
            self.assertTrue(vault.exists())
            with self.assertRaisesRegex(vault.VaultError, "overwrite"):
                vault.seal(b"second")
            self.assertTrue(secrets.compare_digest(vault.open_sealed(), data))
            # A second process of the same isolated interpreter must be able
            # to read the temporary record without a GUI or disclosing bytes.
            script = """import sys
sys.path.insert(0, sys.argv[1])
import vault
service = sys.argv[2].encode("ascii")
if not service.startswith(b"local.icarus.linq.test."):
    raise SystemExit(2)
vault._SERVICE = service
raise SystemExit(0 if len(vault.open_sealed()) == 8192 else 1)
"""
            child = subprocess.run([sys.executable, "-IB", "-c", script,
                                    str(Path(__file__).resolve().parent), self.service.decode("ascii")],
                                   env={"HOME": str(Path.home()), "PATH": "/usr/bin:/bin"},
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, timeout=10)
            self.assertEqual(child.returncode, 0)
        finally:
            vault._operation("remove-fixture")
        self.assertFalse(vault.exists())


if __name__ == "__main__":
    unittest.main()
