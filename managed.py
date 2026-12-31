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

import fb_package
from jobs import _stop_tree

WORKER = Path(__file__).resolve().with_name("managed_worker.py")
JOB = "modules/job.py"
NAME_ERRORS = {"NameError", "UnboundLocalError"}
FIELD_ERRORS = {"KeyError", "TypeError", "AttributeError", "ValueError", "IndexError", "ValidationError"}
MAX_SOURCE = 16384
DEFAULT_TIMEOUT = 180
SAFE_BUILTINS = frozenset({
    "int", "float", "str", "bool", "len", "sum", "min", "max", "abs", "round",
    "sorted", "list", "dict", "set", "tuple", "enumerate", "zip", "range",
    "isinstance", "all", "any", "reversed", "next", "iter",
})
SAFE_METHODS = frozenset({
    "get", "items", "keys", "values", "strip", "lstrip", "rstrip", "split",
    "rsplit", "replace", "lower", "upper", "startswith", "endswith", "isdigit",
    "append", "extend", "setdefault", "copy", "join", "count",
})
FORBIDDEN_NAMES = frozenset({
    "eval", "exec", "compile", "open", "input", "__import__", "getattr",
    "setattr", "delattr", "globals", "locals", "vars", "breakpoint", "exit", "quit",
})


def check(value):
    if not value:
        raise ValueError("受管项目、修复范围或测试校验未通过。")


def ordinary(path, directory=False):
    meta = path.lstat()
    check(not getattr(meta, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    check(stat.S_ISDIR(meta.st_mode) if directory else stat.S_ISREG(meta.st_mode))


ALLOWED_AST_NODES = (
    ast.FunctionDef, ast.arguments, ast.arg, ast.keyword,
    ast.Return, ast.Assign, ast.AugAssign, ast.For, ast.If, ast.Expr, ast.Pass, ast.Break, ast.Continue,
    ast.Name, ast.Constant, ast.List, ast.Tuple, ast.Dict, ast.Set,
    ast.Subscript, ast.Slice, ast.Attribute, ast.Call,
    ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.IfExp,
    ast.GeneratorExp, ast.ListComp, ast.SetComp, ast.DictComp, ast.comprehension,
    ast.Load, ast.Store,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod,
    ast.UAdd, ast.USub, ast.Not, ast.And, ast.Or,
    ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn, ast.Is, ast.IsNot,
)


def snapshot(source):
    """Copy code, explicitly declared resources, tests and manifest only. Never package account data or logs."""
    ordinary(source, True)
    manifest_file = Path(source) / "project.json"
    ordinary(manifest_file)
    resources = fb_package._declared_resources(manifest_file.read_bytes())
    files = {}
    total = 0
    for root, dirs, filenames in os.walk(source, followlinks=False):
        root_path = Path(root)
        kept_dirs = []
        for d in sorted(dirs):
            dp = root_path / d
            if d.startswith(".") or d.lower() in fb_package.IGNORED_DIRS:
                continue
            ordinary(dp, True)
            if os.path.lexists(dp / "pyvenv.cfg"):
                continue
            kept_dirs.append(d)
        dirs[:] = kept_dirs
        for name in sorted(filenames):
            file = root_path / name
            rel = file.relative_to(source).as_posix()
            if not fb_package._allowed_member(rel, resources):
                continue
            ordinary(file)
            total += file.stat().st_size
            check(len(files) < 500 and total <= 8 * 1024 * 1024)
            files[rel] = file.read_bytes()
    check({"project.json", JOB, "validation.py"} <= files.keys())
    policy = json.loads(files["project.json"])["fengbai"]
    require_tests = policy.get("require_tests", True) is not False
    if require_tests:
        check(any(re.fullmatch(r"tests/test[^/]*\.py", name) for name in files))
    check("modules/legacy.py" not in files and "modules/effects.py" not in files)
    check(0 < len(files[JOB]) <= MAX_SOURCE)
    check(policy["schema"] == 1 and policy["mode"] == "replay" and policy["ready"] is True)
    check(not policy.get("delivery") and not policy.get("health"))
    fields = policy.get("fields", {})
    check(isinstance(fields, dict) and len(fields) <= 16)
    check(all(isinstance(s, str) and re.fullmatch(r"[a-z_][a-z0-9_]{0,31}", s) and "__" not in s
              for pair in fields.items() for s in pair))
    check(not set(fields).intersection(fields.values()))
    return files


def _schema_keys(schema) -> set[str]:
    found = set()
    stack = [schema]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            for k, v in node.items():
                if isinstance(k, str) and k != "<dynamic_key>":
                    found.add(k)
                stack.append(v)
        elif isinstance(node, list):
            stack.extend(node)
    return found


def _scrubbed_validator_excerpt(raw_bytes: bytes, allowed_keys: set[str]) -> str:
    """Extract only the validate() AST and redact non-schema string literals so PII/constants never leak."""
    try:
        tree = ast.parse(raw_bytes.decode("utf-8-sig"))
    except Exception:
        return ""
    funcs = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ("validate", "_user_validate")]
    if not funcs:
        return ""

    class _Scrubber(ast.NodeTransformer):
        def visit_UnaryOp(self, node):
            if isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant):
                val = node.operand.value
                if isinstance(val, (int, float)) and not isinstance(val, bool) and val not in (0, 1):
                    return ast.copy_location(ast.Constant(value=-1), node)
            return self.generic_visit(node)

        def visit_Constant(self, node):
            if isinstance(node.value, str) and node.value and node.value not in allowed_keys:
                return ast.copy_location(ast.Constant(value="<redacted>"), node)
            if isinstance(node.value, (int, float)) and not isinstance(node.value, bool) and node.value not in (0, 1, -1):
                return ast.copy_location(ast.Constant(value=1 if isinstance(node.value, int) else 1.0), node)
            return node

    scrubber = _Scrubber()
    cleaned = [ast.unparse(ast.fix_missing_locations(scrubber.visit(fn))) for fn in funcs]
    return "\n\n".join(cleaned)[:1536]


