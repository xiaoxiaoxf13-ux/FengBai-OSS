"""Two independent execution homes and one controller. Real HTTPS, no model or user data."""
from importlib.util import find_spec
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import project_store as store
from sync_center import SyncCenter
import sync_transport as wire


PROJECT = "ffadeace-bebc-4eab-bdaa-badeabfeacee"


@unittest.skipUnless(find_spec("cryptography"), "install cryptography for optional HTTPS tests")
class SyncCenterTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="fengbai-sync-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        policy = patch.dict("os.environ", {"FENGBAI_AUTO_PUBLISH": "0"})
        policy.start()
        self.addCleanup(policy.stop)
        self.source = self.root / "示例 项目"
        self.source.mkdir()
        manifest = dict(id=PROJECT, name="仅同步的测试项目", entry="main.py")
        (self.source / "project.json").write_text(json.dumps(manifest), encoding="utf-8")
        self.controller = self.center("主控")
        # Let the OS allocate the test port. No pre-existing listener is contacted.
        self.listener = self.controller.hub.start("127.0.0.1", 0)
        self.a, self.b = self.center("甲"), self.center("乙")
        self.first, self.second = self.pair(self.a), self.pair(self.b)
        self.v1 = self.register("one")

    def center(self, label):
        home = self.root / label
        home.mkdir(exist_ok=True)
        instance = SyncCenter(home)
        self.addCleanup(instance.close)
        return instance

    def pair(self, client):
        code = self.controller.hub.invite()["code"]
        peer = client.pair(self.listener["url"], self.listener["pin"], code, client.home.name)
        return peer["id"]

    def register(self, value, target=None):
        # An import at install time would break the test: registration must never run this.
        source = f"raise AssertionError('unexpected execution: {value}')\n"
        (self.source / "main.py").write_text(source, encoding="utf-8")
        return (target or self.controller).store.register(self.source)

    def publish(self, release, *devices):
        self.controller.publish(PROJECT, store.revision(release), list(devices or (self.first,)))

    def target(self, device):
        targets = self.controller.view()["targets"]
        return next(t for t in targets if t["device"] == device and t["project"] == PROJECT)

    def head(self, node):
        with node.store.db() as db:
            return store.latest(db, PROJECT)

    def assert_installed(self, agent, release, allowed=False):
        row = self.head(agent)
        self.assertEqual(store.meta(row), release)
        self.assertEqual(bool(row["allowed"]), allowed)
        self.assertEqual(row["origin"], wire.paired(agent.home)["id"])
        installed = agent.store.checked(row)
        pointer = json.loads((installed.parent / "current.json").read_bytes())
        self.assertEqual(pointer["digest"], release["digest"])
        self.assertEqual(pointer["revision"], release["version"])
        self.assertEqual(agent.store.tasks()[0]["ready"], allowed)

    def test_distribution_is_targeted_and_new_versions_need_fresh_consent(self):
        self.publish(self.v1)
        self.b.pull()
        self.assertEqual(self.b.store.tasks(), [])
        self.a.pull()
        self.assert_installed(self.a, self.v1)
        self.a.store.authorize(PROJECT, store.revision(self.v1), True)
        self.assert_installed(self.a, self.v1, True)
        self.publish(self.v1, self.first, self.second)
        self.a.pull()
        self.b.pull()
        self.assert_installed(self.a, self.v1, True)
        self.assert_installed(self.b, self.v1)
        for device in (self.first, self.second):
            self.assertEqual(self.target(device)["state"], "applied")
        modified = self.register("two")
        self.assertRaises(store.Stale, self.publish, self.v1)
        self.publish(modified)
        self.a.pull()
        self.b.pull()
        self.assert_installed(self.a, modified)
        self.assert_installed(self.b, self.v1)
        self.assertRaises(store.Stale, self.a.store.authorize, PROJECT, store.revision(self.v1), True)

    def test_restart_both_sides_and_fetch_only_latest_target(self):
        host, port = wire._address(self.listener["url"])
        self.controller.listen(host, port)  # Persist the OS-assigned port for restart.
        self.publish(self.v1, self.first, self.second)
        self.a.pull()
        self.a.close()
        self.b.close()
        self.publish(self.register("two"), self.first, self.second)
        final = self.register("three")
        self.publish(final, self.first, self.second)
        self.controller.close()
        self.controller = self.center("主控")
        self.controller.start()
        self.assertEqual(self.controller.hub.info(), self.listener)
        self.a, self.b = self.center("甲"), self.center("乙")
        for node, device in ((self.a, self.first), (self.b, self.second)):
            self.assertEqual(self.target(device)["state"], "pending")
            node.pull()
            self.assert_installed(node, final)
            self.assertEqual(self.target(device)["state"], "applied")
            self.assertNotIn(2, [r["version"] for r in node.store.version_list(PROJECT)])

    def test_local_project_with_same_uuid_is_never_overwritten(self):
        local = self.register("local only", self.a)
        self.publish(self.v1, self.first, self.second)
        self.assertRaises(store.Stale, self.a.pull)
        self.assertEqual(self.target(self.first)["state"], "rejected")
        self.assertEqual(store.meta(self.head(self.a)), local)
        self.assertEqual(self.head(self.a)["origin"], "local")
        self.a.store.checked(self.head(self.a))
        self.b.pull()
        self.assert_installed(self.b, self.v1)
        self.assertRaises(store.Stale, self.b.store.register, self.source)
        self.assertRaises(store.Stale, self.b.publish, PROJECT, store.revision(self.v1), [self.first])

    def test_revoke_rejects_future_downloads_without_removing_old_files(self):
        self.publish(self.v1, self.first, self.second)
        self.a.pull()
        self.publish(self.register("two"), self.first)
        self.controller.revoke(self.first)
        self.assertRaises(wire.TransportError, self.a.pull)
        self.assertEqual(self.target(self.first)["state"], "revoked")
        self.assert_installed(self.a, self.v1)
        self.assertRaises(store.Stale, self.publish, store.meta(self.head(self.controller)), self.first)
        self.b.pull()
        self.assert_installed(self.b, self.v1)

    def test_duplicate_receipts_and_interrupted_report_delivery(self):
        self.publish(self.v1)
        self.a.pull()
        receipt = dict(self.v1, action="receipt", state="applied")
        for _ in range(2):
            self.assertTrue(wire.request(self.a.home, receipt)["accepted"])
        self.assertEqual(self.target(self.first)["state"], "applied")
        self.assertEqual(len(self.a.store.version_list(PROJECT)), 1)
        self.a.store.authorize(PROJECT, store.revision(self.v1), True)
        rid = "1" * 32
        result = dict(status="success", repaired=False, tests=0, message="private sentinel")
        self.a.record(self.head(self.a), rid, result)
        self.assertEqual(self.a.view()["queued"], 1)
        # The controller commits the report, but its reply gets lost. Retry after restart.
        reply = wire.request(self.a.home, dict(self.v1, action="report", id=rid, result=result))
        self.assertTrue(reply["accepted"])
        self.a.close()
        self.a = self.center("甲")
        self.assertEqual(self.a.view()["queued"], 1)
        self.a.pull()
        self.assertEqual(self.a.view()["queued"], 0)
        reports = self.controller.view()["reports"]
        self.assertEqual(len(reports), 1)
        self.assertEqual((reports[0]["id"], reports[0]["device"]), (rid, self.first))
        self.assertNotIn("private sentinel", json.dumps(reports))
        self.publish(self.register("two"))
        self.assertTrue(wire.request(self.a.home, receipt)["stale"])
        self.assertEqual(self.target(self.first)["state"], "pending")

    def test_rollback_is_an_explicit_new_release(self):
        self.publish(self.v1)
        self.a.pull()
        v2 = self.register("two")
        self.publish(v2)
        self.a.pull()
        self.a.store.authorize(PROJECT, store.revision(v2), True)
        self.assertRaises(store.Stale, self.a.store.restore, PROJECT, store.revision(v2), 1)
        restored = self.controller.store.restore(PROJECT, store.revision(v2), 1)
        self.assertEqual(restored, dict(self.v1, version=3))
        self.a.pull()
        self.assert_installed(self.a, v2, True)
        self.publish(restored)
        self.a.pull()
        self.assert_installed(self.a, restored)
        self.assertIn("two", (self.source / "main.py").read_text(encoding="utf-8"))
        self.assertEqual([r["version"] for r in self.a.store.version_list(PROJECT)], [3, 2, 1])

    def test_wrong_package_rejected_and_previous_release_stays_current(self):
        self.publish(self.v1)
        self.a.pull()
        previous = self.head(self.controller)["package"]
        second = self.register("two")
        self.publish(second)
        # Simulate a storage mismatch: a well-formed but incorrect package for this target.
        with self.controller.store.db(True) as db:
            db.execute("UPDATE releases SET package=? WHERE project=? AND version=2", (previous, PROJECT))
        self.assertRaises(store.Stale, self.a.pull)
        self.assertEqual(self.target(self.first)["state"], "rejected")
        self.assert_installed(self.a, self.v1)
        self.assertFalse((self.a.store.root / PROJECT / second["digest"]).exists())


if __name__ == "__main__":
    unittest.main()
