"""Lightweight decorator SDK and pure-AST static inspector for FengBai single-file scripts.

Users can decorate normal Python functions with @step, @healable, and @validate without
creating project.json or directory trees. Inspecting a script NEVER imports or executes it.
"""
from __future__ import annotations

import ast
import hashlib
import importlib.metadata
import importlib.util
import json
from pathlib import Path
import re
import sys
import uuid

MAX_SCRIPT_BYTES = 256 * 1024
STDLIB_MODULES = frozenset(getattr(sys, "stdlib_module_names", ()))


def step(fn=None, *, name: str = ""):
    """Mark a repeatable data-collection step whose result is checkpointed."""
    def wrap(func):
        func.__fengbai_role__ = "step"
        func.__fengbai_step_name__ = name or func.__name__
        return func
    return wrap(fn) if fn is not None else wrap


def healable(fn=None, *, timeout: int = 300):
    """Mark a pure transformation function eligible for zero-sample AI self-healing."""
    def wrap(func):
        func.__fengbai_role__ = "healable"
        func.__fengbai_timeout__ = timeout
        return func
    return wrap(fn) if fn is not None else wrap


def validate(fn):
    """Mark a business assertion function. Passing returns None or True; raising AssertionError triggers repair."""
    fn.__fengbai_role__ = "validate"
    return fn


def _decorator_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Call):
        return _decorator_name(node.func)
    return ""


def _decorator_kw(node: ast.AST, key: str):
    for dec in getattr(node, "decorator_list", ()):
        if isinstance(dec, ast.Call):
            for kw in dec.keywords:
                if kw.arg == key and isinstance(kw.value, ast.Constant):
                    return kw.value.value
    return None


def _installed_names() -> set[str]:
    names = set()
    try:
        for dist in importlib.metadata.distributions():
            meta = dist.metadata
            raw = meta["Name"] if meta is not None else ""
            if isinstance(raw, str) and raw:
                names.add(re.sub(r"[-_.]+", "-", raw).lower())
    except Exception:
        pass
    return names


def _check_dependency(mod: str, installed: set[str]) -> str:
    if mod in STDLIB_MODULES or mod in ("fengbai", "fengbai_sdk"):
        return "stdlib"
    norm = re.sub(r"[-_.]+", "-", mod).lower()
    if norm in installed:
        return "installed"
    try:
        if importlib.util.find_spec(mod) is not None:
            return "installed"
    except (ImportError, ValueError, ModuleNotFoundError):
        pass
    return "missing"


def _is_pure_literal_assign(node: ast.stmt) -> bool:
    if isinstance(node, ast.Assign):
        value = node.value
    elif isinstance(node, ast.AnnAssign) and node.value is not None:
        value = node.value
    else:
        return False
    try:
        ast.literal_eval(value)
        return True
    except Exception:
        return False


def _step_args_ok(step_node: ast.FunctionDef) -> bool:
    """A @step collector must be callable with zero required arguments."""
    total_pos = len(step_node.args.posonlyargs) + len(step_node.args.args)
    if total_pos != len(step_node.args.defaults):
        return False
    if any(d is None for d in step_node.args.kw_defaults):
        return False
    return True


def _signature_ok(heal_node: ast.FunctionDef | None, step_nodes: list[ast.FunctionDef]) -> bool:
    if heal_node is None or not step_nodes:
        return False
    if not all(_step_args_ok(s) for s in step_nodes):
        return False
    step_count = len(step_nodes)
    n_args = len(heal_node.args.args)
    if heal_node.args.vararg or heal_node.args.kwonlyargs or heal_node.args.posonlyargs:
        return False
    if step_count == 1:
        return n_args == 1
    return n_args in (1, step_count)


