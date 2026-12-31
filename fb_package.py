"""Deterministic project packaging and atomic release installation.

Pure standard library. Building never imports or executes project code; installing
verifies the archive before touching disk and only checks declared dependencies
against importlib.metadata. Nothing here runs pip or uses the network.
"""
from collections.abc import Iterable
import hashlib
import hmac
import importlib.metadata
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import unicodedata
import zipfile

MAX_PACKAGE = 4 * 1024 * 1024      # 4 MiB, before and after compression
MAX_MEMBERS = 500
MAX_MANIFEST = 64 * 1024
MAX_POINTER = 64 * 1024
MAX_REL = 240
MAX_PART = 120
MAX_DEPTH = 16

LOCK_FILES = frozenset({"requirements.lock", "poetry.lock", "Pipfile.lock", "uv.lock", "pdm.lock", "pylock.toml"})
ROOT_ALLOWED = frozenset({"project.json", "requirements.txt"})
RESOURCE_EXTS = frozenset({".json", ".toml", ".yaml", ".yml", ".sql", ".csv", ".txt"})

IGNORED_DIRS = frozenset({
    "__pycache__", "venv", "env", "virtualenv", "node_modules", "site-packages", "build", "dist",
    ".git", ".hg", ".svn", ".idea", ".vscode", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    ".tox", ".nox", "wheels", ".eggs", "htmlcov",
    "private", "runs", "releases", "secrets", "credentials", "logs",
})

_HEX64 = re.compile(r"[0-9a-f]{64}")
_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {f"COM{i}" for i in "123456789"} | {f"LPT{i}" for i in "123456789"}
_BAD_CHARS = set('<>:"|?*\\/')

_TOKEN_PATTERNS = (
    re.compile(r"/open-apis/bot/(?:v2/)?hook/"
               r"(?!00000000-0000-0000-0000-000000000000(?:['\x22\s]|$))[0-9a-z_-]{16,}", re.I),
    re.compile(r"/(?:cgi-bin/webhook/send\?key|robot/send\?access_token)=[0-9a-z_-]{16,}", re.I),
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{35}"),
    re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_\-]{20,}"),
    re.compile(r"\bsk_live_[0-9A-Za-z]{16,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*://[^/\s:@'\"]+:[^/\s@'\"]+@[^\s/]+"),
    re.compile(r"\bbearer\s+[A-Za-z0-9._\-]{20,}", re.IGNORECASE),
)
_SECRET_ASSIGN = re.compile(
    r"""(?ix)
    \b(?:client[_-]?secret|secret[_-]?key|private[_-]?key|api[_-]?key|access[_-]?key|
         auth[_-]?token|access[_-]?token|password|passwd|pwd|secret|token|bearer)\b
    ["']?\s*(?::=|=|:)\s*(["'])([^"'\r\n]{6,})\1
    """,
)
_SECRET_ASSIGN_CN = re.compile(r"""(?:密码|口令|密钥|令牌|秘钥)\s*(?::=|=|:)\s*(["'])([^"'\r\n]{4,})\1""")
_PLACEHOLDER = ("<", "${", "{{", "%(", "%s", "os.", "os.environ", "environ", "env.", "getenv",
                "your", "xxx", "***", "...", "example", "placeholder", "dummy", "change", "replace",
                "请输入", "示例", "你的", "在此", "****")


# ---------------------------------------------------------------- helpers

def _linked(path: Path) -> bool:
    try:
        return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    except OSError:
        return False


def _canonical_uuid(value) -> str:
    if not isinstance(value, str):
        raise ValueError("项目 ID 必须是 UUID")
    text = value.strip()
    if not _UUID.fullmatch(text):
        raise ValueError("项目 ID 必须是 UUID")
    return text.lower()


def _check_component(part: str) -> None:
    if not part or part in (".", "..") or len(part) > MAX_PART:
        raise ValueError("包内路径不合法")
    if any(ch in _BAD_CHARS or ord(ch) < 32 or ord(ch) == 127 for ch in part):
        raise ValueError("包内路径含非法字符")
    if part[-1] in ". ":
        raise ValueError("包内路径不能以点或空格结尾")
    if part.split(".")[0].rstrip().upper() in _RESERVED:
        raise ValueError("包内路径含 Windows 保留名称")


