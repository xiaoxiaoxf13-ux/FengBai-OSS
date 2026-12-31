"""Private child process for trusted replay projects. Only small receipts leave the worker."""
import json
import os
from pathlib import Path
import re
import sys
import unittest

# Both attempts use the same per-run working directory. Collection is never run twice.
ROOT = Path.cwd()
STEPS = ROOT / "steps"
JOB = ROOT / "project" / "modules" / "job.py"
SAFE_KEY = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,31}$")
DYNAMIC_KEY = re.compile(
    r"\d{3,}|^[0-9a-fA-F]{12,}$|^(?:cust|customer|client|person|user|uid|oid|order|acct|account|member|buyer|seller|emp|staff|phone|tel|mail|email)[-_]",
    re.I,
)
MAX_SCHEMA_KEYS = 32
MAX_SCHEMA_DEPTH = 4
MAX_SCHEMA_BYTES = 4096


def write(path, value):
    tmp = path.with_suffix(".tmp")
    with tmp.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, allow_nan=False, ensure_ascii=False)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)


def extract_skeleton(value, depth=0, max_depth=MAX_SCHEMA_DEPTH, max_keys=MAX_SCHEMA_KEYS):
    """Build a redacted structural schema skeleton. Never emit raw business values."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return "empty_str"
        try:
            float(stripped)
            return "num_str"
        except ValueError:
            return "str"
    if depth >= max_depth:
        return "nested"
    if isinstance(value, list):
        if not value:
            return []
        merged = {}
        sample_tags = set()
        for item in value[:12]:
            sk = extract_skeleton(item, depth + 1, max_depth=max_depth, max_keys=max_keys)
            if isinstance(sk, dict):
                for k, v in sk.items():
                    if k not in merged and len(merged) < max_keys:
                        merged[k] = v
            else:
                sample_tags.add(json.dumps(sk, sort_keys=True, ensure_ascii=False))
        if merged:
            return [merged]
        return [json.loads(sorted(sample_tags)[0])] if sample_tags else []
    if isinstance(value, dict):
        out = {}
        for k, v in list(value.items())[:max_keys]:
            ks = str(k)
            safe = ks if (SAFE_KEY.fullmatch(ks) and not DYNAMIC_KEY.search(ks)) else "<dynamic_key>"
            out[safe] = extract_skeleton(v, depth + 1, max_depth=max_depth, max_keys=max_keys)
        return out
    return type(value).__name__


def build_skeleton(value):
    """Deterministically shrink skeleton detail until it fits within MAX_SCHEMA_BYTES."""
    for max_depth, max_keys in ((4, 32), (3, 16), (2, 8), (1, 4)):
        sk = extract_skeleton(value, max_depth=max_depth, max_keys=max_keys)
        if len(json.dumps(sk, ensure_ascii=False).encode("utf-8")) <= MAX_SCHEMA_BYTES:
            return sk
    return [{"<dynamic_key>": "nested"}] if isinstance(value, list) else {"<dynamic_key>": "nested"}


class Steps:
    def __init__(self):
        self.keys = []

    def step(self, key, work, *, replay_safe=False, reconcile=None):
        if (not key.isidentifier() or len(key) > 96 or key in self.keys
                or key == "transform" or len(self.keys) >= 10000):
            raise ValueError("Invalid step")
        path = STEPS / (key + ".json")
        if path.exists():
            raise ValueError("Duplicate step")
        token = ROOT.name + "/" + key
        write(path, dict(state="started", token=token))
        result = work(token)
        write(path, dict(state="done", token=token, result=result))
        self.keys.append(key)
        return result


def execute(resume):
    from modules import job
    from validation import validate

    if Path(job.__file__).resolve() != JOB.resolve():
        raise ValueError("Module mismatch")
    if not resume:
        STEPS.mkdir()
        ctx = Steps()
        inputs = job.collect(ctx)
        write(ROOT / "inputs.json", dict(keys=ctx.keys, rows=inputs))
        write(ROOT / "skeleton.json", build_skeleton(inputs))
    # A JSON snapshot also supports collectors that merge or normalize step outputs.
    saved = json.loads((ROOT / "inputs.json").read_bytes())
    keys, inputs = saved["keys"], saved["rows"]
    for key in keys:
        if not key.isidentifier():
            raise ValueError("Invalid step")
        record = json.loads((STEPS / (key + ".json")).read_bytes())
        if record["state"] != "done" or record["token"] != ROOT.name + "/" + key:
            raise ValueError("Missing checkpoint")
    info = dict(completed=len(keys), reused=len(keys) if resume else 0, validated=False)
    path = STEPS / "transform.json"
    token = ROOT.name + "/transform"
    if resume:
        if json.loads(path.read_bytes()) != dict(token=token, state="started"):
            raise ValueError("Unexpected continuation")
    else:
        write(path, dict(token=token, state="started"))
    fn_code = job.transform.__code__
    fn_start = fn_code.co_firstlineno
    fn_end = max((line for _, _, line in fn_code.co_lines() if line), default=fn_start)
    try:
        result = job.transform(inputs)
    except (KeyError, TypeError, AttributeError, NameError, UnboundLocalError, ValueError, IndexError) as exc:
        matched_line = None
        frame = exc.__traceback__
        job_resolved = JOB.resolve()
        while frame is not None:
            code = frame.tb_frame.f_code
            try:
                same_file = Path(code.co_filename).resolve() == job_resolved
            except OSError:
                same_file = False
            if same_file and fn_start <= frame.tb_lineno <= fn_end:
                matched_line = frame.tb_lineno
            frame = frame.tb_next
        if matched_line is not None:
            # Never serialize exception text: a missing key may contain customer data.
            return dict(info, error=type(exc).__name__, line=matched_line)
        return info
    # Re-read inputs from disk so in-place mutations inside transform cannot corrupt validation.
    fresh_inputs = json.loads((ROOT / "inputs.json").read_bytes())["rows"]
    try:
        verdict = validate(fresh_inputs, result)
    except AssertionError:
        return dict(info, error="ValidationError", line=min(fn_end, fn_start + 1))
    except Exception:
        return info
    if verdict is not True and verdict is not None:
        return dict(info, error="ValidationError", line=min(fn_end, fn_start + 1))
    write(path, dict(state="done", token=token, result=result))
    info.update(validated=True, completed=len(keys) + 1)
    write(ROOT / "validated.json", dict(run=ROOT.name, **info))
    return info


def tests():
    manifest = json.loads((ROOT / "project" / "project.json").read_bytes())
    require_tests = manifest.get("fengbai", {}).get("require_tests", True) is not False
    test_dir = ROOT / "project" / "tests"
    if not require_tests and not test_dir.is_dir():
        return dict(tests=0)
    suite = unittest.defaultTestLoader.discover(str(test_dir))
    report = unittest.TestResult()
    suite.run(report)
    if not report.wasSuccessful() or report.skipped or report.expectedFailures or (require_tests and not report.testsRun):
        raise ValueError("Tests failed")
    return dict(tests=report.testsRun)


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "project"))
    mode = sys.argv[1]
    receipt = tests() if mode == "tests" else execute(mode == "resume")
    write(ROOT / ("report-" + mode + ".json"), receipt)
