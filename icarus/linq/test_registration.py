"""Project permissions only change after a matching local authentication."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_boundaries as fixtures
import phone_store


@unittest.skipUnless(sys.platform == "darwin", "APFS data volume")
class Registration(unittest.TestCase):
    def setUp(self):
        self.phone = fixtures.ApprovalBoundaries()
        self.addCleanup(self.phone.doCleanups)
        self.phone.setUp()
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        (self.root/".git").mkdir(mode=0o700)
        self.store = self.phone.store
        self.identity = phone_store.project_identity("sample", self.root)
        self.identity["device"] += 1
        self.key = self.store.put("project", self.identity)
        self.volume = self.enterContext(patch.object(phone_store, "_data_volume", return_value="one"))
        self.enterContext(patch("builtins.print"))

    def test_refresh_only_after_auth_and_reject_different_volume(self):
        with self.assertRaises(ValueError):
            self.store.root("sample")
        auth = Mock()
        phone_store.refresh(self.store, "sample", auth)
        auth.assert_called_once()
        self.assertEqual(self.store.root("sample"), self.root)
        self.assertEqual(self.store.roots()["sample"]["volume"], "one")
        self.volume.return_value = "two"
        with self.assertRaises(ValueError):
            self.store.root("sample")

    def test_cancellation_preserves_original_registration(self):
        with self.assertRaises(ValueError):
            phone_store.refresh(self.store, "sample", Mock(side_effect=ValueError("cancelled")))
        self.assertEqual(self.store.roots()["sample"], self.identity)

    def test_new_checkout_or_git_folder_does_not_inherit_access(self):
        phone_store.refresh(self.store, "sample", Mock())
        (self.root/".git").rename(self.root/"previous")
        (self.root/".git").mkdir(mode=0o700)
        with self.assertRaises(ValueError):
            self.store.root("sample")
        auth = Mock()
        with self.assertRaises(ValueError):
            phone_store.refresh(self.store, "sample", auth)
        auth.assert_not_called()

    def test_concurrent_registration_change_wins(self):
        def change():
            self.store.put("project", dict(self.identity, inode=0), replace=self.key)
        with self.assertRaises(ValueError):
            phone_store.refresh(self.store, "sample", change)
        self.assertEqual(self.store.roots()["sample"]["inode"], 0)
