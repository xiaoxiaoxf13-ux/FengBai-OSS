"""Exercise the real worker processes, not a mocked success response."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
import unittest

from demo import resume, run_clean, start
from demo.worker import validate


class DemoTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="fengbai-demo-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.folder = self.root / "测试 01"
        self.folder.mkdir()

    def test_fault_then_resume(self):
        first = start(self.folder)
        self.assertEqual(first["status"], "needs_fix")
        self.assertEqual(first["error"], "KeyError: 'message_count'")
        self.assertEqual(first["completed"], 2)
        self.assertFalse(first["validated"])
        self.assertIsNone(first["total"])
        self.assertEqual([s["value"] for s in first["steps"]], [7, 13, None])
        self.assertEqual(first["steps"][-1]["status"], "failed")
        self.assertFalse((self.folder / "validated.json").exists())

        job = self.folder / "job.py"
        before = job.read_text(encoding="utf-8")
        self.assertEqual(before.splitlines()[first["line"] - 1].strip(), first["before"])
        rows = list((self.folder / "steps").glob("batch_*.json"))
        self.assertEqual(len(rows), 2)
        stamps = [file.stat().st_mtime_ns for file in rows]
        result = resume(self.folder)
        self.assertEqual(job.read_text(encoding="utf-8"), before.replace(first["before"], first["after"]))
        self.assertEqual([file.stat().st_mtime_ns for file in rows], stamps)
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["total"], 20)
        self.assertEqual([s["reused"] for s in result["steps"]], [True, True, False])
        summary = json.loads((self.folder / "validated.json").read_bytes())
        self.assertEqual(summary, {"run": self.folder.name, "completed": 3, "reused": 2, "validated": True})
        saved = json.loads((self.folder / "steps" / "transform.json").read_bytes())
        self.assertEqual(saved["result"], result["total"])
        with self.assertRaises(ValueError):
            resume(self.folder)

    def test_clean(self):
        result = run_clean(self.folder)
        self.assertEqual((result["status"], result["total"], result["reused"]), ("success", 20, 0))
        self.assertTrue(result["validated"])
        self.assertFalse((self.folder / "pending.json").exists())
        for action in (start, run_clean, resume):
            with self.assertRaises(ValueError):
                action(self.folder)

    def test_edited_copy_and_stale_receipts_are_rejected(self):
        start(self.folder)
        for relative in ("job.py", "steps/batch_one.json", "steps/transform.json", "pending.json"):
            with self.subTest(relative=relative):
                path = self.folder / relative
                original = path.read_bytes()
                path.write_bytes(original + b"\n# stale\n")
                with self.assertRaises(ValueError):
                    resume(self.folder)
                self.assertFalse((self.folder / "validated.json").exists())
                path.write_bytes(original)

    def test_another_run_cannot_lend_its_checkpoints(self):
        other = self.root / "other"
        other.mkdir()
        start(other)
        start(self.folder)
        path = Path("steps") / "batch_two.json"
        (self.folder / path).write_bytes((other / path).read_bytes())
        with self.assertRaises(ValueError):
            resume(self.folder)

    def test_only_one_concurrent_attempt_resumes(self):
        start(self.folder)

        def retry():
            try:
                return resume(self.folder)["validated"]
            except (ValueError, RuntimeError):
                return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(retry) for _ in range(2)]
        self.assertEqual(sum(f.result() for f in futures), 1)

    def test_no_partial_or_bogus_totals(self):
        rows = [{"schema": 1, "count": 7}, {"schema": 2, "messages": 13}]
        self.assertTrue(validate(rows, 20))
        self.assertFalse(validate(rows[:1], 7))
        self.assertFalse(validate(rows, 7))
        self.assertFalse(validate(rows, 20.0))
        self.assertFalse(validate([rows[0], rows[0]], 14))


if __name__ == "__main__":
    unittest.main()
