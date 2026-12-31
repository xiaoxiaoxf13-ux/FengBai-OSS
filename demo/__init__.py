"""Run a fixed, offline example. Each attempt gets its own Python process."""
import json
from pathlib import Path
import subprocess
import sys

_WORKER = Path(__file__).resolve().with_name("worker.py")


def _invoke(folder: Path, mode: str) -> dict:
    folder = Path(folder)
    if not folder.is_absolute() or not folder.is_dir():
        raise ValueError("演示需要已创建的绝对运行目录。")
    try:
        proc = subprocess.run(
            [sys.executable, "-I", "-S", "-B", "-X", "utf8", str(_WORKER), mode, str(folder)],
            cwd=_WORKER.parent,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("演示超时，请重新开始。") from exc
    if proc.returncode == 2:
        raise ValueError("演示记录不匹配、已过期或已处理，请开始新的演示。")
    if proc.returncode:
        raise RuntimeError("演示执行失败，请检查运行目录或重新安装示例。")
    return json.loads(proc.stdout)


def start(folder: Path) -> dict:
    """Read two batches and reproduce a real field mismatch."""
    return _invoke(folder, "start")


def resume(folder: Path) -> dict:
    """Apply only the preset field correction and reuse both batch receipts."""
    return _invoke(folder, "resume")


def run_clean(folder: Path) -> dict:
    """Run an independent, corrected example from the beginning."""
    return _invoke(folder, "clean")
