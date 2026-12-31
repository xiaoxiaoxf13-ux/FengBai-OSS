"""Private child process for trusted replay projects. Only small receipts leave the worker."""
import json
import os
from pathlib import Path
import sys
import unittest

# Both attempts use the same per-run working directory. Collection is never run twice.
ROOT = Path.cwd()
STEPS = ROOT / "steps"
JOB = ROOT / "project" / "modules" / "job.py"


def write(path, value):
    tmp = path.with_suffix(".tmp")
    with tmp.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, allow_nan=False, ensure_ascii=False)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)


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
    try:
        result = job.transform(inputs)
    except (KeyError, TypeError, AttributeError, NameError) as exc:
        frame = exc.__traceback__
        while frame.tb_next:
            frame = frame.tb_next
        if frame.tb_frame.f_code is job.transform.__code__:
            # Never serialize exception text: a missing key may contain customer data.
            return dict(info, error=type(exc).__name__, line=frame.tb_lineno)
        return info
    if validate(inputs, result) is not True:
        return info
    write(path, dict(state="done", token=token, result=result))
    info.update(validated=True, completed=len(keys) + 1)
    write(ROOT / "validated.json", dict(run=ROOT.name, **info))
    return info


def tests():
    suite = unittest.defaultTestLoader.discover(str(ROOT / "project" / "tests"))
    report = unittest.TestResult()
    suite.run(report)
    if not report.wasSuccessful() or report.skipped or report.expectedFailures or not report.testsRun:
        raise ValueError("Tests failed")
    return dict(tests=report.testsRun)


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "project"))
    mode = sys.argv[1]
    receipt = tests() if mode == "tests" else execute(mode == "resume")
    write(ROOT / ("report-" + mode + ".json"), receipt)
