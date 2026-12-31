"""Managed replay projects. Execution requires a separately trusted project and version.

Only transform is eligible. Changes are limited to one declared field lookup or an
undefined parameter reference. This is isolation from the source tree, not a sandbox.
"""
from __future__ import annotations

import ast
import builtins
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

WORKER = Path(__file__).resolve().with_name("managed_worker.py")
JOB = "modules/job.py"
NAME_ERRORS = {"NameError", "UnboundLocalError"}
FIELD_ERRORS = {"KeyError", "TypeError", "AttributeError"}
MAX_SOURCE = 16384


def check(value):
    if not value:
        raise ValueError("受管项目、修复范围或测试校验未通过。")


def ordinary(path, directory=False):
    meta = path.lstat()
    check(not getattr(meta, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    check(stat.S_ISDIR(meta.st_mode) if directory else stat.S_ISREG(meta.st_mode))


def snapshot(source):
    """Copy code, tests and the manifest only. Never package account data or logs."""
    ordinary(source, True)
    files = {}
    total = 0
    for base in (source, source / "modules", source / "tests"):
        ordinary(base, True)
        paths = base.iterdir() if base == source else base.rglob("*")
        for file in paths:
            if file.name == "__pycache__" or "__pycache__" in file.relative_to(source).parts:
                continue
            if file.is_dir():
                ordinary(file, True)
                continue
            if file.suffix != ".py" and file.name not in ("project.json", "requirements.txt"):
                continue
            ordinary(file)
            total += file.stat().st_size
            check(len(files) < 500 and total <= 8 * 1024 * 1024)
            files[file.relative_to(source).as_posix()] = file.read_bytes()
    check({"project.json", JOB, "validation.py"} <= files.keys())
    check(any(re.fullmatch(r"tests/test[^/]*\.py", name) for name in files))
    check("modules/legacy.py" not in files and "modules/effects.py" not in files)
    check(0 < len(files[JOB]) <= MAX_SOURCE)
    policy = json.loads(files["project.json"])["fengbai"]
    check(policy["schema"] == 1 and policy["mode"] == "replay" and policy["ready"] is True)
    check(not policy.get("delivery") and not policy.get("health"))
    fields = policy.get("fields", {})
    check(isinstance(fields, dict) and len(fields) <= 16)
    check(all(isinstance(s, str) and re.fullmatch(r"[a-z_][a-z0-9_]{0,31}", s) and "__" not in s
              for pair in fields.items() for s in pair))
    check(not set(fields).intersection(fields.values()))
    return files


def install(folder, files):
    for name, data in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(data)


def context(files, error, line):
    check(error in NAME_ERRORS | FIELD_ERRORS and type(line) is int)
    code = files[JOB].decode("utf-8-sig")
    functions = [n for n in ast.parse(code).body if isinstance(n, ast.FunctionDef) and n.name == "transform"]
    check(len(functions) == 1)
    fn = functions[0]
    check(fn.lineno < line <= fn.end_lineno)
    check(not any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda))
                  for n in ast.walk(fn) if n is not fn))
    before = code.split("\n")[line - 1].strip()
    check(0 < len(before) <= 1024)
    fields = json.loads(files["project.json"])["fengbai"].get("fields", {})
    if error in FIELD_ERRORS:
        check(fields)
    return dict(error=error, line=line, before=before, source=ast.get_source_segment(code, fn), fields=fields)


def corrected(files, patch):
    """Match one AST node and keep everything outside that exact byte range unchanged."""
    check(isinstance(patch, dict) and set(patch) == {"error", "line", "before", "after"})
    error, line, after = patch["error"], patch["line"], patch["after"]
    ctx = context(files, error, line)
    check(ctx["before"] == patch["before"] and isinstance(after, str) and 0 < len(after) <= 1024)
    check(after.splitlines() == [after] and after == after.strip() and after != ctx["before"])
    old = files[JOB]
    lines = old.split(b"\n")
    row = lines[line - 1]
    leading = row[:len(row) - len(row.lstrip())]
    replacement = leading + after.encode("utf-8") + row[len(row.rstrip()):]
    lines[line - 1] = replacement
    new = b"\n".join(lines)
    check(len(new) <= MAX_SOURCE)
    tree = ast.parse(old.decode("utf-8-sig"))
    target = ast.dump(ast.parse(new.decode("utf-8-sig")))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "transform")
    args = {p.arg for p in fn.args.args if not p.arg.startswith("_")}
    names = set(dir(builtins)) | args
    names.update(n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store))
    names.update(n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef)))
    names.update(n.asname or n.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.alias))
    calls = {x for n in ast.walk(fn) if isinstance(n, ast.Call) for x in ast.walk(n.func)}
    for node in ast.walk(fn):
        if getattr(node, "lineno", None) != line:
            continue
        if error in NAME_ERRORS:
            if (not isinstance(node, ast.Name) or not isinstance(node.ctx, ast.Load)
                    or node in calls or node.id in names or node.id.startswith("_")):
                continue
            field = "id"
            options = args
        else:
            if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load) and isinstance(node.value, ast.Name):
                node = node.slice
            elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                  and node.func.attr == "get" and isinstance(node.func.value, ast.Name) and node.args):
                node = node.args[0]
            else:
                continue
            if not isinstance(node, ast.Constant) or node.value not in ctx["fields"]:
                continue
            field = "value"
            options = [ctx["fields"][node.value]]
        if node.lineno != line or node.end_lineno != line:
            continue
        prefix, suffix = row[:node.col_offset], row[node.end_col_offset:]
        if not replacement.startswith(prefix) or not replacement.endswith(suffix):
            continue
        token = replacement[len(prefix):len(replacement) - len(suffix)]
        previous = getattr(node, field)
        for option in options:
            allowed = [option] if field == "id" else [repr(option), json.dumps(option)]
            if token.decode("utf-8") not in allowed:
                continue
            setattr(node, field, option)
            if ast.dump(tree) == target:
                return new
            setattr(node, field, previous)
    raise ValueError("模型修改不在授权范围内。")


