"""Loopback integration tests. Never contact an installed workbench or its data."""
from datetime import datetime, timedelta
from http.client import HTTPConnection
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import jobs
from server import Server
from workbench import VERSION, Workbench


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="fengbai-http-")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve() / "工作台 测试"
        self.app = Workbench(self.home)
        self.addCleanup(self.app.close)
        # The scheduler is advanced explicitly. No dependence on the wall clock.
        self.server = Server(0, self.app)
        self.addCleanup(self.server.server_close)
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.token = self.get("/api/state")["token"]

    def request(self, method, path, status, body=None, headers=None):
        conn = HTTPConnection(*self.server.server_address, timeout=5)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            res = conn.getresponse()
            data = res.read()
            self.assertEqual(res.status, status, (method, path, res.status))
            self.assertEqual(res.getheader("Cache-Control"), "no-store")
            return json.loads(data)
        finally:
            conn.close()

    def get(self, path, status=200, **headers):
        return self.request("GET", path, status, headers=headers)

    def post(self, path, data, status=200, **overrides):
        headers = {"Origin": self.server.origin, "Sec-Fetch-Site": "same-origin",
                   "X-FengBai-Token": self.token, "Content-Type": "application/json"}
        for name, value in overrides.items():
            if value is None:
                headers.pop(name, None)
            else:
                headers[name] = value
        return self.request("POST", path, status, json.dumps(data).encode(), headers)

    def wait_for_idle(self):
        until = time.monotonic() + 15
        while time.monotonic() < until:
            state = self.get("/api/state")
            if state["active"] == 0:
                return state
            time.sleep(0.03)
        self.fail("test workbench did not become idle")

    def test_local_state_and_routes(self):
        health = self.get("/api/health")
        self.assertEqual(health["mode"], "local")
        self.assertEqual(health["version"], VERSION)
        self.assertEqual(health["app"], "FengBai-OSS")
        self.assertNotIn("token", health)
        self.assertNotIn(self.server.shutdown_key, json.dumps(health))
        state = self.get("/api/tasks", Origin=self.server.origin)
        self.assertEqual({t["id"] for t in state["tasks"]}, {"repair", "sample"})
        self.assertEqual(state["runs"], [])
        self.assertEqual(len(state["days"]), 7)
        devices = self.get("/api/devices")
        self.assertEqual(devices["devices"], [])
        self.assertFalse(devices["devicesPending"])
        self.get("/workbench.sqlite3", 404)
        self.get("/server.py", 404)
        self.get("/api/history?page=0", 400)
        self.get("/api/history?page=bad", 400)

    def test_origin_token_and_parameter_checks(self):
        other_origin = "http://localhost:1"  # Header only. Connections always use the fixture.
        for headers in ({"Host": "localhost:1"}, {"Origin": other_origin},
                        {"Sec-Fetch-Site": "cross-site"}):
            self.get("/api/state", 403, **headers)
        run = dict(task="sample", revision="1")
        for headers in ({"Origin": other_origin}, {"Origin": None},
                        {"Sec-Fetch-Site": "cross-site"}, {"X-FengBai-Token": None},
                        {"X-FengBai-Token": "wrong"}, {"Content-Type": "text/plain"}):
            self.post("/api/run", run, 403, **headers)
        self.post("/api/stop", {}, 403)  # A browser token cannot shut down the service.
        self.post("/api/run", dict(run, path="extra.py"), 400)
        self.post("/api/run", dict(run, revision=1), 400)
        self.post("/api/run", dict(run, revision="0"), 409)
        self.post("/api/run", dict(run, task="unknown"), 409)
        self.post("/api/run", {"task": "x" * 2200}, 413)
        self.post("/api/resume", {"id": "malformed"}, 400)
        self.post("/api/schedule", dict(run, at="24:00"), 400)
        self.post("/api/schedule", dict(run, at="09:00", extra="x"), 400)
        self.post("/api/schedule", dict(run, at="09:00", task="repair"), 400)
        self.assertEqual(self.get("/api/state")["total"], 0)

    def test_repair_history_and_repeated_resume(self):
        rid = self.post("/api/run", dict(task="repair", revision="1"), 202)["id"]
        initial = self.wait_for_idle()
        self.assertEqual(initial["total"], 1)
        run = initial["runs"][0]
        self.assertEqual((run["id"], run["status"], run["trigger"]), (rid, "needs_fix", "manual"))
        self.assertFalse(run["detail"]["validated"])
        self.assertEqual(self.get("/api/history?status=needs_fix")["count"], 1)
        self.assertEqual(self.post("/api/resume", {"id": rid}, 202)["id"], rid)
        final = self.wait_for_idle()
        self.assertEqual(final["total"], 1)
        self.post("/api/resume", {"id": rid}, 409)
        history = self.get("/api/history?task=repair&status=success&page=1")
        self.assertEqual(history["count"], 1)
        row = history["rows"][0]
        self.assertEqual(row["id"], rid)
        self.assertTrue(row["ended"])
        self.assertEqual(row["detail"]["reused"], 2)
        self.assertEqual(row["detail"]["total"], 20)
        self.assertTrue(row["detail"]["validated"])
        self.assertEqual(self.get("/api/history?status=needs_fix")["count"], 0)
        self.assertEqual(self.get("/api/history?task=sample")["rows"], [])
        self.assertEqual(self.get("/api/history?page=2")["rows"], [])

    def test_daily_once_per_day_and_disable(self):
        self.get("/api/history?page=1&page=2", 400)
        self.get("/api/history?unexpected=1", 400)
        plan = dict(task="sample", revision="1", at="08:15")
        moment = datetime(2030, 1, 1, 8, 15)
        self.post("/api/schedule", plan)
        self.app.tick(moment - timedelta(minutes=1))
        self.assertEqual(self.get("/api/state")["total"], 0)
        self.app.tick(moment)
        first = self.wait_for_idle()["runs"][0]
        self.assertEqual((first["trigger"], first["status"]), ("daily", "success"))
        self.assertEqual(first["detail"]["reused"], 0)
        self.post("/api/schedule", dict(plan, revision="old", at=""), 409)
        self.post("/api/schedule", dict(plan, at=""))
        self.post("/api/schedule", plan)
        self.app.tick(moment + timedelta(seconds=42))
        self.assertEqual(self.get("/api/state")["total"], 1)
        self.app.tick(moment + timedelta(days=1))
        self.assertEqual(self.wait_for_idle()["total"], 2)
        self.post("/api/schedule", dict(plan, at=""))
        self.app.tick(moment + timedelta(days=2))
        self.assertEqual(self.get("/api/state")["total"], 2)

    def test_local_script_requires_fresh_approval_and_schedule(self):
        script = self.home.parent / "示例 任务.py"
        script.write_text("print('old version')\n", encoding="utf-8")
        old = jobs.register(self.home, script, "本地测试")
        plan = dict(task=old["id"], revision=old["revision"], at="12:34")
        self.post("/api/schedule", plan)
        script.write_text("print('local-output-only')\n", encoding="utf-8")
        self.post("/api/run", dict(task=old["id"], revision=old["revision"]), 409)
        latest = jobs.register(self.home, script, "本地测试")
        self.assertNotEqual(latest["revision"], old["revision"])
        self.post("/api/schedule", plan, 409)
        moment = datetime(2030, 1, 1, 12, 34)
        self.app.tick(moment)
        state = self.get("/api/state")
        self.assertEqual(state["total"], 0)
        task = next(t for t in state["tasks"] if t["id"] == latest["id"])
        self.assertEqual(task["at"], "")
        self.post("/api/schedule", dict(plan, revision=latest["revision"]))
        self.app.tick(moment + timedelta(days=1))
        state = self.wait_for_idle()
        row = state["runs"][0]
        self.assertEqual((row["status"], row["detail"]["exit_code"]), ("success", 0))
        self.assertEqual(row["trigger"], "daily")
        log = self.home / "runs" / row["id"] / "output.log"
        self.assertEqual(log.read_text(encoding="utf-8").strip(), "local-output-only")
        self.assertNotIn("local-output-only", json.dumps(state))
        self.assertNotIn(script.name, json.dumps(state, ensure_ascii=False))
        self.get(f"/runs/{row['id']}/output.log", 404)

    def test_busy_task_rejects_duplicates_and_shutdown(self):
        entered, release = threading.Event(), threading.Event()

        def pause(_folder):
            entered.set()
            return {"status": "success" if release.wait(8) else "failed"}

        with patch("workbench.demo.run_clean", pause):
            data = dict(task="sample", revision="1")
            try:
                self.post("/api/run", data, 202)
                self.assertTrue(entered.wait(3))
                self.post("/api/run", data, 409)
                self.post("/api/stop", {}, 409, **{"X-FengBai-Token": self.server.shutdown_key})
            finally:
                release.set()
            self.assertEqual(self.wait_for_idle()["total"], 1)
        self.assertFalse(self.app.stopping.is_set())


if __name__ == "__main__":
    unittest.main()