def _check_rel(rel: str) -> str:
    if not isinstance(rel, str) or not rel or len(rel) > MAX_REL:
        raise ValueError("包内路径不合法")
    if "\\" in rel or rel.startswith("/") or ":" in rel:
        raise ValueError("包内路径不合法")
    parts = rel.split("/")
    if len(parts) > MAX_DEPTH:
        raise ValueError("包内目录层级过深")
    for part in parts:
        _check_component(part)
    return rel


def _validate_names(names: Iterable[str]) -> None:
    names = list(names)
    if not names:
        raise ValueError("包内没有文件")
    if len(names) > MAX_MEMBERS:
        raise ValueError("包内文件数量超过上限")
    keys = {}
    for rel in names:
        _check_rel(rel)
        key = unicodedata.normalize("NFC", rel).casefold()
        if key in keys:
            raise ValueError("包内存在重复或大小写冲突的路径")
        keys[key] = rel
    dirs = set()
    for key in keys:
        parts = key.split("/")
        for i in range(1, len(parts)):
            dirs.add("/".join(parts[:i]))
    for key in keys:
        if key in dirs:
            raise ValueError("包内路径文件与目录冲突")


def _allowed_member(rel: str, declared_resources: set[str] | None = None) -> bool:
    parts = rel.split("/")
    if any(part.startswith(".") or part.lower() in IGNORED_DIRS for part in parts):
        return False
    name = parts[-1].lower()
    if name in LOCK_FILES:
        return False
    if len(parts) == 1 and name in ROOT_ALLOWED:
        return True
    if name.endswith(".py"):
        return True
    if declared_resources is not None and rel in declared_resources:
        return any(name.endswith(ext) for ext in RESOURCE_EXTS)
    return False


def _declared_resources(raw_manifest: bytes) -> set[str]:
    try:
        meta = json.loads(raw_manifest.decode("utf-8-sig"))
    except Exception:
        return set()
    if not isinstance(meta, dict):
        return set()
    fb = meta.get("fengbai", {})
    if not isinstance(fb, dict):
        return set()
    res = fb.get("resources", [])
    if not isinstance(res, list) or len(res) > 100:
        raise ValueError("project.json 的 fengbai.resources 字段无效")
    allowed = set()
    for item in res:
        if not isinstance(item, str):
            raise ValueError("fengbai.resources 项必须是相对路径字符串")
        _check_rel(item)
        parts = item.split("/")
        if any(p.startswith(".") or p.lower() in IGNORED_DIRS for p in parts):
            raise ValueError(f"不允许打包私有或隐藏资源路径: {item}")
        low = parts[-1].lower()
        if not any(low.endswith(ext) for ext in RESOURCE_EXTS):
            raise ValueError(f"不支持的资源文件类型: {item}")
        allowed.add(item)
    return allowed


def _read_limited(path: Path, limit: int, message: str) -> bytes:
    limit = max(limit, 0)
    try:
        with open(path, "rb") as f:
            data = f.read(limit + 1)
    except OSError:
        raise ValueError("无法读取文件") from None
    if len(data) > limit:
        raise ValueError(message)
    return data


def _parse_manifest(raw: bytes) -> dict:
    if len(raw) > MAX_MANIFEST:
        raise ValueError("project.json 超过 64 KB")
    try:
        meta = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise ValueError("project.json 不是有效的 UTF-8 JSON") from None
    if not isinstance(meta, dict):
        raise ValueError("project.json 应为 JSON 对象")
    project = _canonical_uuid(meta.get("id"))
    name = meta.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 200 or any(ord(c) < 32 for c in name):
        raise ValueError("project.json 的 name 字段无效")
    entry = meta.get("entry", "")
    if not isinstance(entry, str) or len(entry) > MAX_REL or "\x00" in entry:
        raise ValueError("project.json 的 entry 字段无效")
    return {"project": project, "name": name.strip(), "entry": entry.strip().replace("\\", "/")}


def _resolve_entry(entry: str, names: set[str]) -> str:
    if not entry and "main.py" in names:
        entry = "main.py"
    if not entry:
        raise ValueError("project.json 未指定入口 entry")
    _check_rel(entry)
    if not entry.lower().endswith(".py") or entry not in names:
        raise ValueError("入口必须是包内存在的 Python 文件")
    return entry


