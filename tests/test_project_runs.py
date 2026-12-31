"""Project/runner/reviewer integration. Real local jobs, stubbed models and transport."""
import json
from pathlib import Path
import shutil
import tempfile
import time
import unittest
from unittest.mock import patch

import managed
import model_provider as ai
import project_runs
import project_store as releases
import sync_transport as wire
from workbench import Conflict, Workbench


class ProjectRunTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="fengbai-projects-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "测试 目录"
        self.mock(ai, "_request", side_effect=AssertionError("unexpected provider request"))
        self.provider = self.mock(ai, "describe", return_value={"enabled": True, "provider": "stub"})
        self.propose = self.mock(ai, "propose", return_value='total += row["units"]')
        self.review = self.mock(ai, "review", return_value=True)
        self.request = self.mock(wire, "request", side_effect=AssertionError("unexpected network call"))
        self.app = self.workbench("主控")
        self.center = self.app.center
        self.store = self.center.store

    def mock(self, obj, field, **kwargs):
        mock = patch.object(obj, field, **kwargs)
        self.addCleanup(mock.stop)
        return mock.start()

    def workbench(self, name):
        # No listener, polling or scheduler threads. Advance review/pull explicitly.
        instance = Workbench(self.root / name)
        instance.center.auto = True
        self.addCleanup(instance.close)
        return instance

    def run_release(self, app, release):
        rid = app.launch("proj-" + release["project"], releases.revision(release))
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            run = app.history()["rows"][0]
            self.assertEqual(run["id"], rid)
            if run["status"] != "running":
                self.assertEqual(run["status"], run["detail"]["status"])
                return run
            time.sleep(0.03)
        self.fail("project execution timed out")

    def result(self, rid):
        return next(r for r in self.center.view()["reports"] if r["id"] == rid)

    def head(self, project):
        with self.store.db() as db:
            return releases.latest(db, project)

    def repaired(self):
        old = self.store.register(releases.SAMPLE, sample=True)
        run = self.run_release(self.app, old)
        detail = run["detail"]
        self.assertTrue(detail["validated"] and detail["repaired"] and detail["invoked"])
        self.assertEqual((detail["completed"], detail["reused"], detail["tests"]), (3, 2, 3))
        self.assertEqual(self.result(run["id"])["review"], "pending")
        self.assertEqual(self.head(old["project"])["version"], 1)
        self.review.assert_not_called()
        return old, run

    def test_auto_publish_verifies_again_then_next_run_skips_model(self):
        old, run = self.repaired()
        original = self.store.checked(self.head(old["project"]))
        with patch.object(managed, "verify", wraps=managed.verify) as independent:
            project_runs.review_next(self.center)
            independent.assert_called_once_with(original, run["detail"]["patch"])
        self.review.assert_called_once()
        self.assertEqual(self.review.call_args.args[0]["after"], self.propose.return_value)
        self.assertEqual(self.result(run["id"])["review"], "published")
        new = self.head(old["project"])
        self.assertEqual(new["version"], 2)
        self.assertNotEqual(new["digest"], old["digest"])
        self.assertIn(b'row["quantity"]', (original / managed.JOB).read_bytes())
        self.assertIn(b'row["units"]', (self.store.checked(new) / managed.JOB).read_bytes())
        self.assertRaises(Conflict, self.app.launch, "proj-" + old["project"], releases.revision(old))
        fresh = self.run_release(self.app, new)
        self.assertEqual(fresh["status"], "success")
        detail = fresh["detail"]
        self.assertTrue(detail["validated"])
        self.assertFalse(detail["invoked"] or detail["repaired"] or detail["reused"])
        self.assertEqual(self.result(fresh["id"])["review"], "none")
        project_runs.review_next(self.center)
        self.propose.assert_called_once()
        self.review.assert_called_once()
        self.assertEqual(len(self.store.version_list(old["project"])), 2)

    def test_deny_leaves_successful_execution_separate_from_publication(self):
        old, run = self.repaired()
        self.review.return_value = False
        project_runs.review_next(self.center)
        project_runs.review_next(self.center)
        self.review.assert_called_once()
        self.assertEqual(self.result(run["id"])["review"], "denied")
        self.assertEqual(releases.meta(self.head(old["project"])), old)
        self.assertEqual(self.app.history()["rows"][0]["status"], "success")

    def test_version_drift_during_review_does_not_overwrite_new_import(self):
        old, run = self.repaired()
        draft = self.root / "开发副本"
        shutil.copytree(releases.SAMPLE, draft)
        with (draft / "validation.py").open("a", encoding="utf-8") as f:
            f.write("\n# intentional local edit\n")
        imported = []

        def change_baseline(context):
            imported.append(self.store.register(draft))
            return True

        self.review.side_effect = change_baseline
        project_runs.review_next(self.center)
        self.assertEqual(self.result(run["id"])["review"], "stale")
        self.assertEqual(len(imported), 1)
        self.assertEqual(releases.meta(self.head(old["project"])), imported[0])
        self.assertEqual(imported[0]["version"], 2)

    def test_offline_worker_reports_after_restart_then_receives_verified_release(self):
        node, other = "worker-a", "worker-b"
        self.mock(self.center, "active_ids", return_value={node, other})
        self.mock(wire, "paired", return_value={"id": node})
        old = self.store.register(releases.SAMPLE, sample=True)
        project = old["project"]
        self.center.publish(project, releases.revision(old), [node])

        def deliver(home, payload):
            return self.center.exchange(node, payload)

        self.request.side_effect = deliver
        worker = self.workbench("执行机")
        worker.center.pull()
        self.assertRaises(Conflict, worker.launch, "proj-" + project, releases.revision(old))
        worker.center.store.authorize(project, releases.revision(old), True)
        self.request.side_effect = ConnectionError("offline")
        run = self.run_release(worker, old)
        self.assertTrue(run["detail"]["repaired"])
        self.assertRaises(ConnectionError, worker.center.pull)
        self.assertEqual(worker.center.view()["queued"], 1)
        self.assertFalse(self.center.view()["reports"])
        worker.close()

        worker = self.workbench("执行机")
        self.assertEqual(worker.center.view()["queued"], 1)

        def lose_reply(home, payload):
            deliver(home, payload)
            raise ConnectionError("acknowledgement lost")

        self.request.side_effect = lose_reply
        self.assertRaises(ConnectionError, worker.center.pull)
        self.assertEqual(worker.center.view()["queued"], 1)
        self.request.side_effect = deliver
        worker.center.pull()
        self.assertEqual(worker.center.view()["queued"], 0)
        self.assertEqual(len(self.center.view()["reports"]), 1)
        report = self.result(run["id"])
        self.assertEqual((report["device"], report["review"]), (node, "pending"))
        self.assertNotIn("message", report["result"])
        self.assertNotIn("source", report["result"]["patch"])
        project_runs.review_next(self.center)
        self.assertEqual(self.result(run["id"])["review"], "published")
        self.assertIsNone(self.center.exchange(other, {"action": "poll"})["offer"])
        worker.center.pull()
        updated = worker.center.store.tasks()[0]
        self.assertEqual(updated["number"], 2)
        self.assertFalse(updated["ready"])
        self.assertEqual(updated["digest"], self.head(project)["digest"])
        self.propose.assert_called_once()
        self.review.assert_called_once()

    def test_model_failure_never_replaced_by_preset(self):
        old = self.store.register(releases.SAMPLE, sample=True)
        self.propose.side_effect = ai.ModelError("private diagnostic")
        run = self.run_release(self.app, old)
        self.assertEqual(run["status"], "failed")
        self.assertTrue(run["detail"]["invoked"])
        self.assertNotIn("private diagnostic", json.dumps(run))
        self.assertNotIn("patch", run["detail"])
        self.assertEqual(self.result(run["id"])["review"], "none")
        project_runs.review_next(self.center)
        self.review.assert_not_called()
        self.assertEqual(releases.meta(self.head(old["project"])), old)

    def test_once_project_failure_does_not_retry_side_effect(self):
        folder = self.root / "once"
        folder.mkdir()
        info = dict(id="42cebbdf-ec7e-43d6-8bcc-a37f3a2458e3", name="单次执行",
                    entry="main.py", fengbai={"mode": "once"})
        (folder / "project.json").write_text(json.dumps(info), encoding="utf-8")
        (folder / "main.py").write_text(
            "with open('calls.txt', 'a', encoding='utf-8') as log:\n"
            "    log.write('X')\n"
            "raise KeyError('private diagnostic')\n", encoding="utf-8")
        release = self.store.register(folder)
        run = self.run_release(self.app, release)
        self.assertEqual(run["status"], "failed")
        self.assertNotEqual(run["detail"]["exit_code"], 0)
        self.assertNotIn("private diagnostic", json.dumps(run))
        self.assertEqual(self.result(run["id"])["review"], "none")
        copies = list((self.app.runs / run["id"]).rglob("calls.txt"))
        self.assertEqual([path.read_bytes() for path in copies], [b"X"])
        self.assertFalse((folder / "calls.txt").exists())
        self.propose.assert_not_called()
        self.review.assert_not_called()


if __name__ == "__main__":
    unittest.main()
