"""Comprehensive tests for FengBai v0.3.0-alpha.1 features (zero network/cloud calls)."""
from datetime import datetime, timedelta
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import find_spec
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import challenge
import fb_package
import fengbai_sdk
import managed
import managed_worker
import model_provider as ai
import project_store as releases
from server import Server
from sync_center import SyncCenter
import sync_transport as wire
from workbench import VERSION, Workbench


class V03FeaturesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="fengbai-v03-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "home"
        self.home.mkdir()

    def test_version_bumped(self):
        self.assertEqual(VERSION, "0.3.0-alpha.1")

    def test_dpapi_saved_ai_config_never_exposes_key(self):
        secret = "sk-test-secret-0123456789abcdef"
        seen = []

        class MockAI(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                seen.append((self.headers.get("Authorization"), body["model"]))
                payload = json.dumps({"choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        with ThreadingHTTPServer(("127.0.0.1", 0), MockAI) as httpd:
            t = threading.Thread(target=httpd.serve_forever, args=(0.02,), daemon=True)
            t.start()
            try:
                url = f"http://127.0.0.1:{httpd.server_port}/v1/chat/completions"
                # Test unsaved draft first
                probe = ai.test_model(self.home, {"provider": "openai", "url": url, "model": "demo-model", "apiKey": secret})
                self.assertTrue(probe["ok"])
                self.assertFalse((self.home / "private" / "ai_config.json").exists())

                status = ai.save_config(self.home, {"provider": "openai", "url": url, "model": "demo-model", "apiKey": secret})
                self.assertTrue(status["enabled"] and status["hasKey"])
                self.assertEqual(status["source"], "saved")
                self.assertNotIn(secret, json.dumps(status))
                raw_disk = (self.home / "private" / "ai_config.json").read_text(encoding="utf-8")
                if os.name == "nt":
                    self.assertNotIn(secret, raw_disk)

                # Describe keeps legacy exact keys
                self.assertEqual(ai.describe(self.home), {"enabled": True, "provider": "openai", "model": "demo-model"})

                # Keep stored key on update
                ai.save_config(self.home, {"provider": "openai", "url": url, "model": "demo-model-2", "keepKey": True})
                probe2 = ai.test_model(self.home, {"provider": "openai", "url": url, "model": "demo-model-2", "keepKey": True})
                self.assertTrue(probe2["ok"])
                self.assertEqual(seen[-1], ("Bearer " + secret, "demo-model-2"))

                cleared = ai.clear_config(self.home)
                self.assertFalse(cleared["hasKey"])
            finally:
                httpd.shutdown()
                t.join()

    def test_zero_pii_skeleton_strips_raw_values_and_dynamic_keys(self):
        sample = [
            {
                "schema": 2,
                "name": "SENSITIVE_CUSTOMER_NAME",
                "amount_str": "987654",
                "13800138000": "PRIVATE_PHONE_DATA",
                "0123456789abcdef0123": {"secret_val": 42.5},
                "empty": "",
                "flag": True,
                "nothing": None,
                "nested": {"units": 13},
            }
        ]
        sk = managed_worker.extract_skeleton(sample)
        text = json.dumps(sk, ensure_ascii=False)
        for leak in ("SENSITIVE_CUSTOMER_NAME", "987654", "13800138000", "PRIVATE_PHONE_DATA",
                     "0123456789abcdef0123", "42.5", "13"):
            self.assertNotIn(leak, text)
        self.assertEqual(sk[0]["amount_str"], "num_str")
        self.assertEqual(sk[0]["name"], "str")
        self.assertEqual(sk[0]["empty"], "empty_str")
        self.assertEqual(sk[0]["flag"], "bool")
        self.assertEqual(sk[0]["nothing"], "null")
        self.assertEqual(sk[0]["<dynamic_key>"], {"secret_val": "float"})
        self.assertEqual(sk[0]["nested"], {"units": "int"})

    def test_genexpr_silent_assertion_and_immutable_validation(self):
        # Single-file script with generator expression, silent .get('quantity', 0), and assert-style validator
        script = self.root / "gen_silent.py"
        script.write_text(
            "from fengbai_sdk import step, healable, validate\n\n"
            "@step\n"
            "def load_rows():\n"
            "    return [{'schema': 1, 'count': 7}, {'schema': 2, 'units': 13}]\n\n"
            "@healable\n"
            "def total_qty(rows):\n"
            "    return sum(r.get('quantity', 0) if r['schema'] == 2 else r['count'] for r in rows)\n\n"
            "@validate\n"
            "def check(rows, total):\n"
            "    assert len(rows) == 2 and total > 7\n",
            encoding="utf-8",
        )
        proj = self.root / "compiled"
        info = fengbai_sdk.compile_decorator_project(script, proj)
        self.assertTrue(info["inspection"]["readyForAutoHeal"])
        run_dir = self.root / "run1"
        run_dir.mkdir()
        fixed_fn = (
            "def transform(rows):\n"
            "    return sum(r.get('units', 0) if r['schema'] == 2 else r['count'] for r in rows)"
        )
        ask = Mock(return_value=fixed_fn)
        res = managed.run(proj, run_dir, ask)
        self.assertEqual(res["status"], "success", res)
        self.assertTrue(res["repaired"] and res["validated"])
        self.assertEqual(res["patch"]["error"], "ValidationError")
        self.assertIn("schema", ask.call_args.args[0])
        self.assertEqual(res["reused"], 1)
        # Ensure raw number 13 never entered the prompt skeleton
        self.assertNotIn("13", json.dumps(res["schema"]))

    def test_genexpr_keyerror_repair(self):
        script = self.root / "gen_err.py"
        script.write_text(
            "from fengbai_sdk import step, healable, validate\n\n"
            "@step\n"
            "def load_rows():\n"
            "    return [{'schema': 1, 'count': 7}, {'schema': 2, 'units': 13}]\n\n"
            "@healable\n"
            "def total_qty(rows):\n"
            "    return sum(r['quantity'] if r['schema'] == 2 else r['count'] for r in rows)\n\n"
            "@validate\n"
            "def check(rows, total):\n"
            "    assert total == 20\n",
            encoding="utf-8",
        )
        proj = self.root / "compiled_err"
        fengbai_sdk.compile_decorator_project(script, proj)
        run_dir = self.root / "run_err"
        run_dir.mkdir()
        ask = Mock(return_value="return sum(r['units'] if r['schema'] == 2 else r['count'] for r in rows)")
        res = managed.run(proj, run_dir, ask)
        self.assertEqual(res["status"], "success", res)
        self.assertEqual(res["patch"]["error"], "KeyError")

    def test_static_inspector_never_executes_top_level_code(self):
        marker = self.root / "should_not_exist"
        code = (
            "import json\n"
            "import nonexistent_pkg_xyz_12345\n"
            f"open({str(marker)!r}, 'w').write('boom')\n"
            "from fengbai_sdk import step, healable\n"
            "@step\n"
            "def s(): return [1]\n"
            "@healable\n"
            "def h(x): return x\n"
        )
        res = fengbai_sdk.inspect_script(code)
        self.assertFalse(marker.exists())
        self.assertTrue(res["hasTopLevelSideEffects"])
        self.assertTrue(res["readyForAutoHeal"])
        self.assertIn("nonexistent_pkg_xyz_12345", res["missing"])

    def test_packaging_allows_static_resources_skips_lockfiles_and_numeric_skus(self):
        proj = self.root / "res_proj"
        (proj / "utils").mkdir(parents=True)
        (proj / "data").mkdir(parents=True)
        (proj / "private").mkdir(parents=True)
        (proj / "project.json").write_text(json.dumps({
            "id": "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
            "name": "资源打包测试",
            "entry": "main.py",
            "fengbai": {"resources": ["data/config.json"]},
        }), encoding="utf-8")
        (proj / "main.py").write_text("sku = 13812345678\nprint(sku)\n", encoding="utf-8")
        (proj / "utils" / "helper.py").write_text("VALUE = 1\n", encoding="utf-8")
        (proj / "data" / "config.json").write_text('{"ok": true}\n', encoding="utf-8")
        (proj / "data" / "undeclared.json").write_text('{"no": true}\n', encoding="utf-8")
        (proj / "private" / "ai_config.json").write_text('{"provider": "openai"}\n', encoding="utf-8")
        (proj / "uv.lock").write_text("version = 1\n", encoding="utf-8")
        info, blob = fb_package.build(proj)
        self.assertIn("utils/helper.py", info["files"])
        self.assertIn("data/config.json", info["files"])
        self.assertNotIn("data/undeclared.json", info["files"])
        self.assertNotIn("private/ai_config.json", info["files"])
        self.assertNotIn("uv.lock", info["files"])
        installed = fb_package.install(self.root / "installed", info["project"], info["digest"], 1, blob)
        self.assertEqual(installed["digest"], info["digest"])

        # JSON phone fields and CSV phones must be blocked
        (proj / "data" / "config.json").write_text('{"phone": "13800138000"}\n', encoding="utf-8")
        with self.assertRaises(ValueError):
            fb_package.build(proj)
        (proj / "project.json").write_text(json.dumps({
            "id": "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
            "name": "资源打包测试",
            "entry": "main.py",
            "fengbai": {"resources": ["data/list.csv"]},
        }), encoding="utf-8")
        (proj / "data" / "list.csv").write_text("name,num\nalice,13800138000\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            fb_package.build(proj)

        # Declaring private/ path must be rejected
        (proj / "project.json").write_text(json.dumps({
            "id": "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
            "name": "资源打包测试",
            "entry": "main.py",
            "fengbai": {"resources": ["private/ai_config.json"]},
        }), encoding="utf-8")
        with self.assertRaises(ValueError):
            fb_package.build(proj)

    def test_managed_snapshot_includes_nested_utils_py(self):
        proj = self.root / "nested_replay"
        shutil.copytree(releases.SAMPLE, proj)
        (proj / "utils").mkdir()
        (proj / "utils" / "helper.py").write_text("X = 1\n", encoding="utf-8")
        files = managed.snapshot(proj)
        self.assertIn("utils/helper.py", files)

    def test_challenge_nested_and_silent_zero_with_real_runner(self):
        with patch.object(ai, "describe", return_value={"enabled": False, "provider": "off", "model": ""}):
            off = challenge.run_challenge(self.home, "rename")
            self.assertFalse(off["aiEnabled"])
            self.assertEqual(off["status"], "failed")

        with patch.object(ai, "describe", return_value={"enabled": True, "provider": "stub", "model": "m"}), \
                patch.object(ai, "propose", return_value='total += int(row["stock"]["units"])'):
            nested_json = json.dumps([{"schema": 1, "count": 7}, {"schema": 2, "stock": {"units": "13"}}])
            res = challenge.run_challenge(self.home, "nested", nested_json)
            self.assertEqual(res["status"], "success", res)
            self.assertTrue(res["repaired"] and res["validated"])
            self.assertEqual(res["reused"], 2)
            self.assertNotIn("13", json.dumps(res["schema"]))

    def test_flexible_schedule_and_active_version_survives_unapproved_candidate(self):
        import time

        def wait_idle(app):
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                if app.state()["active"] == 0:
                    return
                time.sleep(0.03)
            self.fail("scheduled run timed out")

        app = Workbench(self.home)
        self.addCleanup(app.close)
        # Multi-time daily schedule
        app.schedule("sample", "1", "08:00,14:00")
        m1 = datetime(2030, 1, 2, 8, 0)
        app.tick(m1)
        wait_idle(app)
        app.tick(m1 + timedelta(hours=6))
        wait_idle(app)
        self.assertEqual(app.state()["total"], 2)

        # Interval schedule
        app.schedule("sample", "1", "every:30m")
        t0 = datetime(2030, 1, 3, 10, 0)
        app.tick(t0)
        wait_idle(app)
        app.tick(t0 + timedelta(minutes=10))
        self.assertEqual(app.state()["total"], 3)
        app.tick(t0 + timedelta(minutes=30))
        wait_idle(app)
        self.assertEqual(app.state()["total"], 4)

    @unittest.skipUnless(find_spec("cryptography"), "install cryptography for optional LAN tests")
    def test_unapproved_v2_keeps_v1_active_and_offline_v1_report_preserved(self):
        proj = self.root / "sync_proj"
        proj.mkdir()
        (self.root / "hub").mkdir()
        (self.root / "worker").mkdir()
        pid = "11112222-3333-4444-8555-666677778888"
        (proj / "project.json").write_text(json.dumps({
            "id": pid, "name": "不停机项目", "entry": "main.py", "fengbai": {"mode": "once"},
        }), encoding="utf-8")
        (proj / "main.py").write_text("print('v1')\n", encoding="utf-8")
        hub = SyncCenter(self.root / "hub")
        worker = SyncCenter(self.root / "worker")
        self.addCleanup(hub.close)
        self.addCleanup(worker.close)
        info = hub.hub.start("127.0.0.1", 0)
        peer = worker.pair(info["url"], info["pin"], hub.hub.invite()["code"], "worker-1")

        v1 = hub.store.register(proj)
        hub.publish(pid, releases.revision(v1), [peer["id"]])
        worker.pull()
        worker.store.authorize(pid, releases.revision(v1), True)

        # Worker executes v1 while offline and queues a report
        with worker.store.db() as db:
            v1_row = releases.latest(db, pid)
        rid = "a" * 32
        worker.record(v1_row, rid, {"status": "success", "validated": True, "repaired": False, "tests": 0})
        self.assertEqual(worker.view()["queued"], 1)

        # Controller publishes v2 before worker reconnects
        (proj / "main.py").write_text("print('v2')\n", encoding="utf-8")
        v2 = hub.store.register(proj)
        hub.publish(pid, releases.revision(v2), [peer["id"]])

        # Worker reconnects: v1 report must be archived AND v1 remains active_revision while v2 is unapproved
        worker.pull()
        self.assertEqual(worker.view()["queued"], 0)
        self.assertEqual([r["id"] for r in hub.view()["reports"]], [rid])
        task = worker.store.tasks()[0]
        self.assertEqual(task["number"], 2)
        self.assertFalse(task["ready"])
        self.assertEqual(task["active_number"], 1)
        self.assertTrue(task["has_candidate"])
        self.assertEqual(task["active_revision"], releases.revision(v1))

    def test_http_env_check_and_challenge_endpoints(self):
        app = Workbench(self.home)
        self.addCleanup(app.close)
        srv = Server(0, app)
        self.addCleanup(srv.server_close)
        t = threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True)
        t.start()
        self.addCleanup(t.join)
        self.addCleanup(srv.shutdown)

        conn = HTTPConnection(*srv.server_address, timeout=5)
        try:
            conn.request("GET", "/api/state")
            state = json.loads(conn.getresponse().read())
            token = state["token"]
            self.assertEqual(len(state["challenge"]), 4)
            headers = {"Origin": srv.origin, "Sec-Fetch-Site": "same-origin",
                       "X-FengBai-Token": token, "Content-Type": "application/json"}
            conn.request("POST", "/api/env_check",
                         json.dumps({"source": "import json\ndef f(): return 1\n"}).encode(), headers)
            res = conn.getresponse()
            self.assertEqual(res.status, 200)
            body = json.loads(res.read())
            self.assertEqual(body["dependencies"][0]["status"], "stdlib")
        finally:
            conn.close()

    def test_audit_regressions_key_binding_ast_validator_and_receipts(self):
        import project_runs
        # 1. keepKey refuses sending saved key to a different URL
        ai.save_config(self.home, {
            "provider": "openai",
            "url": "https://api.example.com/v1/chat/completions",
            "model": "m1",
            "apiKey": "sk-dummy-0123456789abcdef",
        })
        with self.assertRaises(ai.ModelError):
            ai.test_model(self.home, {
                "provider": "openai",
                "url": "https://evil.example.org/v1/chat/completions",
                "model": "m1",
                "keepKey": True,
            })
        with self.assertRaises(ai.ModelError):
            ai.save_config(self.home, {
                "provider": "openai",
                "url": "https://evil.example.org/v1/chat/completions",
                "model": "m1",
                "keepKey": True,
            })

        # 2. clear_config persists disabled state without mutating os.environ
        with patch.dict(os.environ, FENGBAI_AI="codex"):
            cleared = ai.clear_config(self.home)
            self.assertFalse(cleared["enabled"])
            self.assertEqual(os.environ["FENGBAI_AI"], "codex")

        # 3. _scrubbed_validator_excerpt drops top-level secrets and redacts unknown literals AND numbers
        val_src = b'SECRET_DSN = "postgres://u:p@host/db"\ndef validate(inputs, result):\n    assert result == 78431\n    assert result != "CUSTOMER_REAL_NAME"\n    return True\n'
        excerpt = managed._scrubbed_validator_excerpt(val_src, {"units"})
        self.assertNotIn("postgres://", excerpt)
        self.assertNotIn("CUSTOMER_REAL_NAME", excerpt)
        self.assertNotIn("78431", excerpt)
        self.assertIn("<redacted>", excerpt)

        # 4. Dynamic English customer/order keys collapse cleanly & oversized skeletons shrink to <= 4096 bytes
        sk = managed_worker.extract_skeleton([{"cust_alice": 1, "customer_Alice": 2, "order_981": 3, "units": 4}])
        self.assertEqual(sk, [{"<dynamic_key>": "int", "units": "int"}])
        huge = {f"field_{chr(97 + i)}_{chr(97 + j)}": {f"sub_{k}": "val" for k in range(25)}
                for i in range(20) for j in range(2)}
        shrunk = managed_worker.build_skeleton(huge)
        self.assertLessEqual(len(json.dumps(shrunk, ensure_ascii=False).encode("utf-8")), 4096)
        from sync_center import validate_safe_skeleton
        validate_safe_skeleton(shrunk)

        # 5. AST whitelist blocks module globals, builtin shadowing, local callable invocations, While, Pow, and allow_multiline=False
        script = self.root / "strict_ast.py"
        script.write_text(
            "from fengbai_sdk import step, healable, validate\n\n"
            "@step\ndef s(): return [{'schema': 2, 'units': 13}]\n\n"
            "@healable\ndef h(rows):\n    return sum(r['quantity'] for r in rows)\n\n"
            "@validate\ndef v(rows, res): assert res == 13\n",
            encoding="utf-8",
        )
        proj = self.root / "strict_proj"
        fengbai_sdk.compile_decorator_project(script, proj)
        files = managed.snapshot(proj)
        line_no = next(i for i, l in enumerate(files[managed.JOB].decode().splitlines(), 1) if "quantity" in l)
        before = files[managed.JOB].decode().splitlines()[line_no - 1].strip()
        schema = [{"schema": "int", "units": "int"}]
        for bad in (
            "def transform(rows):\n    return GLOBAL_SECRET",
            "def transform(rows):\n    sum = rows\n    return sum()",
            "def transform(rows):\n    fn = rows\n    return fn()",
            "def transform(rows):\n    while False:\n        pass\n    return 0",
            "def transform(rows):\n    return 2 ** 10",
        ):
            with self.assertRaises(ValueError):
                managed.corrected(files, {"error": "KeyError", "line": line_no, "before": before, "after": bad},
                                  schema=schema, allow_multiline=True)
        # Explicit allow_multiline=False rejects whole-function rewrite
        good_ml = "def transform(rows):\n    return sum(r['units'] for r in rows)"
        with self.assertRaises(ValueError):
            managed.corrected(files, {"error": "KeyError", "line": line_no, "before": before, "after": good_ml},
                              schema=schema, allow_multiline=False)

        # 6. Zero-fields schema-repaired run succeeds through controller review_next -> published v2
        wb = Workbench(self.root / "ctrl_home")
        wb.center.auto = True
        self.addCleanup(wb.close)
        rel = wb.center.store.register(proj)
        with patch.object(ai, "describe", return_value={"enabled": True, "provider": "stub", "model": "m"}), \
                patch.object(ai, "propose", return_value="return sum(r['units'] for r in rows)"), \
                patch.object(ai, "review", return_value=True):
            rid = wb.launch("proj-" + rel["project"], releases.revision(rel))
            import time
            until = time.monotonic() + 10
            while time.monotonic() < until and wb.state()["active"] > 0:
                time.sleep(0.03)
            project_runs.review_next(wb.center)
        rep = next(r for r in wb.center.view()["reports"] if r["id"] == rid)
        self.assertEqual(rep["review"], "published")
        with wb.center.store.db() as db:
            self.assertEqual(releases.latest(db, rel["project"])["version"], 2)

        # 7. Schedule v1 -> receive v2 -> authorize v2 migrates schedule -> disable v2 stops runs without resurrecting v1
        sched_proj = self.root / "sched_proj"
        sched_proj.mkdir()
        spid = "22223333-4444-4555-8666-777788889999"
        (sched_proj / "project.json").write_text(json.dumps({
            "id": spid, "name": "计划迁移测试", "entry": "main.py", "fengbai": {"mode": "once"},
        }), encoding="utf-8")
        (sched_proj / "main.py").write_text("print('v1')\n", encoding="utf-8")
        v1 = wb.center.store.register(sched_proj)
        wb.schedule("proj-" + spid, releases.revision(v1), "09:15")
        (sched_proj / "main.py").write_text("print('v2')\n", encoding="utf-8")
        v2 = wb.center.store.register(sched_proj)
        # Simulate unapproved remote v2 by setting allowed=0 while v1 stays allowed=1
        with wb.center.store.db(True) as db:
            db.execute("UPDATE releases SET allowed=0 WHERE project=? AND version=2", (spid,))
            db.execute("UPDATE releases SET allowed=1 WHERE project=? AND version=1", (spid,))
        wb.center.store.authorize(spid, releases.revision(v2), True)
        # Disabling a v1-created plan using v2's active revision must clear the plan!
        wb.schedule("proj-" + spid, releases.revision(v2), "")
        self.assertEqual(next(t for t in wb.state()["tasks"] if t["project"] == spid)["at"], "")
        wb.schedule("proj-" + spid, releases.revision(v2), "09:15")
        import time
        wb.tick(datetime(2030, 5, 1, 9, 15).astimezone())
        until = time.monotonic() + 10
        while time.monotonic() < until and wb.state()["active"] > 0:
            time.sleep(0.03)
        latest_run = wb.history()["rows"][0]
        self.assertEqual(latest_run["detail"]["version"], 2)
        wb.center.store.authorize(spid, releases.revision(v2), False)
        count_before = wb.state()["total"]
        wb.tick(datetime(2030, 5, 2, 9, 15).astimezone())
        self.assertEqual(wb.state()["total"], count_before)

        # 8. Switching daily schedule -> interval with tz-aware now() never raises TypeError
        wb.schedule("sample", "1", "08:00")
        wb.tick(datetime(2030, 6, 1, 8, 0))
        until = time.monotonic() + 10
        while time.monotonic() < until and wb.state()["active"] > 0:
            time.sleep(0.03)
        wb.schedule("sample", "1", "every:30m")
        wb.tick(datetime(2030, 6, 1, 8, 30).astimezone())
        until = time.monotonic() + 10
        while time.monotonic() < until and wb.state()["active"] > 0:
            time.sleep(0.03)
        self.assertGreater(wb.state()["total"], count_before)

        # 9. validate returning 0 or "" fails validation
        bad_val = self.root / "bad_val.py"
        bad_val.write_text(
            "from fengbai_sdk import step, healable, validate\n"
            "@step\ndef s(): return [{'v': 5}]\n"
            "@healable\ndef h(rows): return 5\n"
            "@validate\ndef v(rows, res): return 0\n",
            encoding="utf-8",
        )
        bad_proj = self.root / "bad_val_proj"
        fengbai_sdk.compile_decorator_project(bad_val, bad_proj)
        bad_run = self.root / "bad_val_run"
        bad_run.mkdir()
        out = managed.run(bad_proj, bad_run, None)
        self.assertEqual(out["status"], "failed")

        # 10. SDK multi-step signature mismatch & top-level call assignment flagged
        bad_sdk = fengbai_sdk.inspect_script(
            "x = open('a').read()\n"
            "from fengbai_sdk import step, healable\n"
            "@step\ndef a(): return 1\n"
            "@step\ndef b(): return 2\n"
            "@healable\ndef h(x, y, z): return x\n"
        )
        self.assertTrue(bad_sdk["hasTopLevelSideEffects"])
        self.assertFalse(bad_sdk["readyForAutoHeal"])

        # 11. Multi-step unpacking compiles & runs cleanly
        ms = self.root / "multi_step.py"
        ms.write_text(
            "from fengbai_sdk import step, healable, validate\n"
            "@step(name='part_a')\ndef a(): return 7\n"
            "@step(name='part_b')\ndef b(): return 13\n"
            "@healable(timeout=90)\ndef h(x, y): return x + y\n"
            "@validate\ndef v(inputs, res): assert res == 20\n",
            encoding="utf-8",
        )
        ms_proj = self.root / "ms_proj"
        fengbai_sdk.compile_decorator_project(ms, ms_proj)
        ms_run = self.root / "ms_run"
        ms_run.mkdir()
        ms_res = managed.run(ms_proj, ms_run, None)
        self.assertEqual(ms_res["status"], "success", ms_res)
        self.assertEqual(ms_res["completed"], 3)

        # 12. Strict fields-only project rejects worker-injected schema during controller review
        strict_proj = wb.center.store.register(releases.SAMPLE, sample=True)
        with wb.center.store.db(True) as db:
            db.execute(
                "INSERT INTO reports VALUES(?,?,?,?,?,?,?,?)",
                ("b" * 32, "local", strict_proj["project"], strict_proj["version"], strict_proj["digest"],
                 json.dumps({
                     "status": "success", "validated": True, "repaired": True, "tests": 3,
                     "completed": 3, "reused": 2,
                     "patch": {"error": "KeyError", "line": 15, "before": 'total += row["quantity"]', "after": 'total += row["units"]'},
                     "schema": [{"units": "int"}],
                 }), "pending", 1.0),
            )
        project_runs.review_next(wb.center)
        self.assertEqual(next(r for r in wb.center.view()["reports"] if r["id"] == "b" * 32)["review"], "stale")

        # 13. @step with required arg fails ready check; @validate helper function compiles cleanly
        bad_step = fengbai_sdk.inspect_script(
            "from fengbai_sdk import step, healable\n"
            "@step\ndef s(required_arg): return [1]\n"
            "@healable\ndef h(x): return x\n"
        )
        self.assertFalse(bad_step["readyForAutoHeal"])
        helper_ok = self.root / "helper_val.py"
        helper_ok.write_text(
            "from fengbai_sdk import step, healable, validate\n"
            "def is_valid_total(v): return isinstance(v, int) and v == 20\n"
            "@step\ndef s(): return [7, 13]\n"
            "@healable\ndef h(rows): return sum(rows)\n"
            "@validate\ndef v(rows, res): assert is_valid_total(res)\n",
            encoding="utf-8",
        )
        h_proj = self.root / "h_proj"
        fengbai_sdk.compile_decorator_project(helper_ok, h_proj)
        h_run = self.root / "h_run"
        h_run.mkdir()
        self.assertEqual(managed.run(h_proj, h_run, None)["status"], "success")

        # 14. Worker & controller share repair_policy: fields + schema_context=False blocks schema on ValidationError
        self.assertEqual(managed.repair_policy({"fields": {"a": "b"}, "schema_context": False}, "ValidationError"), (False, False))
        self.assertEqual(managed.repair_policy({"fields": {"a": "b"}}, "ValidationError"), (False, False))
        self.assertEqual(managed.repair_policy({"schema_context": True}, "ValidationError"), (True, True))
        self.assertEqual(managed.repair_policy({"schema_context": True, "allow_multiline": False}, "ValidationError"), (True, False))
        strict_val = self.root / "strict_val"
        shutil.copytree(releases.SAMPLE, strict_val)
        m = json.loads((strict_val / "project.json").read_bytes())
        m["fengbai"]["schema_context"] = False
        (strict_val / "project.json").write_text(json.dumps(m), encoding="utf-8")
        (strict_val / managed.JOB).write_text(
            "def collect(ctx):\n"
            "    return [ctx.step('a', lambda _t: {'schema': 2, 'units': 13}, replay_safe=True)]\n"
            "def transform(inputs):\n"
            "    return 0\n",
            encoding="utf-8",
        )
        sv_run = self.root / "sv_run"
        sv_run.mkdir()
        sv_ask = Mock(return_value="def transform(inputs):\n    return 13")
        sv_res = managed.run(strict_val, sv_run, sv_ask)
        self.assertEqual(sv_res["status"], "failed")
        self.assertNotIn("schema", sv_res)
        if sv_ask.called:
            self.assertNotIn("schema", sv_ask.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