def _digest_of(project: str, name: str, entry: str, files: dict) -> str:
    payload = json.dumps({"project": project, "name": name, "entry": entry,
                          "files": dict(sorted(files.items()))},
                         sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _looks_secret(value: str) -> bool:
    v = value.strip()
    if len(v) < 6 or len(set(v)) <= 2:
        return False
    if any(ch.isspace() for ch in v) or any(ch in v for ch in "%{}"):
        return False
    low = v.lower()
    return not any(low.startswith(prefix) for prefix in _PLACEHOLDER)


def _scan_secrets(rel: str, data: bytes) -> None:
    text = data.decode("utf-8", "replace")
    is_data_file = not rel.lower().endswith(".py")
    if (re.search(r"""(?i)\b(?:session_id|access_token|cookie)\b["']?\s*[:=]\s*["']?[a-z0-9._%+/=-]{6,}""", text)
            or re.search(r'(?<![a-zA-Z0-9])[1-9]\d{5}(?:19|20)\d{2}[01]\d[0-3]\d\d{3}[\dXx](?![a-zA-Z0-9])', text)
            or re.search(r"""(?i)["']?(?:phone|mobile|tel|手机|电话|联系方式)["']?\s*[:=,]\s*["']?1[3-9]\d{9}\b""", text)
            or (is_data_file and re.search(r'(?<![a-zA-Z0-9])1[3-9]\d{9}(?![a-zA-Z0-9])', text))):
        raise ValueError(f"检测到疑似会话或个人信息: {rel}")
    for rx in _TOKEN_PATTERNS:
        if rx.search(text):
            raise ValueError(f"检测到疑似硬编码凭据: {rel}")
    for rx, group in ((_SECRET_ASSIGN, 2), (_SECRET_ASSIGN_CN, 2)):
        for match in rx.finditer(text):
            if _looks_secret(match.group(group)):
                raise ValueError(f"检测到疑似硬编码凭据: {rel}")


def _compile_check(rel: str, data: bytes) -> None:
    try:
        compile(data, rel, "exec", dont_inherit=True)
    except (SyntaxError, ValueError, OverflowError, RecursionError, MemoryError):
        raise ValueError(f"Python 语法预检失败: {rel}") from None


def _rmtree_quiet(path: Path) -> None:
    try:
        if path.exists() or _linked(path):
            shutil.rmtree(path, ignore_errors=True)
    except OSError:
        pass


# ---------------------------------------------------------------- build

def _collect(folder: Path, declared_resources: set[str] | None = None) -> dict[str, bytes]:
    result: dict[str, bytes] = {}
    total = 0
    stack = [(folder, "")]
    while stack:
        current, prefix = stack.pop()
        try:
            with os.scandir(current) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError:
            raise ValueError("无法读取项目目录") from None
        for e in entries:
            rel = prefix + e.name
            try:
                if _linked(Path(e.path)):
                    raise ValueError("项目包含链接，拒绝打包")
                is_dir = e.is_dir(follow_symlinks=False)
                is_file = e.is_file(follow_symlinks=False)
            except OSError:
                raise ValueError("无法读取项目目录") from None
            if is_dir:
                if e.name.startswith(".") or e.name.lower() in IGNORED_DIRS:
                    continue
                if os.path.lexists(os.path.join(e.path, "pyvenv.cfg")):
                    continue
                _check_component(e.name)
                if rel.count("/") + 1 >= MAX_DEPTH:
                    raise ValueError("包内目录层级过深")
                stack.append((e.path, rel + "/"))
            elif is_file:
                if e.name.startswith(".") or not _allowed_member(rel, declared_resources):
                    continue
                if len(result) >= MAX_MEMBERS:
                    raise ValueError("包内文件数量超过上限")
                data = _read_limited(Path(e.path), MAX_PACKAGE - total, "项目总大小超过 4 MiB 限制")
                total += len(data)
                result[rel] = data
    return result


def _make_zip(collected: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for rel in sorted(collected):
            info = zipfile.ZipInfo(rel, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            zf.writestr(info, collected[rel], compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    return buf.getvalue()


def build(folder: Path) -> tuple[dict, bytes]:
    folder = Path(folder)
    if _linked(folder) or not folder.is_dir():
        raise ValueError("项目目录不存在或为链接")
    marker = folder / "pyvenv.cfg"
    if _linked(marker) or marker.exists():
        raise ValueError("不能打包虚拟环境")
    manifest_path = folder / "project.json"
    if _linked(manifest_path) or not manifest_path.is_file():
        raise ValueError("缺少普通的 project.json")
    raw_manifest = _read_limited(manifest_path, MAX_MANIFEST, "project.json 超过 64 KB")
    resources = _declared_resources(raw_manifest)
    collected = _collect(folder, resources)
    missing_res = resources - set(collected)
    if missing_res:
        raise ValueError(f"声明的资源文件不存在: {sorted(missing_res)[0]}")
    if "project.json" not in collected:
        raise ValueError("缺少 project.json")
    meta = _parse_manifest(collected["project.json"])
    names = sorted(collected)
    _validate_names(names)
    entry = _resolve_entry(meta["entry"], set(names))
    for rel in names:
        _scan_secrets(rel, collected[rel])
        if rel.lower().endswith(".py"):
            _compile_check(rel, collected[rel])
    files = {rel: hashlib.sha256(collected[rel]).hexdigest() for rel in names}
    digest = _digest_of(meta["project"], meta["name"], entry, files)
    blob = _make_zip(collected)
    if len(blob) > MAX_PACKAGE:
        raise ValueError("压缩包超过 4 MiB 限制")
    info = {"project": meta["project"], "name": meta["name"], "entry": entry, "digest": digest, "files": files}
    return info, blob


# ---------------------------------------------------------------- install verification

def _verify_blob(project: str, digest: str, blob) -> dict:
    if not isinstance(blob, (bytes, bytearray, memoryview)):
        raise ValueError("压缩包数据无效")
    blob = bytes(blob)
    if not blob:
        raise ValueError("压缩包为空")
    if len(blob) > MAX_PACKAGE:
        raise ValueError("压缩包超过 4 MiB 限制")
    try:
        zf = zipfile.ZipFile(io.BytesIO(blob))
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, ValueError, EOFError):
        raise ValueError("压缩包损坏或格式不支持") from None
    with zf:
        try:
            infos = zf.infolist()
        except Exception:
            raise ValueError("压缩包损坏或格式不支持") from None
        if not infos:
            raise ValueError("压缩包为空")
        if len(infos) > MAX_MEMBERS:
            raise ValueError("包内文件数量超过上限")
        names = []
        total = 0
        for info in infos:
            name = info.filename
            if info.is_dir() or name.endswith("/") or "\\" in name:
                raise ValueError("压缩包包含非法条目")
            mode = (info.external_attr >> 16) & 0o170000
            if mode and not stat.S_ISREG(mode):
                raise ValueError("压缩包包含链接或特殊文件")
            if info.flag_bits & 0x1:
                raise ValueError("压缩包包含加密条目")
            if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise ValueError("压缩包使用了不支持的压缩方式")
            if info.file_size < 0:
                raise ValueError("压缩包条目大小无效")
            names.append(name)
            total += info.file_size
            if total > MAX_PACKAGE:
                raise ValueError("解压后总大小超过 4 MiB 限制")
        _validate_names(names)
        data: dict[str, bytes] = {}
        actual_total = 0
        for info in infos:
            try:
                with zf.open(info) as f:
                    chunk = f.read(info.file_size + 1)
                    extra = f.read(1)
            except Exception:
                raise ValueError("压缩包内容损坏") from None
            if len(chunk) != info.file_size or extra:
                raise ValueError("压缩包条目大小与实际内容不一致")
            actual_total += len(chunk)
            if actual_total > MAX_PACKAGE:
                raise ValueError("解压后总大小超过 4 MiB 限制")
            data[info.filename] = chunk
    if "project.json" not in data:
        raise ValueError("压缩包缺少 project.json")
    resources = _declared_resources(data["project.json"])
    for name in names:
        if not _allowed_member(name, resources):
            raise ValueError("压缩包包含不允许的文件")
    meta = _parse_manifest(data["project.json"])
    if meta["project"] != project:
        raise ValueError("压缩包项目 ID 与目标不一致")
    entry = _resolve_entry(meta["entry"], set(data))
    for rel in sorted(data):
        _scan_secrets(rel, data[rel])
        if rel.lower().endswith(".py"):
            _compile_check(rel, data[rel])
    files = {rel: hashlib.sha256(data[rel]).hexdigest() for rel in sorted(data)}
    computed = _digest_of(project, meta["name"], entry, files)
    if not hmac.compare_digest(computed, digest):
        raise ValueError("内容摘要与声明不一致")
    return {"project": project, "name": meta["name"], "entry": entry, "files": files, "data": data}


def _norm_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _installed_distributions() -> dict[str, set[str]]:
    index: dict[str, set[str]] = {}
    try:
        dists = list(importlib.metadata.distributions())
    except Exception:
        raise ValueError("无法读取已安装依赖列表") from None
    for dist in dists:
        try:
            meta = dist.metadata
            name = meta["Name"] if meta is not None else None
            version = dist.version
        except Exception:
            continue
        if isinstance(name, str) and name and isinstance(version, str):
            index.setdefault(_norm_name(name), set()).add(version)
    return index


def _check_dependencies(data: dict[str, bytes]) -> None:
    for lock in sorted(LOCK_FILES):
        if lock in data and data[lock].strip():
            raise ValueError(f"无法离线验证锁文件 {lock} 中的依赖")
    if "requirements.txt" not in data:
        return
    try:
        text = data["requirements.txt"].decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("requirements.txt 不是有效的 UTF-8 文本") from None
    lines = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if line:
            lines.append(line)
    if not lines:
        return
    index = _installed_distributions()
    for line in lines:
        if line.startswith("-") or any(token in line for token in (";", "@", "://")):
            raise ValueError("requirements.txt 含无法离线验证的依赖声明")
        match = re.fullmatch(
            r"([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)\s*"
            r"(?:(==)\s*([A-Za-z0-9][A-Za-z0-9.+!_-]*))?", line)
        if not match:
            raise ValueError("requirements.txt 含无法离线验证的依赖声明")
        name, pinned, version = match.group(1), match.group(2), match.group(3)
        have = index.get(_norm_name(name))
        if pinned:
            if not have:
                raise ValueError(f"缺少依赖: {name}=={version}")
            if version not in have:
                raise ValueError(f"依赖版本不匹配: {name} 需要 {version}，已安装 {'/'.join(sorted(have))}")
        elif not have:
            raise ValueError(f"缺少依赖: {name}")


# ---------------------------------------------------------------- install filesystem

def _scan_dir(base: Path) -> tuple[dict[str, bytes], set[str]]:
    manifest_file = base / "project.json"
    resources = set()
    if manifest_file.is_file() and not _linked(manifest_file):
        resources = _declared_resources(_read_limited(manifest_file, MAX_MANIFEST, "project.json 超过 64 KB"))
    data: dict[str, bytes] = {}
    dirs: set[str] = set()
    total = 0
    stack = [(base, "")]
    while stack:
        current, prefix = stack.pop()
        try:
            with os.scandir(current) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError:
            raise ValueError("目录无法读取") from None
        for e in entries:
            rel = prefix + e.name
            try:
                if _linked(Path(e.path)):
                    raise ValueError("目录包含链接")
                is_dir = e.is_dir(follow_symlinks=False)
                is_file = e.is_file(follow_symlinks=False)
            except OSError:
                raise ValueError("目录无法读取") from None
            if is_dir:
                _check_component(e.name)
                dirs.add(rel)
                stack.append((e.path, rel + "/"))
            elif is_file:
                if not _allowed_member(rel, resources):
                    raise ValueError("目录包含不允许的文件")
                _check_rel(rel)
                content = _read_limited(Path(e.path), MAX_PACKAGE - total, "目录内容超过 4 MiB 限制")
                total += len(content)
                data[rel] = content
            else:
                raise ValueError("目录包含特殊文件")
    return data, dirs


def _verify_current(cur_dir: Path, expected_digest: str) -> None:
    if _linked(cur_dir) or not cur_dir.is_dir():
        raise ValueError("当前版本目录已被修改或缺失")
    try:
        data, _dirs = _scan_dir(cur_dir)
        if "project.json" not in data:
            raise ValueError("bad")
        meta = _parse_manifest(data["project.json"])
        entry = _resolve_entry(meta["entry"], set(data))
    except ValueError:
        raise ValueError("当前版本目录已被修改或缺失") from None
    files = {rel: hashlib.sha256(content).hexdigest() for rel, content in data.items()}
    if not hmac.compare_digest(_digest_of(meta["project"], meta["name"], entry, files), expected_digest):
        raise ValueError("当前版本目录已被修改或缺失")


def _verify_target(target: Path, pkg: dict) -> None:
    try:
        data, dirs = _scan_dir(target)
    except ValueError:
        raise ValueError("目标版本目录与包内容不一致，拒绝覆盖") from None
    expected_dirs = set()
    for rel in pkg["files"]:
        parts = rel.split("/")
        for i in range(1, len(parts)):
            expected_dirs.add("/".join(parts[:i]))
    files = {rel: hashlib.sha256(content).hexdigest() for rel, content in data.items()}
    if files != pkg["files"] or dirs != expected_dirs:
        raise ValueError("目标版本目录已被修改，拒绝覆盖")


def install(root: Path, project: str, digest: str, revision: int, blob: bytes) -> dict:
    root = Path(root)
    project = _canonical_uuid(project)
    if not isinstance(digest, str) or not _HEX64.fullmatch(digest):
        raise ValueError("摘要格式无效")
    if type(revision) is not int or not 0 <= revision <= 2**53:
        raise ValueError("revision 无效")
    pkg = _verify_blob(project, digest, blob)
    _check_dependencies(pkg["data"])

    if root.exists() or _linked(root):
        if _linked(root) or not root.is_dir():
            raise ValueError("版本根目录不可用")
    base = root / project
    if _linked(base) or (base.exists() and not base.is_dir()):
        raise ValueError("项目版本目录不可用")
    current_file = base / "current.json"
    existing = None
    if base.is_dir():
        if _linked(current_file) or (current_file.exists() and not current_file.is_file()):
            raise ValueError("版本指针损坏")
        if current_file.exists():
            try:
                existing = json.loads(_read_limited(current_file, MAX_POINTER, "版本指针损坏").decode("utf-8"))
            except (ValueError, UnicodeDecodeError, RecursionError):
                raise ValueError("版本指针损坏") from None
            if (not isinstance(existing, dict) or not isinstance(existing.get("digest"), str)
                    or not _HEX64.fullmatch(existing["digest"])
                    or type(existing.get("revision")) is not int or existing["revision"] < 0
                    or ("project" in existing and existing["project"] != project)):
                raise ValueError("版本指针损坏")
    if existing is not None:
        if existing["revision"] > revision:
            raise ValueError(f"拒绝旧 revision: 当前已是 {existing['revision']}")
        if existing["revision"] == revision and existing["digest"] != digest:
            raise ValueError("同一 revision 不能指向不同版本")
        _verify_current(base / existing["digest"], existing["digest"])

    target = base / digest
    if _linked(target) or (target.exists() and not target.is_dir()):
        raise ValueError("目标版本目录不可用")
    target_exists = target.is_dir()
    if target_exists:
        _verify_target(target, pkg)

    need_pointer = existing is None or existing["revision"] != revision or existing["digest"] != digest
    changed = False
    if not target_exists or need_pointer:
        try:
            root.mkdir(parents=True, exist_ok=True)
            base.mkdir(exist_ok=True)
        except OSError:
            raise ValueError("无法创建版本目录") from None
    if not target_exists:
        staging = base / (".staging-" + secrets.token_hex(8))
        try:
            staging.mkdir()
            for rel, content in pkg["data"].items():
                dest = staging.joinpath(*rel.split("/"))
                dest.parent.mkdir(parents=True, exist_ok=True)
                with open(dest, "xb") as f:
                    f.write(content)
            _verify_target(staging, pkg)
            os.rename(staging, target)
        except OSError:
            _rmtree_quiet(staging)
            raise ValueError("写入版本文件失败") from None
        except BaseException:
            _rmtree_quiet(staging)
            raise
        changed = True
    if need_pointer:
        payload = json.dumps({"project": project, "name": pkg["name"], "entry": pkg["entry"],
                              "digest": digest, "revision": revision},
                             ensure_ascii=False, sort_keys=True).encode("utf-8")
        tmp = base / ("current-" + secrets.token_hex(8) + ".tmp")
        try:
            with open(tmp, "xb") as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, current_file)
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise ValueError("更新版本指针失败") from None
        changed = True
    return {"project": project, "name": pkg["name"], "entry": pkg["entry"],
            "digest": digest, "revision": revision, "changed": changed}
