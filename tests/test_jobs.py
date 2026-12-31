import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import jobs


class LocalJobTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.folder = self.home / "演示 & sample"
        self.folder.mkdir()
        self.script = self.folder / "示例 脚本.py"
        self.script.write_text("print('hello')\n", encoding="utf-8")
        self.output = self.home / "result"
        self.output.mkdir()

    def register(self, name="测试"):
        return jobs.register(self.home, self.script, name)

    def test_register_update_revoke(self):
        self.assertEqual(jobs.list_jobs(self.home), [])
        job = self.register()
        self.assertRegex(job["id"], r"^job-[a-f0-9]{16}$")
        self.assertTrue(job["ready"])
        self.assertEqual(set(job), {"name", "ready", "reason", "id", "revision"})
        self.assertEqual(jobs.list_jobs(self.home), [job])
        renamed = self.register("新名字")
        self.assertEqual(renamed, dict(job, name="新名字"))
        self.script.write_text("raise SystemExit(0)", encoding="utf-8")
        self.assertFalse(jobs.list_jobs(self.home)[0]["ready"])
        updated = self.register()
        self.assertEqual(job["id"], updated["id"])
        self.assertNotEqual(job["revision"], updated["revision"])
        denied = jobs.run(self.home, job["id"], self.output, expected_revision=job["revision"])
        self.assertEqual(denied["status"], "failed")
        self.assertIsNone(denied["exit_code"])
        self.assertFalse(list(self.output.iterdir()))
        jobs.remove(self.home, updated["id"])
        self.assertEqual(jobs.list_jobs(self.home), [])
        self.assertEqual(jobs.run(self.home, job["id"], self.output)["status"], "failed")
        self.assertNotEqual(self.register()["revision"], updated["revision"])

    def test_script_directory_imports_and_private_output(self):
        (self.folder / "example_local.py").write_text("value=17", encoding="utf-8")
        self.script.write_text(
            "import example_local, sys\n"
            "from pathlib import Path\n"
            "assert __name__ == '__main__'\n"
            "assert sys.argv == [__file__]\n"
            "assert Path.cwd() == Path(__file__).parent\n"
            "assert example_local.value == 17\n"
            "print('private-output')\n"
            "print('private-error',file=sys.stderr)\n",
            encoding="utf-8",
        )
        job = self.register()
        result = jobs.run(self.home, job["id"], self.output, expected_revision=job["revision"])
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["exit_code"], 0)
        public = json.dumps([job, result], ensure_ascii=False)
        self.assertNotIn("private-", public)
        self.assertNotIn(self.folder.name, public)
        text = (self.output / "output.log").read_text(encoding="utf-8")
        self.assertIn("private-output", text)
        self.assertIn("private-error", text)
        self.assertFalse((self.folder / "__pycache__").exists())

    def test_changed_missing_and_swapped_scripts(self):
        self.script = self.script.rename(self.folder / "hashlib.py")
        job = self.register()
        self.script.write_text("open('unexpected', 'w').close()", encoding="utf-8")
        result = jobs.run(self.home, job["id"], self.output)
        self.assertEqual(result["status"], "failed")
        self.assertIsNone(result["exit_code"])
        self.assertFalse((self.output / "output.log").exists())
        with patch.object(jobs, "_public", return_value=job):
            result = jobs.run(self.home, job["id"], self.output)
        self.assertEqual(result["status"], "failed")
        self.assertFalse((self.folder / "unexpected").exists())
        self.script.unlink()
        self.assertFalse(jobs.list_jobs(self.home)[0]["ready"])
        self.assertEqual(jobs.run(self.home, job["id"], self.output)["status"], "failed")

    def test_reject_invalid_requests(self):
        for invalid in ("", str(self.script), "job-0", "job-0000000000000000", None, 7):
            with self.assertRaises(ValueError):
                jobs.remove(self.home, invalid)
            self.assertEqual(jobs.run(self.home, invalid, self.output)["status"], "failed")
        for path in (self.folder, self.folder / "missing.py", self.folder / "notpy.txt"):
            with self.assertRaises(ValueError):
                jobs.register(self.home, path, "invalid")
        with self.assertRaises(ValueError):
            self.register("line1\nline2")

    def test_output_limit_and_exit_code(self):
        self.script.write_text(
            "print('x' * 2000000)\nraise SystemExit(5)", encoding="utf-8"
        )
        result = jobs.run(self.home, self.register()["id"], self.output)
        self.assertEqual(result["exit_code"], 5)
        self.assertEqual(result["status"], "failed")
        log = (self.output / "output.log").read_bytes()
        self.assertLessEqual(len(log), jobs.MAX_LOG_BYTES)
        self.assertTrue(log.endswith(b"[output truncated]\n"))

    def test_timeout_stops_child_processes(self):
        child = "import time; time.sleep(1.5); open('orphan', 'w').close()"
        self.script.write_text(
            "import subprocess, sys, time\n"
            f"subprocess.Popen([sys.executable, '-B', '-c', {child!r}])\n"
            "open('launched', 'w').close()\n"
            "time.sleep(30)\n", encoding="utf-8"
        )
        with patch.object(jobs, "TIMEOUT_SECONDS", 1):
            result = jobs.run(self.home, self.register()["id"], self.output)
        self.assertEqual(result["status"], "failed")
        self.assertIsNone(result["exit_code"])
        self.assertTrue((self.folder / "launched").exists())
        time.sleep(1)
        self.assertFalse((self.folder / "orphan").exists())


if __name__ == "__main__":
    unittest.main()