def child(folder, mode):
    report = folder / ("report-" + mode + ".json")
    check(not report.exists())
    env = {k: v for k, v in os.environ.items() if k.upper() in {"SYSTEMROOT", "WINDIR", "TEMP", "TMP"}}
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", str(WORKER), mode], cwd=folder, env=env,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=60,
    )
    check(result.returncode == 0)
    ordinary(report)
    check(report.stat().st_size <= 2048)
    value = json.loads(report.read_bytes())
    check(isinstance(value, dict))
    return value


def tested(files, patch):
    candidate = corrected(files, patch)
    with tempfile.TemporaryDirectory(prefix="fengbai-review-") as tmp:
        folder = Path(tmp)
        expected = {**files, JOB: candidate}
        install(folder / "project", expected)
        tests = child(folder, "tests")["tests"]
        check(type(tests) is int and 0 < tests <= 100000 and snapshot(folder / "project") == expected)
    return candidate, tests


def verify(source: Path, patch: dict) -> bytes:
    """Repeat policy checks and run tests against the controller's own immutable release."""
    try:
        original = snapshot(Path(source))
        data, _ = tested(original, patch)
        check(snapshot(Path(source)) == original)
        return data
    except Exception:
        raise ValueError("主控复测未通过。") from None


def evidence(folder):
    directory = folder / "steps"
    ordinary(directory, True)
    files = [folder / "inputs.json", *directory.iterdir()]
    hashes = {}
    for path in files:
        ordinary(path)
        hashes[path.name] = sha256(path.read_bytes()).digest()
    return hashes


def counts(receipt):
    done, reused = receipt["completed"], receipt["reused"]
    check(type(done) is int and type(reused) is int and 0 <= reused <= done <= 10001)
    return done, reused


def run(source: Path, run_dir: Path, propose=None) -> dict:
    """Execute an authorized replay project. A failed repair never falls back to a fixture."""
    result = dict(status="failed", validated=False, completed=0, reused=0, repaired=False, tests=0)
    message = "受管项目不完整或不符合可重放策略。"
    try:
        source, folder = Path(source), Path(run_dir)
        ordinary(folder, True)
        check(not any(folder.iterdir()) and not folder.resolve().is_relative_to(source.resolve()))
        with (folder / "run.claim").open("xb"):
            pass
        original = snapshot(source)
        project = folder / "project"
        install(project, original)
        message = "运行失败，未取得有效的业务校验结果。"
        data = child(folder, "run")
        done, reused = counts(data)
        check(reused == 0 and snapshot(project) == original)
        result.update(completed=done)
        if data["validated"] is not True:
            message = "故障超出可修复范围，未执行自动重试。"
            ctx = context(original, data["error"], data["line"])
            if propose is None:
                return dict(result, message="执行设备未配置 AI，已停止，未修改代码。")
            saved = evidence(folder)
            message = "执行设备的 AI 调用失败，未修改代码。"
            answer = propose(ctx.copy())
            message = "AI 修改超出授权范围，或项目测试未通过。"
            check(isinstance(answer, str))
            patch = dict(error=ctx["error"], line=ctx["line"], before=ctx["before"], after=answer.strip())
            candidate, result["tests"] = tested(original, patch)
            message = "代码或断点记录有变化，已停止续跑。"
            check(snapshot(source) == original and snapshot(project) == original and evidence(folder) == saved)
            check(not (folder / "validated.json").exists())
            with (folder / "resume.claim").open("xb"):
                pass
            tmp = project / "modules" / "job.tmp"
            with tmp.open("xb") as stream:
                stream.write(candidate)
            tmp.replace(project / JOB)
            message = "修复后续跑未通过业务校验，已停止。"
            data = child(folder, "resume")
            completed, reused = counts(data)
            check(data["validated"] is True and reused == done and completed == done + 1)
            check(snapshot(project) == {**original, JOB: candidate})
            result.update(completed=completed, reused=reused, patch=patch, repaired=True)
        check(data["validated"] is True and result["completed"] >= 1)
        check(json.loads((folder / "validated.json").read_bytes()) == dict(run=folder.name, **data))
        return dict(result, status="success", validated=True,
                    message="执行设备 AI 已修复并通过续跑校验。" if result["repaired"] else "业务校验通过。")
    except Exception:
        result.pop("patch", None)
        return dict(result, repaired=False, message=message)
