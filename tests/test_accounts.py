"""Account tests use only temporary folders and synthetic envelopes."""
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import tempfile
import unittest

import account_store as store


def random_field(n):
    return b64encode(os.urandom(n)).decode("ascii")


def envelope(rev=0, token=""):
    return dict(rev=rev, token=token, nextToken=random_field(32),
                iv=random_field(12), salt=random_field(16), blob=random_field(150))


class AccountStoreTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "test vault #1"
        self.home.mkdir()
        self.file = self.home / "accounts.sqlite3"

    def test_read_does_not_initialize(self):
        self.assertEqual(store.read_vault(self.home), {"rev": 0})
        self.assertFalse(self.file.exists())

    def test_separate_vaults(self):
        first = envelope()
        self.assertEqual(store.save_vault(self.home, first), {"rev": 1})
        self.assertEqual(store.read_vault(self.home), dict(
            rev=1, iv=first["iv"], salt=first["salt"], blob=first["blob"]))
        self.assertNotIn(first["nextToken"].encode(), self.file.read_bytes())
        self.assertEqual(store.read_vault(self.home.parent), {"rev": 0})

    def test_changed_vault(self):
        first = envelope()
        store.save_vault(self.home, first)
        for stale in [envelope(), envelope(1, random_field(32))]:
            with self.assertRaises(LookupError):
                store.save_vault(self.home, stale)
        second = envelope(1, first["nextToken"])
        self.assertEqual(store.save_vault(self.home, second), {"rev": 2})
        with self.assertRaises(LookupError):
            store.save_vault(self.home, envelope(2, first["nextToken"]))
        self.assertEqual(store.read_vault(self.home)["blob"], second["blob"])

    def test_racing_updates(self):
        first = envelope()
        store.save_vault(self.home, first)

        def write(body):
            try:
                store.save_vault(self.home, body)
                return body["blob"]
            except LookupError:
                return None

        versions = [envelope(1, first["nextToken"]) for _ in range(2)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            saved = list(filter(None, pool.map(write, versions)))
        self.assertEqual(saved, [store.read_vault(self.home)["blob"]])

    def test_reject_malformed_and_extra_fields(self):
        for extra in [dict(password="fake"), dict(blob="plain"), dict(iv=""),
                      dict(rev=-1), dict(rev=False), dict(salt="test"), dict(token="x"),
                      dict(nextToken=random_field(31)), dict(blob=random_field(15))]:
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                store.save_vault(self.home, {**envelope(), **extra})
        self.assertFalse(self.file.exists())

    def test_missing_vault_does_not_get_recreated_by_stale_save(self):
        with self.assertRaises(LookupError):
            store.save_vault(self.home, envelope(1, random_field(32)))
        self.assertFalse(self.file.exists())

    def test_reused_write_token(self):
        first = envelope()
        store.save_vault(self.home, first)
        update = envelope(1, first["nextToken"])
        update["nextToken"] = update["token"]
        with self.assertRaises(ValueError):
            store.save_vault(self.home, update)
        self.assertEqual(store.read_vault(self.home)["rev"], 1)