def _verify_pure_transform_ast(fn: ast.FunctionDef, orig_fn: ast.FunctionDef, allowed_keys: set[str]) -> None:
    """Validate via an explicit AST whitelist that transform() stays pure and reads no module globals."""
    check(fn.name == "transform" and not fn.decorator_list and fn.returns is None)
    check(ast.dump(fn.args) == ast.dump(orig_fn.args))
    param_names = {
        a.arg for a in (
            *fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs,
            *([fn.args.vararg] if fn.args.vararg else []),
            *([fn.args.kwarg] if fn.args.kwarg else []),
        )
    }
    check(all(not p.startswith("_") for p in param_names))
    existing_strings = {
        n.value for n in ast.walk(orig_fn) if isinstance(n, ast.Constant) and isinstance(n.value, str)
    }
    valid_strings = existing_strings | allowed_keys
    assigned_vars = {
        n.id for n in ast.walk(fn) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
    }
    check(not (assigned_vars & SAFE_BUILTINS) and not (param_names & SAFE_BUILTINS))
    check(all(not n.startswith("_") for n in assigned_vars))
    local_vars = set(param_names) | assigned_vars
    for node in ast.walk(fn):
        check(isinstance(node, ALLOWED_AST_NODES))
        if isinstance(node, ast.FunctionDef) and node is not fn:
            raise ValueError("禁止在修复函数中嵌套定义新函数。")
        if isinstance(node, ast.Expr) and not isinstance(node.value, ast.Constant):
            # Disallow standalone side-effect expression statements; allow docstrings only.
            check(isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Attribute)
                  and node.value.func.attr in ("append", "extend", "setdefault"))
        if isinstance(node, ast.Name):
            check(node.id not in FORBIDDEN_NAMES and not node.id.startswith("_"))
            if isinstance(node.ctx, ast.Load):
                check(node.id in local_vars or node.id in SAFE_BUILTINS)
        if isinstance(node, ast.Attribute):
            check(not node.attr.startswith("_") and node.attr in SAFE_METHODS)
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                check(node.func.id in SAFE_BUILTINS)
            elif isinstance(node.func, ast.Attribute):
                check(node.func.attr in SAFE_METHODS)
            else:
                raise ValueError("修复函数包含未授权调用。")
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
            check(node.slice.value in valid_strings)
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get" and node.args
                and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
            check(node.args[0].value in valid_strings)


def install(folder, files):
    for name, data in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(data)


