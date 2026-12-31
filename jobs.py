"""Local, CLI-approved Python entry points. Trusted scripts run as the current user."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import secrets
import signal
import sqlite3
import subprocess
import sys
import threading
from contextlib import contextmanager

TIMEOUT_SECONDS = 300
MAX_LOG_BYTES = 128 * 1024
_TRUNCATED = b"\n[output truncated]\n"
_JOB_ID = re.compile(r"job-[0-9a-f]{16}")


@contextmanager
def _registry(home):
    db = sqlite3.connect(Path(home) / "jobs.sqlite3", timeout=5)
    try:
        db.row_factory = sqlite3.Row
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS authorized_jobs(
                id TEXT PRIMARY KEY, location TEXT UNIQUE NOT NULL,
                path TEXT NOT NULL, name TEXT NOT NULL, digest TEXT NOT NULL,
                revision TEXT NOT NULL
            )""")
            yield db
    finally:
        db.close()


def _valid_id(value):
    return isinstance(value, str) and _JOB_ID.fullmatch(value) is not None


def _fingerprint(path):
    if not path.is_file() or path.suffix.lower() != ".py":
        raise ValueError("请选择可读取的本地 .py 文件")
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(128 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _public(row):
    try:
        current = _fingerprint(Path(row["path"]))
        reason = "" if current == row["digest"] else "脚本已修改，请在本机重新授权"
    except (ValueError, OSError):
        reason = "脚本不存在或无法读取"
    return dict(id=row["id"], name=row["name"], ready=not reason, reason=reason,
                revision=row["revision"])


def register(home: Path, script: Path, name: str) -> dict:
    """Explicit local authorization. Reauthorizing the same file preserves its ID."""
    try:
        path = Path(script).expanduser()
        if str(path).startswith(("\\\\", "//")):
            raise ValueError
        path = path.resolve(strict=True)
        if str(path).startswith(("\\\\", "//")):
            raise ValueError
        digest = _fingerprint(path)
    except (TypeError, RuntimeError, OSError, ValueError):
        raise ValueError("请选择可读取的本地 .py 文件") from None
    if not isinstance(name, str):
        raise ValueError("请输入任务名称")
    name = name.strip() or path.stem
    if not name.isprintable() or len(name) > 100 or "/" in name or "\\" in name:
        raise ValueError("任务名称最多 100 个可见字符，不能包含路径分隔符")
    location = os.path.normcase(str(path))
    with _registry(home) as db:
        db.execute("""INSERT INTO authorized_jobs(id, location, path, name, digest, revision)
                      VALUES(?, ?, ?, ?, ?, ?) ON CONFLICT(location) DO UPDATE SET
                      revision=CASE WHEN digest=excluded.digest THEN revision
                                    ELSE excluded.revision END,
                      path=excluded.path, name=excluded.name, digest=excluded.digest""",
                   ("job-" + secrets.token_hex(8), location, str(path), name, digest,
                    secrets.token_hex(16)))
        row = db.execute("SELECT * FROM authorized_jobs WHERE location=?", (location,)).fetchone()
    return _public(row)


def remove(home: Path, job_id: str) -> None:
    """Revoke future runs. A running process is independent of the registry."""
    if not _valid_id(job_id):
        raise ValueError("未找到已授权的任务")
    with _registry(home) as db:
        if not db.execute("DELETE FROM authorized_jobs WHERE id=?", (job_id,)).rowcount:
            raise ValueError("未找到已授权的任务")


def list_jobs(home: Path) -> list[dict]:
    with _registry(home) as db:
        rows = db.execute("SELECT * FROM authorized_jobs ORDER BY rowid").fetchall()
    return [_public(row) for row in rows]


# Check again in the worker and compile the very bytes checked. A file replacement
# between the parent check and the worker's read must never run the new contents.
# Imports, Python startup hooks and other files are part of the trusted environment.
_ENTRY = """
def _launch():
    import sys
    sys.argv.pop(0)
    expected = sys.argv.pop()
    filename = sys.argv[0]
    with open(filename, "rb") as fh:
        source = fh.read()
    if sys.path and sys.path[0] == "":
        sys.path.pop(0)
    import hashlib
    if hashlib.sha256(source).hexdigest() != expected:
        raise SystemExit("Script changed before execution")
    import os
    sys.path.insert(0, os.path.dirname(filename))
    scope = vars(sys.modules["__main__"])
    scope.pop("_launch", None)
    scope["__file__"] = filename
    exec(compile(source, filename, "exec"), scope)
_launch()
"""


def _capture(stream, log):
    """Keep draining both output channels even after reaching the storage cap."""
    with stream, log:
        remaining = MAX_LOG_BYTES - len(_TRUNCATED)
        truncated = False
        while block := stream.read1(32768):
            if truncated:
                continue
            try:
                log.write(block[:remaining])
                if len(block) > remaining:
                    log.write(_TRUNCATED)
                    truncated = True
                remaining -= min(remaining, len(block))
            except OSError:
                truncated = True


def _stop_tree(proc):
    if os.name == "nt":
        taskkill = Path(os.environ["SystemRoot"]) / "System32" / "taskkill.exe"
        try:
            subprocess.run([str(taskkill), "/PID", str(proc.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=subprocess.CREATE_NO_WINDOW, timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            pass
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
    if proc.poll() is None:
        proc.kill()
    proc.wait()


def _failed(message, code=None):
    return dict(status="failed", message=message, exit_code=code)


def run(home: Path, job_id: str, run_dir: Path, *, expected_revision: str | None = None) -> dict:
    """Run only an approved ID. The caller allocates a private, empty run folder."""
    if not _valid_id(job_id):
        return _failed("未找到已授权的任务")
    with _registry(home) as db:
        row = db.execute("SELECT * FROM authorized_jobs WHERE id=?", (job_id,)).fetchone()
    if row is None:
        return _failed("未找到已授权的任务")
    if expected_revision is not None and expected_revision != row["revision"]:
        return _failed("任务版本已更新，请重新确认")
    job = _public(row)
    if not job["ready"]:
        return _failed(job["reason"])
    try:
        log = (Path(run_dir) / "output.log").open("xb", buffering=0)
    except OSError:
        return _failed("无法创建本次运行日志")
    try:
        proc = subprocess.Popen(
            [sys.executable, "-B", "-X", "utf8", "-c", _ENTRY, row["path"], row["digest"]],
            cwd=Path(row["path"]).parent, stdin=subprocess.DEVNULL,
            env={k: v for k, v in os.environ.items() if not k.upper().startswith("FENGBAI_")},
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, shell=False,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            start_new_session=os.name != "nt",
        )
    except OSError:
        log.close()
        return _failed("无法启动 Python 进程")
    capture = threading.Thread(target=_capture, args=(proc.stdout, log), daemon=True)
    capture.start()
    try:
        code = proc.wait(timeout=TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        _stop_tree(proc)
        return _failed(f"脚本执行超过 {TIMEOUT_SECONDS} 秒，已停止")
    finally:
        capture.join(timeout=2)
    if code != 0:
        return _failed(f"进程退出码为 {code}，请查看本地运行日志", code)
    return dict(status="success", message="脚本正常退出", exit_code=0)
