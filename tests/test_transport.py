"""Private loopback fixtures only. No installed listener or credentials required."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import sync_transport as tx


class AddressTests(unittest.TestCase):
    def test_private_ipv4_only(self):
        for url in ("http://127.0.0.1:443", "https://example.invalid:1234", "https://0.0.0.0:22",
                    "https://127.0.0.1:99999", "https://127.0.0.1:33/a", "https://[::1]:443",
                    "https://169.254.1.2:8443", "https://203.0.113.2:443"):
            self.assertRaises(tx.TransportError, tx._address, url)
        self.assertEqual(tx._address("https://10.1.2.3:8000"), ("10.1.2.3", 8000))

    def test_off_by_default_and_optional_dependency(self):
        with tempfile.TemporaryDirectory() as path:
            home = Path(path)
            hub = tx.Hub(home, None)
            self.assertFalse(hub.info()["active"])
            self.assertEqual(hub.devices(), [])
            self.assertRaises(tx.TransportError, hub.invite)
            self.assertRaises(tx.TransportError, hub.start, "0.0.0.0", 0)
            self.assertRaises(tx.TransportError, tx.request, home, {})
            self.assertFalse(list(home.iterdir()))
            with patch.dict("sys.modules", {"cryptography": None}):
                self.assertRaisesRegex(tx.TransportError, "cryptography", hub.start, "127.0.0.1", 0)
            self.assertFalse(hub.info()["active"])


@unittest.skipUnless(importlib.util.find_spec("cryptography"), "install cryptography for optional LAN tests")
class TransportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="fengbai-tls-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.home = self.root / "主控"
        self.agent = self.root / "执行端"
        self.calls = []
        self.hub = tx.Hub(self.home, self.receive)
        self.addCleanup(self.hub.stop)
        self.info = self.hub.start("127.0.0.1", 0)

    def receive(self, device, data):
        self.calls.append(device)
        return dict(device=device, body=data)

    def pair(self, code=None, agent=None, name="执行端 A"):
        return tx.pair(agent or self.agent, self.info["url"], self.info["pin"],
                       code or self.hub.invite()["code"], name)

    def test_wrong_pin_never_sends_invitation_or_token(self):
        invitation = self.hub.invite()
        with patch.object(tx.http.client.HTTPSConnection, "request") as send:
            self.assertRaisesRegex(tx.TransportError, "指纹", tx.pair, self.agent, self.info["url"],
                                   "0" * 64, invitation["code"], "test")
            self.assertRaisesRegex(tx.TransportError, "指纹", tx._post, self.info["url"],
                                   "0" * 64, "/v1/exchange", {}, "test")
            send.assert_not_called()
        self.assertEqual(self.hub.devices(), [])
        self.pair(invitation["code"])

    def test_single_use_race(self):
        code = self.hub.invite()["code"]

        def attempt(index):
            try:
                return self.pair(code, self.root / str(index), f"device {index}")
            except tx.TransportError:
                return None

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(attempt, range(4)))
        self.assertEqual(sum(bool(r) for r in results), 1)
        self.assertEqual(len(self.hub.devices()), 1)

    def test_expiry_and_unused_code_does_not_survive_stop(self):
        stale = self.hub.invite()
        with patch("sync_transport.time.time", return_value=stale["expires"] + 1):
            self.assertRaisesRegex(tx.TransportError, "配对码", self.pair, stale["code"])
        outstanding = self.hub.invite()
        self.hub.stop()
        self.info = self.hub.start("127.0.0.1", 0)
        self.assertRaisesRegex(tx.TransportError, "配对码", self.pair, outstanding["code"])

    def test_pin_persistence_and_authorized_identity(self):
        previous = self.pair()
        self.assertEqual(tx.paired(self.agent), previous)
        old_pin = self.info["pin"]
        port = tx._address(previous["url"])[1]
        self.hub.stop()
        self.hub = tx.Hub(self.home, self.receive)
        self.addCleanup(self.hub.stop)
        self.assertEqual(self.hub.start("127.0.0.1", port)["pin"], old_pin)
        payload = dict(device="untrusted body identity", value="确认")
        response = tx.request(self.agent, payload)
        self.assertEqual(response, dict(device=previous["id"], body=payload))
        self.assertEqual(self.calls, [previous["id"]])
        self.assertGreater(self.hub.devices()[0]["last_seen"], 0)

    def test_revoke_and_repair(self):
        device = self.pair()
        self.assertRaises(tx.TransportError, self.pair)
        self.assertRaises(tx.TransportError, self.pair, None, self.root / "other")
        self.hub.revoke(device["id"])
        self.assertTrue(self.hub.devices()[0]["revoked"])
        self.assertRaisesRegex(tx.TransportError, "撤销", tx.request, self.agent, {})
        self.assertRaisesRegex(tx.TransportError, "撤销", tx.request, self.agent,
                               {"pending": "x" * (1024 * 1024)})
        self.assertFalse(self.calls)
        tx.unpair(self.agent)
        self.assertIsNone(tx.paired(self.agent))
        self.assertNotEqual(self.pair()["id"], device["id"])

    def test_only_digest_on_hub(self):
        invitation = self.hub.invite()
        public = self.pair(invitation["code"])
        secret = tx._read(self.agent)["token"].encode()
        raw = (self.home / "private" / "sync" / "hub.sqlite3").read_bytes()
        self.assertIn(hashlib.sha256(secret).hexdigest().encode(), raw)
        self.assertNotIn(secret, raw)
        self.assertNotIn(invitation["code"].encode(), raw)
        self.assertNotIn(secret, json.dumps([public, self.hub.devices()]).encode())

    def test_size_and_body_checks(self):
        self.pair()
        self.assertRaises(tx.TransportError, tx.request, self.agent, [])
        self.assertRaises(tx.TransportError, tx.request, self.agent, {"large": "x" * tx.LIMIT})
        self.assertFalse(self.calls)
        self.assertEqual(tx.request(self.agent, {"test": 1})["body"], {"test": 1})


if __name__ == "__main__":
    unittest.main()