def context(files, error, line, schema=None, allow_multiline=False):
    check(error in NAME_ERRORS | FIELD_ERRORS and type(line) is int)
    code = files[JOB].decode("utf-8-sig")
    functions = [n for n in ast.parse(code).body if isinstance(n, ast.FunctionDef) and n.name == "transform"]
    check(len(functions) == 1)
    fn = functions[0]
    check(fn.lineno <= line <= fn.end_lineno)
    check(not any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda))
                  for n in ast.walk(fn) if n is not fn))
    lines = code.split("\n")
    before = lines[line - 1].strip()
    if not before and line != fn.lineno:
        line = fn.lineno
        before = lines[line - 1].strip()
    check(0 < len(before) <= 1024)
    policy = json.loads(files["project.json"])["fengbai"]
    fields = policy.get("fields", {})
    if error in FIELD_ERRORS and schema is None:
        check(fields)
    result = dict(error=error, line=line, before=before, source=ast.get_source_segment(code, fn), fields=fields)
    if schema is not None:
        result["schema"] = schema
        if error == "ValidationError" and "validation.py" in files:
            allowed_keys = set(fields.values()) | set(fields.keys()) | _schema_keys(schema)
            excerpt = _scrubbed_validator_excerpt(files["validation.py"], allowed_keys)
            if excerpt:
                result["validator"] = excerpt
    if allow_multiline:
        result["allow_multiline"] = True
    return result


def corrected(files, patch, schema=None, allow_multiline=None):
    """Match one AST node in strict mode, or validate a pure transform rewrite in schema mode."""
    check(isinstance(patch, dict) and set(patch) == {"error", "line", "before", "after"})
    error, line, after = patch["error"], patch["line"], patch["after"]
    policy = _policy(files)
    can_multiline = bool(policy.get("allow_multiline", False)) if allow_multiline is None else bool(allow_multiline)
    ctx = context(files, error, line, schema=schema, allow_multiline=can_multiline)
    check(ctx["before"] == patch["before"] and isinstance(after, str) and 0 < len(after) <= 8192)
    old = files[JOB]
    old_text = old.decode("utf-8-sig")
    tree = ast.parse(old_text)
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "transform")
    allowed_keys = set(ctx["fields"].values()) | set(ctx["fields"].keys()) | _schema_keys(schema)

    # Zero-sample mode: allow a pure rewritten `def transform(...)` only when allow_multiline is enabled.
    if schema is not None and can_multiline and after.lstrip().startswith("def transform("):
        candidate_mod = ast.parse(after)
        check(len(candidate_mod.body) == 1 and isinstance(candidate_mod.body[0], ast.FunctionDef))
        new_fn = candidate_mod.body[0]
        _verify_pure_transform_ast(new_fn, fn, allowed_keys)
        lines = old_text.splitlines(keepends=True)
        ending = "\r\n" if "\r\n" in old_text else "\n"
        rebuilt = "".join(lines[:fn.lineno - 1]) + after.rstrip() + ending + "".join(lines[fn.end_lineno:])
        new = rebuilt.encode("utf-8")
        check(0 < len(new) <= MAX_SOURCE and ast.dump(ast.parse(rebuilt)) != ast.dump(tree))
        return new

    check(after.splitlines() == [after] and after == after.strip() and after != ctx["before"])
    check(len(after) <= 1024)
    lines = old.split(b"\n")
    row = lines[line - 1]
    leading = row[:len(row) - len(row.lstrip())]
    replacement = leading + after.encode("utf-8") + row[len(row.rstrip()):]
    lines[line - 1] = replacement
    new = b"\n".join(lines)
    check(len(new) <= MAX_SOURCE)
    new_tree = ast.parse(new.decode("utf-8-sig"))
    target = ast.dump(new_tree)

    # Schema mode: permit single-line safe pure transform changes (nested path, int(), .get key, etc.).
    if schema is not None:
        new_fn = next((n for n in new_tree.body if isinstance(n, ast.FunctionDef) and n.name == "transform"), None)
        if new_fn is not None:
            orig_other = [ast.dump(n) for n in tree.body if n is not fn]
            new_other = [ast.dump(n) for n in new_tree.body if n is not new_fn]
            if orig_other == new_other:
                _verify_pure_transform_ast(new_fn, fn, allowed_keys)
                return new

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


def repair_policy(policy: dict, err_name: str) -> tuple[bool, bool]:
    """Single source of truth for schema and multiline authorization (worker & controller)."""
    raw_sc = policy.get("schema_context")
    use_schema = True if raw_sc is True else (False if raw_sc is False else not policy.get("fields"))
    raw_ml = policy.get("allow_multiline")
    allow_ml = use_schema and (raw_ml is True or (raw_ml is None and err_name == "ValidationError"))
    return use_schema, allow_ml


def _policy(files) -> dict:
    try:
        return json.loads(files["project.json"])["fengbai"]
    except Exception:
        return {}