def inspect_script(source_or_path: Path | str) -> dict:
    """Statically inspect a Python script using AST only. Never imports or executes user code."""
    if isinstance(source_or_path, Path):
        data = source_or_path.read_bytes()
        if len(data) > MAX_SCRIPT_BYTES:
            raise ValueError("脚本文件过大（上限 256 KiB）。")
        source = data.decode("utf-8-sig")
        filename = source_or_path.name
    else:
        if not isinstance(source_or_path, str) or len(source_or_path.encode("utf-8")) > MAX_SCRIPT_BYTES:
            raise ValueError("脚本内容无效或超过 256 KiB 上限。")
        source = source_or_path
        filename = "<snippet>.py"
    try:
        tree = ast.parse(source, filename=filename)
    except SyntaxError as exc:
        raise ValueError(f"Python 语法错误（第 {exc.lineno or 1} 行）。") from None

    steps: list[str] = []
    step_nodes: list[ast.FunctionDef] = []
    healables: list[str] = []
    heal_node: ast.FunctionDef | None = None
    validators: list[str] = []
    imports: set[str] = set()
    side_effects = False

    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            roles = {_decorator_name(d) for d in node.decorator_list}
            if "step" in roles:
                steps.append(node.name)
                step_nodes.append(node)
            if "healable" in roles:
                healables.append(node.name)
                heal_node = node
            if "validate" in roles:
                validators.append(node.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module and node.level == 0:
                imports.add(node.module.split(".")[0])
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            if any(isinstance(n, ast.Call) for n in ast.walk(node)):
                side_effects = True
        elif isinstance(node, ast.If):
            cond = ast.dump(node.test)
            if "'__name__'" not in cond or "'__main__'" not in cond:
                if any(isinstance(n, ast.Call) for n in ast.walk(node)):
                    side_effects = True
        elif isinstance(node, ast.Expr) and not isinstance(node.value, ast.Constant):
            if any(isinstance(n, ast.Call) for n in ast.walk(node)):
                side_effects = True

    installed = _installed_names()
    deps = [
        {"name": mod, "status": _check_dependency(mod, installed)}
        for mod in sorted(imports)
        if mod not in ("fengbai", "fengbai_sdk")
    ]
    missing = [d["name"] for d in deps if d["status"] == "missing"]
    sig_ok = len(healables) == 1 and _signature_ok(heal_node, step_nodes)
    return {
        "python": ".".join(str(x) for x in sys.version_info[:3]),
        "executable": Path(sys.executable).name,
        "steps": steps,
        "healable": healables[0] if len(healables) == 1 else "",
        "healables": healables,
        "validator": validators[0] if len(validators) == 1 else "",
        "hasTopLevelSideEffects": side_effects,
        "signatureValid": sig_ok,
        "dependencies": deps,
        "missing": missing,
        "readyForAutoHeal": sig_ok,
    }


def _strip_fengbai_decorators(fn: ast.FunctionDef) -> ast.FunctionDef:
    fn_copy = ast.FunctionDef(
        name=fn.name, args=fn.args, body=fn.body,
        decorator_list=[d for d in fn.decorator_list if _decorator_name(d) not in {"step", "healable", "validate"}],
        returns=fn.returns, type_comment=fn.type_comment,
    )
    return ast.fix_missing_locations(fn_copy)


def _strip_fengbai_imports(nodes: list[ast.stmt], constants_only: bool = False) -> list[str]:
    snippets = []
    for node in nodes:
        if isinstance(node, ast.ImportFrom) and node.module in ("fengbai", "fengbai_sdk"):
            continue
        if isinstance(node, ast.Import):
            kept = [a for a in node.names if a.name not in ("fengbai", "fengbai_sdk")]
            if not kept:
                continue
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            snippets.append(ast.unparse(node))
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            if constants_only:
                if _is_pure_literal_assign(node):
                    snippets.append(ast.unparse(node))
            else:
                snippets.append(ast.unparse(node))
    return snippets


def compile_decorator_project(script_path: Path, out_dir: Path, name: str = "") -> dict:
    """Compile a single @step/@healable/@validate .py file into a managed replay project."""
    script_path = Path(script_path).resolve(strict=True)
    raw = script_path.read_bytes()
    if len(raw) > MAX_SCRIPT_BYTES:
        raise ValueError("脚本文件过大（上限 256 KiB）。")
    source = raw.decode("utf-8-sig")
    info = inspect_script(source)
    if len(info["healables"]) != 1:
        raise ValueError("单文件自愈脚本需要且只能包含一个 @healable 函数。")
    if not info["steps"]:
        raise ValueError("单文件自愈脚本至少需要一个 @step 采集函数。")
    if not info["signatureValid"]:
        raise ValueError("@healable 函数参数数量须为 1（接收步骤结果列表）或等于 @step 数量。")

    tree = ast.parse(source, filename=script_path.name)
    job_headers = _strip_fengbai_imports(tree.body, constants_only=False)
    val_headers = _strip_fengbai_imports(tree.body, constants_only=True)
    step_fns, heal_fn, val_fn, extra_fns = [], None, None, []
    step_keys = []
    heal_timeout = 300
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef):
            continue
        roles = {_decorator_name(d) for d in node.decorator_list}
        cleaned = _strip_fengbai_decorators(node)
        if "step" in roles:
            custom_key = _decorator_kw(node, "name")
            skey = custom_key if (isinstance(custom_key, str) and custom_key.isidentifier()) else node.name
            if skey in step_keys or skey == "transform":
                skey = node.name
            step_keys.append(skey)
            step_fns.append(cleaned)
        elif "healable" in roles:
            raw_to = _decorator_kw(node, "timeout")
            if type(raw_to) is int and 5 <= raw_to <= 3600:
                heal_timeout = raw_to
            heal_fn = cleaned
        elif "validate" in roles:
            val_fn = cleaned
        else:
            extra_fns.append(cleaned)

    assert heal_fn is not None
    extra_code = [ast.unparse(fn) for fn in extra_fns]
    job_prefix = "\n\n".join([*job_headers, *extra_code])
    val_prefix = "\n\n".join([*val_headers, *extra_code])

    step_defs = "\n\n".join(ast.unparse(fn) for fn in step_fns)
    if len(step_fns) == 1:
        sname = step_fns[0].name
        skey = step_keys[0]
        collect_body = f"def collect(ctx):\n    return ctx.step({skey!r}, lambda _t: {sname}(), replay_safe=True)"
    else:
        calls = ",\n        ".join(
            f"ctx.step({skey!r}, lambda _t: {fn.name}(), replay_safe=True)"
            for skey, fn in zip(step_keys, step_fns)
        )
        collect_body = f"def collect(ctx):\n    return [\n        {calls},\n    ]"

    # Rename the @healable function to `transform` and unpack multi-step args if needed.
    orig_params = [a.arg for a in heal_fn.args.args]
    heal_fn.name = "transform"
    if len(step_fns) > 1 and len(orig_params) == len(step_fns):
        unpack_target = ast.Tuple(elts=[ast.Name(id=p, ctx=ast.Store()) for p in orig_params], ctx=ast.Store())
        unpack_stmt = ast.Assign(targets=[unpack_target], value=ast.Name(id="inputs", ctx=ast.Load()))
        heal_fn.args = ast.arguments(posonlyargs=[], args=[ast.arg(arg="inputs")], kwonlyargs=[], kw_defaults=[], defaults=[])
        heal_fn.body = [unpack_stmt, *heal_fn.body]
        ast.fix_missing_locations(heal_fn)
    transform_code = ast.unparse(heal_fn)

    job_parts = ['"""Auto-compiled from a single-file FengBai decorator script."""']
    if job_prefix:
        job_parts.append(job_prefix)
    job_parts.extend([step_defs, collect_body, transform_code])
    job_code = "\n\n".join(job_parts) + "\n"

    # Strict validation: only True or None (from assert passing) is accepted.
    if val_fn is not None:
        val_args = len(val_fn.args.args)
        val_fn.name = "_user_validate"
        call_expr = "_user_validate(result)" if val_args == 1 else "_user_validate(inputs, result)"
        val_code = (
            '"""Validation compiled from @validate."""\n\n'
            + (val_prefix + "\n\n" if val_prefix else "")
            + ast.unparse(val_fn)
            + f"\n\n\ndef validate(inputs, result):\n    verdict = {call_expr}\n    return verdict is True or verdict is None\n"
        )
    else:
        val_code = (
            '"""Default sanity validation (add @validate for stronger assertions)."""\n\n\n'
            "def validate(inputs, result):\n    return result is not None\n"
        )

    main_code = (
        '"""Standalone runner."""\nfrom modules.job import collect, transform\nfrom validation import validate\n\n\n'
        "class _LocalCtx:\n    def step(self, _k, fn, **_kw):\n        return fn(_k)\n\n\n"
        'if __name__ == "__main__":\n    data = collect(_LocalCtx())\n    out = transform(data)\n'
        "    assert validate(data, out) is True\n    print(out)\n"
    )
    test_code = (
        '"""Generated smoke test verifying module structure."""\nimport unittest\n'
        "from modules import job\nfrom validation import validate\n\n\n"
        "class GeneratedSmokeTest(unittest.TestCase):\n"
        "    def test_entrypoints_exist(self):\n"
        "        self.assertTrue(callable(job.collect))\n"
        "        self.assertTrue(callable(job.transform))\n"
        "        self.assertTrue(callable(validate))\n"
    )

    display_name = (name or script_path.stem).strip()[:100]
    dir_hash = hashlib.sha256(str(script_path.parent).lower().encode("utf-8")).hexdigest()[:16]
    project_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"fengbai://decorator/{dir_hash}/{script_path.name.lower()}"))
    manifest = {
        "id": project_id,
        "name": display_name,
        "version": "1.0.0",
        "entry": "main.py",
        "fengbai": {
            "schema": 1,
            "ready": True,
            "mode": "replay",
            "use_host_packages": True,
            "require_tests": False,
            "schema_context": True,
            "allow_multiline": True,
            "timeout": heal_timeout,
        },
    }

    out_dir = Path(out_dir)
    (out_dir / "modules").mkdir(parents=True, exist_ok=True)
    (out_dir / "tests").mkdir(parents=True, exist_ok=True)
    (out_dir / "project.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "modules" / "__init__.py").write_text("", encoding="utf-8")
    (out_dir / "modules" / "job.py").write_text(job_code, encoding="utf-8")
    (out_dir / "validation.py").write_text(val_code, encoding="utf-8")
    (out_dir / "main.py").write_text(main_code, encoding="utf-8")
    (out_dir / "tests" / "test_job.py").write_text(test_code, encoding="utf-8")
    return {"project": project_id, "name": display_name, "inspection": info}
