"""Interactive "Break-It-Yourself" live AI self-healing sandbox.

Users mutate mock JSON input rows (or pick a fault preset) and watch the configured
model diagnose the zero-PII structural skeleton, repair the code, pass validation, and
resume without re-running collection steps. Never falls back to hardcoded patches.
"""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import time
import uuid

import managed
import managed_worker
import model_provider as ai

MAX_CUSTOM_JSON = 8192
MAX_ROWS = 20

PRESETS: dict[str, dict] = {
    "rename": {
        "id": "rename",
        "title": "字段改名",
        "desc": "新版批次把 quantity 改成了 units，触发 KeyError。",
        "defaultJson": json.dumps([
            {"schema": 1, "count": 7},
            {"schema": 2, "units": 13},
        ], ensure_ascii=False, indent=2),
        "silent": False,
        "code": (
            "def transform(inputs):\n"
            "    total = 0\n"
            "    for row in inputs:\n"
            '        if row["schema"] == 2:\n'
            '            total += row["quantity"]\n'
            "        else:\n"
            '            total += row["count"]\n'
            "    return total\n"
        ),
    },
    "nested": {
        "id": "nested",
        "title": "层级加深",
        "desc": "新版批次多嵌套了一层 stock.units，触发 KeyError。",
        "defaultJson": json.dumps([
            {"schema": 1, "count": 7},
            {"schema": 2, "stock": {"units": 13}},
        ], ensure_ascii=False, indent=2),
        "silent": False,
        "code": (
            "def transform(inputs):\n"
            "    total = 0\n"
            "    for row in inputs:\n"
            '        if row["schema"] == 2:\n'
            '            total += row["quantity"]\n'
            "        else:\n"
            '            total += row["count"]\n'
            "    return total\n"
        ),
    },
    "type_str": {
        "id": "type_str",
        "title": "数字变字符串",
        "desc": "接口把数值 13 改成了字符串 \"13\"，触发 TypeError。",
        "defaultJson": json.dumps([
            {"schema": 1, "count": 7},
            {"schema": 2, "units": "13"},
        ], ensure_ascii=False, indent=2),
        "silent": False,
        "code": (
            "def transform(inputs):\n"
            "    total = 0\n"
            "    for row in inputs:\n"
            '        if row["schema"] == 2:\n'
            '            total += row["units"]\n'
            "        else:\n"
            '            total += row["count"]\n'
            "    return total\n"
        ),
    },
    "silent_zero": {
        "id": "silent_zero",
        "title": "静默归零（无报错）",
        "desc": "代码用了 .get('quantity', 0) 不抛异常却少算了数据，靠 @validate 断言拦截自愈。",
        "defaultJson": json.dumps([
            {"schema": 1, "count": 7},
            {"schema": 2, "units": 13},
        ], ensure_ascii=False, indent=2),
        "silent": True,
        "code": (
            "def transform(inputs):\n"
            "    total = 0\n"
            "    for row in inputs:\n"
            '        if row["schema"] == 2:\n'
            '            total += row.get("quantity", 0)\n'
            "        else:\n"
            '            total += row["count"]\n'
            "    return total\n"
        ),
    },
}


def catalog() -> list[dict]:
    return [
        {k: v for k, v in p.items() if k != "code"}
        for p in PRESETS.values()
    ]


def _parse_rows(preset: dict, custom_json: str) -> list[dict]:
    raw = (custom_json or preset["defaultJson"]).strip()
    if len(raw.encode("utf-8")) > MAX_CUSTOM_JSON:
        raise ValueError("模拟数据超过 8 KiB 上限。")
    try:
        rows = json.loads(raw)
    except ValueError:
        raise ValueError("模拟数据不是合法的 JSON。") from None
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS:
        raise ValueError("模拟数据必须是包含 1 至 20 条对象的 JSON 数组。")
    if not all(isinstance(r, dict) for r in rows):
        raise ValueError("模拟数组的每一项都必须是 JSON 对象。")
    return rows