def child(folder, mode, policy=None):
    report = folder / ("report-" + mode + ".json")
    check(not report.exists())
    policy = policy or {}
    timeout = policy.get("timeout", DEFAULT_TIMEOUT)
    if type(timeout) is not int or not 5 <= timeout <= 3600:
        timeout = DEFAULT_TIMEOUT
    use_host = bool(policy.get("use_host_packages", False))
    keep_keys = {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "SSL_CERT_FILE"}
    if use_host:
        keep_keys |= {"PATH", "PATHEXT", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOME", "VIRTUAL_ENV"}
    env = {k: v for k, v in os.environ.items() if k.upper() in keep_keys}
    flags = [sys.executable]
    if not use_host:
        flags.append("-I")
    flags.extend(["-B", "-X", "utf8", str(WORKER), mode])
    proc = subprocess.Popen(
        flags, cwd=folder, env=env,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        start_new_session=os.name != "nt",
    )
    try:
        code = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _stop_tree(proc)
        raise ValueError("受管任务执行超时。") from None
    check(code == 0)
    ordinary(report)
    check(report.stat().st_size <= 2048)
    value = json.loads(report.read_bytes())
    check(isinstance(value, dict))
    return value


def tested(files, patch, schema=None, allow_multiline=None):
    policy = _policy(files)
    candidate = corrected(files, patch, schema=schema, allow_multiline=allow_multiline)
    with tempfile.TemporaryDirectory(prefix="fengbai-review-") as tmp:
        folder = Path(tmp)
        expected = {**files, JOB: candidate}
        install(folder / "project", expected)
        tests = child(folder, "tests", policy=policy)["tests"]
        require_tests = policy.get("require_tests", True) is not False
        check(type(tests) is int and ((0 < tests <= 100000) if require_tests else (0 <= tests <= 100000)))
        check(snapshot(folder / "project") == expected)
    return candidate, tests


def verify(source: Path, patch: dict, schema=None, allow_multiline=None) -> bytes:
    """Repeat policy checks and run tests against the controller's own immutable release."""
    try:
        original = snapshot(Path(source))
        data, _ = tested(original, patch, schema=schema, allow_multiline=allow_multiline)
        check(snapshot(Path(source)) == original)
        return data
    except Exception:
        raise ValueError("主控复测未通过。") from None


def evidence(folder):
    directory = folder / "steps"
    ordinary(directory, True)
    files = [folder / "inputs.json", *directory.iterdir()]
    skeleton = folder / "skeleton.json"
    if skeleton.exists():
        files.append(skeleton)
    hashes = {}
    for path in files:
        ordinary(path)
        hashes[path.name] = sha256(path.read_bytes()).digest()
    return hashes


def counts(receipt):
    done, reused = receipt["completed"], receipt["reused"]
    check(type(done) is int and type(reused) is int and 0 <= reused <= done <= 10001)
    return done, reused


def _read_skeleton(folder):
    path = folder / "skeleton.json"
    if not path.is_file():
        return None
    try:
        ordinary(path)
        return json.loads(path.read_bytes())
    except Exception:
        return None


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
        policy = _policy(original)
        project = folder / "project"
        install(project, original)
        message = "运行失败，未取得有效的业务校验结果。"
        data = child(folder, "run", policy=policy)
        done, reused = counts(data)
        check(reused == 0 and snapshot(project) == original)
        result.update(completed=done)
        if data["validated"] is not True:
            message = "故障超出可修复范围，未执行自动重试。"
            err_name, err_line = data["error"], data["line"]
            use_schema, allow_ml = repair_policy(policy, err_name)
            schema = _read_skeleton(folder) if use_schema else None
            ctx = context(original, err_name, err_line, schema=schema, allow_multiline=allow_ml)
            if schema is not None:
                result["schema"] = schema
            if propose is None:
                return dict(result, message="执行设备未配置 AI，已停止，未修改代码。")
            saved = evidence(folder)
            message = "执行设备的 AI 调用失败，未修改代码。"
            answer = propose(ctx.copy())
            message = "AI 修改超出授权范围，或项目测试未通过。"
            check(isinstance(answer, str))
            patch = dict(error=ctx["error"], line=ctx["line"], before=ctx["before"], after=answer.strip())
            candidate, result["tests"] = tested(original, patch, schema=schema, allow_multiline=allow_ml)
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
            data = child(folder, "resume", policy=policy)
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
