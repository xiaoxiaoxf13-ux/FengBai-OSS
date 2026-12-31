"""Only trusted synthetic projects run here. The provider callback is a test double."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import Mock

import managed

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "repair_project"
BEFORE = 'total += row["quantity"]'
AFTER = 'total += row["units"]'


class ManagedTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "空格 路径"
        self.source = self.root / "项目"
        shutil.copytree(EXAMPLE, self.source)
        self.job = self.source / "modules" / "job.py"
        self.original = self.job.read_bytes()
        self.folder = self.root / "本次运行"
        self.folder.mkdir()
        self.ask = Mock(return_value=AFTER)

    def run_project(self):
        return managed.run(self.source, self.folder, self.ask)

    def test_repair_and_independent_acceptance(self):
        result = self.run_project()
        self.assertEqual(result["status"], "success")
        self.assertTrue(result["validated"] and result["repaired"])
        self.assertEqual((result["completed"], result["reused"], result["tests"]), (3, 2, 3))
        self.ask.assert_called_once()
        ctx = self.ask.call_args.args[0]
        self.assertEqual(set(ctx), {"error", "before", "line", "source", "fields"})
        self.assertEqual((ctx["error"], ctx["before"]), ("KeyError", BEFORE))
        self.assertEqual(ctx["fields"], {"quantity": "units"})
        self.assertTrue(ctx["source"].startswith("def transform"))
        self.assertNotIn("collect", ctx["source"])
        self.assertNotIn("13", ctx["source"])
        self.assertEqual(self.job.read_bytes(), self.original)
        expected = self.original.replace(BEFORE.encode(), AFTER.encode())
        self.assertEqual(managed.verify(self.source, result["patch"]), expected)
        record = json.loads((self.folder / "steps" / "transform.json").read_bytes())
        self.assertEqual(record["result"], 20)
        self.assertEqual(self.run_project()["status"], "failed")
        self.ask.assert_called_once()
        self.job.write_bytes(expected)
        with self.assertRaises(ValueError):
            managed.verify(self.source, result["patch"])
        second = self.root / "second"
        second.mkdir()
        again = managed.run(self.source, second, self.ask)
        self.assertEqual(again["status"], "success")
        self.assertEqual(again["reused"], 0)
        self.assertFalse(again["repaired"])
        self.ask.assert_called_once()

    def test_unrelated_project_name_error(self):
        self.job.write_bytes(self.original.replace(BEFORE.encode(), AFTER.encode()).replace(
            b"for row in inputs:", b"for row in imported_rows:"))
        self.ask.return_value = "    for row in inputs:"
        result = self.run_project()
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["patch"]["error"], "NameError")
        self.assertEqual(result["reused"], 2)
        self.assertIn(b"imported_rows", self.job.read_bytes())

    def test_inactive_or_unavailable_provider(self):
        result = managed.run(self.source, self.folder, None)
        self.assertEqual(result["status"], "failed")
        self.assertFalse(result["repaired"])
        self.assertIn("AI", result["message"])
        other = self.root / "offline"
        other.mkdir()
        provider = Mock(side_effect=RuntimeError("private failure details"))
        result = managed.run(self.source, other, provider)
        self.assertNotIn("private", str(result))
        self.assertEqual(result["status"], "failed")
        self.assertNotIn("patch", result)
        self.assertFalse((other / "resume.claim").exists())

    def test_reject_live_write_modes(self):
        manifest = self.source / "project.json"
        info = json.loads(manifest.read_bytes())
        for mode in ("once", "receipt"):
            info["fengbai"]["mode"] = mode
            manifest.write_text(json.dumps(info), encoding="utf-8")
            with tempfile.TemporaryDirectory() as temp:
                result = managed.run(self.source, Path(temp), self.ask)
                self.assertEqual(result["status"], "failed")
                self.assertFalse((Path(temp) / "steps").exists())
        self.ask.assert_not_called()

    def test_model_cannot_change_calls_or_policy(self):
        files = managed.snapshot(self.source)
        line = next(i for i, row in enumerate(self.original.splitlines(), 1) if BEFORE.encode() in row)
        patch = dict(before=BEFORE, after=AFTER, error="KeyError", line=line)
        for invalid in (
            {"after": 'total += row["price"]'}, {"after": 'total += row.get("units")'},
            {"after": AFTER + "; print(1)"}, {"after": AFTER + "\n    pass"},
            {"before": AFTER}, {"line": line + 1}, {"line": True}, {"error": "NameError"},
            {"after": "total += 13"}, {"extra": "key"},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                managed.verify(self.source, {**patch, **invalid})
        self.assertEqual(managed.corrected(files, patch),
                         self.original.replace(BEFORE.encode(), AFTER.encode()))
        self.ask.return_value = AFTER + "; print(1)"
        self.assertFalse(self.run_project()["repaired"])
        self.assertFalse((self.folder / "resume.claim").exists())

    def test_stale_project_or_step_refused(self):
        def change(_):
            (self.folder / "steps" / "legacy.json").write_text("{}", encoding="utf-8")
            return AFTER
        self.ask.side_effect = change
        result = self.run_project()
        self.assertEqual(result["status"], "failed")
        self.assertFalse((self.folder / "resume.claim").exists())
        self.assertNotIn("patch", result)

    def test_failed_local_tests_block_retry(self):
        test = self.source / "tests" / "test_job.py"
        test.write_bytes(test.read_bytes().replace(b", 11)", b", 12)"))
        result = self.run_project()
        self.assertEqual(result["status"], "failed")
        self.assertFalse(result["validated"])
        self.assertFalse((self.folder / "resume.claim").exists())
        self.assertNotIn("patch", result)

    def test_only_one_retry_no_false_success(self):
        validator = self.source / "validation.py"
        validator.write_bytes(validator.read_bytes().replace(
            b"return result == sum(values)", b"return result == sum(values) and result != 20"))
        result = self.run_project()
        self.assertEqual(result["status"], "failed")
        self.assertFalse(result["repaired"])
        self.assertEqual(result["tests"], 3)
        self.assertTrue((self.folder / "resume.claim").exists())
        self.assertFalse((self.folder / "validated.json").exists())
        self.ask.assert_called_once()


if __name__ == "__main__":
    unittest.main()
