"""Worker for the built-in, side-effect-free example only. No user code or paths to scripts."""
import json
import os
from pathlib import Path
import stat
import sys
import tempfile

BATCHES = ({"schema": 1, "count": 7}, {"schema": 2, "messages": 13})
LABEL = "汇总并校验"
BEFORE = 'total += row["message_count"]'
AFTER = 'total += row["messages"]'


def require(ok):
    if not ok:
        raise ValueError("unexpected demo state")


def ordinary(path, directory=False):
    meta = path.lstat()
    require(not getattr(meta, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    require(stat.S_ISDIR(meta.st_mode) if directory else stat.S_ISREG(meta.st_mode))


def encoded(value):
    return json.dumps(value, allow_nan=False, sort_keys=True, ensure_ascii=False).encode("utf-8")


def read(path):
    ordinary(path)
    with path.open("rb") as stream:
        data = stream.read(65537)
    require(len(data) <= 65536)
    return data


def save(path, data):
    # Never edit an existing file in place. A stopped worker cannot leave torn JSON.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def receipt(folder, key, state, result=None):
    return encoded(dict(token=f"{folder.name}/{key}", state=state, result=result))


class Checkpoints:
    """Only these three pure calculations are replayable."""

    def __init__(self, folder, resuming):
        self.folder = folder
        self.resuming = resuming
        self.steps = []

    def step(self, key, name, work):
        path = self.folder / "steps" / (key + ".json")
        reused = self.resuming and key != "transform"
        if reused:
            old = read(path)
            expected = BATCHES[0 if key == "batch_one" else 1]
            require(old == receipt(self.folder, key, "done", expected))
            value = json.loads(old)["result"]
        else:
            save(path, receipt(self.folder, key, "started"))
            value = work()
            save(path, receipt(self.folder, key, "done", value))
        count = value if key == "transform" else value.get("count", value.get("messages"))
        self.steps.append(dict(name=name, status="success", value=count, reused=reused))
        return value


def validate(rows, result):
    # Check the input contract separately from transform, including missing batches.
    return (
        encoded(rows) == encoded(BATCHES)
        and type(result) is int
        and result == rows[0]["count"] + rows[1]["messages"]
    )


def prepare(folder, mode):
    ordinary(folder, directory=True)
    require(mode in ("start", "clean", "resume"))
    # Both approved versions come from the installed example, never the run directory.
    fixed = Path(__file__).with_name("job.py").read_text(encoding="utf-8")
    require(fixed.count(AFTER) == 1)
    faulty = fixed.replace(AFTER, BEFORE)
    line = next(i for i, text in enumerate(faulty.splitlines(), 1) if text.strip() == BEFORE)
    diff = dict(error="KeyError: 'message_count'", line=line, before=BEFORE, after=AFTER)
    pending = encoded(dict(run=folder.name, **diff))
    source = folder / "job.py"
    steps = folder / "steps"
    if mode == "resume":
        ordinary(steps, directory=True)
        require(read(source) == faulty.encode("utf-8"))
        require(read(folder / "pending.json") == pending)
        require(not (folder / "validated.json").exists())
        for key, row in zip(("batch_one", "batch_two"), BATCHES):
            require(read(steps / (key + ".json")) == receipt(folder, key, "done", row))
        require(read(steps / "transform.json") == receipt(folder, "transform", "started"))
        # Claim exactly one attempt, including on filesystems with deferred deletion.
        # If the worker dies here, require a fresh demo rather than replaying blindly.
        with (folder / "resume.claim").open("xb"):
            pass
        lines = faulty.splitlines(keepends=True)
        lines[line - 1] = lines[line - 1].replace(BEFORE, AFTER)
        require("".join(lines) == fixed)
    else:
        require(not any(folder.iterdir()))
        steps.mkdir()
    approved = faulty if mode == "start" else fixed
    save(source, approved.encode("utf-8"))
    require(read(source) == approved.encode("utf-8"))
    # Compile the trusted in-memory version, not a mutable file or an import from cwd.
    job = {}
    exec(compile(approved, "job.py", "exec"), job)
    return job, diff, pending


def run(folder, mode):
    job, diff, pending = prepare(folder, mode)
    ctx = Checkpoints(folder, mode == "resume")
    rows = job["collect"](ctx)
    try:
        total = ctx.step("transform", LABEL, lambda: job["transform"](rows))
    except KeyError as exc:
        frame = exc.__traceback__
        while frame.tb_next:
            frame = frame.tb_next
        require(mode == "start" and exc.args == ("message_count",))
        require(frame.tb_frame.f_code is job["transform"].__code__ and frame.tb_lineno == diff["line"])
        failure = dict(name=LABEL, status="failed", value=None, reused=False)
        save(folder / "pending.json", pending)
        return dict(status="needs_fix", completed=len(ctx.steps), reused=0, total=None,
                    validated=False, steps=ctx.steps + [failure], **diff)

    require(mode != "start" and validate(rows, total))
    summary = dict(completed=len(ctx.steps), reused=sum(step["reused"] for step in ctx.steps),
                   validated=True)
    save(folder / "validated.json", encoded(dict(run=folder.name, **summary)))
    if mode == "resume":
        (folder / "pending.json").unlink()
    return dict(status="success", steps=ctx.steps, total=total, **summary,
                **(diff if mode == "resume" else {}))


if __name__ == "__main__":
    try:
        print(json.dumps(run(Path(sys.argv[2]), sys.argv[1])))
    except (ValueError, FileNotFoundError, FileExistsError):
        sys.exit(2)