def _expected_total(rows: list[dict]) -> int | float | None:
    """Compute exact expected batch total independently so partial sums cannot pass."""
    skip_keys = {"schema", "batch", "id", "index", "version"}
    total = 0.0
    for row in rows:
        nums = []

        def walk(obj):
            if isinstance(obj, dict):
                for k, v in obj.items():
                    if str(k).lower() in skip_keys:
                        continue
                    walk(v)
            elif isinstance(obj, bool):
                return
            elif isinstance(obj, (int, float)):
                nums.append(float(obj))
            elif isinstance(obj, str):
                try:
                    nums.append(float(obj.strip()))
                except ValueError:
                    pass

        walk(row)
        if len(nums) != 1:
            return None
        total += nums[0]
    return int(total) if total.is_integer() else total


def run_challenge(home: Path, preset_id: str, custom_json: str = "") -> dict:
    if preset_id not in PRESETS:
        raise ValueError("未知的靶场场景。")
    preset = PRESETS[preset_id]
    rows = _parse_rows(preset, custom_json)
    skeleton = managed_worker.extract_skeleton(rows)
    provider = ai.describe(home)
    if not provider["enabled"]:
        return {
            "status": "failed",
            "aiEnabled": False,
            "preset": preset_id,
            "schema": skeleton,
            "repaired": False,
            "validated": False,
            "completed": 0,
            "reused": 0,
            "elapsedMs": 0,
            "message": "尚未配置 AI 模型。请先点击「配置模型」接入真实模型（不会用离线补丁冒充）。",
        }

    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="fengbai-challenge-") as stage:
        src = Path(stage) / "project"
        run_dir = Path(stage) / "run"
        (src / "modules").mkdir(parents=True)
        (src / "tests").mkdir(parents=True)
        run_dir.mkdir()
        manifest = {
            "id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"fengbai://challenge/{preset_id}")),
            "name": f"AI 自愈靶场 · {preset['title']}",
            "version": "1.0.0",
            "entry": "main.py",
            "fengbai": {
                "schema": 1,
                "ready": True,
                "mode": "replay",
                "schema_context": True,
                "allow_multiline": True,
                "require_tests": False,
                "timeout": 60,
            },
        }
        (src / "project.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        (src / "main.py").write_text("from modules.job import collect, transform\n", encoding="utf-8")
        (src / "modules" / "__init__.py").write_text("", encoding="utf-8")

        step_lines = [
            f"        ctx.step('batch_{i}', lambda _t: {row!r}, replay_safe=True),"
            for i, row in enumerate(rows, 1)
        ]
        job_code = (
            '"""Interactive challenge job."""\n\n\n'
            "def collect(ctx):\n"
            "    return [\n"
            + "\n".join(step_lines)
            + "\n    ]\n\n\n"
            + preset["code"]
        )
        (src / "modules" / "job.py").write_text(job_code, encoding="utf-8")

        expected = _expected_total(rows)
        if expected is not None and expected > 0:
            val_code = (
                "def validate(inputs, result):\n"
                "    assert isinstance(result, (int, float)) and not isinstance(result, bool)\n"
                f"    assert result == {expected!r}\n"
            )
        elif preset["silent"]:
            legacy_sum = sum(
                int(r.get("count", 0)) for r in rows
                if isinstance(r.get("count"), (int, float)) and not isinstance(r.get("count"), bool)
                and r.get("schema") != 2
            )
            val_code = (
                "def validate(inputs, result):\n"
                "    assert isinstance(result, (int, float)) and not isinstance(result, bool)\n"
                f"    assert result > {legacy_sum}\n"
            )
        else:
            val_code = (
                "def validate(inputs, result):\n"
                "    assert isinstance(result, (int, float)) and not isinstance(result, bool)\n"
                "    assert result > 0\n"
            )
        (src / "validation.py").write_text(val_code, encoding="utf-8")
        (src / "tests" / "test_job.py").write_text(
            "import unittest\nfrom modules import job\n"
            "class Smoke(unittest.TestCase):\n"
            "    def test_callable(self):\n"
            "        self.assertTrue(callable(job.transform))\n",
            encoding="utf-8",
        )

        invoked = False

        def propose(ctx):
            nonlocal invoked
            invoked = True
            return ai.propose(ctx, home=home)

        result = managed.run(src, run_dir, propose=propose)

    elapsed_ms = max(1, int((time.monotonic() - started) * 1000))
    return {
        **result,
        "aiEnabled": True,
        "invoked": invoked,
        "preset": preset_id,
        "presetTitle": preset["title"],
        "schema": result.get("schema", skeleton),
        "provider": provider["provider"],
        "model": provider["model"],
        "elapsedMs": elapsed_ms,
    }
