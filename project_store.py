"""Immutable local project releases. Receiving bytes never grants permission to run."""
from __future__ import annotations

from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
import time

import fb_package

SAMPLE = Path(__file__).resolve().parent / "examples" / "repair_project"


class Stale(ValueError):
    """A previously displayed project or permission is no longer current."""


SCHEMA = """
CREATE TABLE IF NOT EXISTS releases (
 project TEXT, version INTEGER, digest TEXT NOT NULL, name TEXT, origin TEXT,
 manifest TEXT, package BLOB, mode TEXT, allowed INTEGER, reason TEXT, created REAL,
 PRIMARY KEY(project,version)
);
CREATE TABLE IF NOT EXISTS targets (
 device TEXT, project TEXT, version INTEGER, digest TEXT, state TEXT, updated REAL,
 PRIMARY KEY(device,project)
);
CREATE TABLE IF NOT EXISTS target_history (
 device TEXT, project TEXT, version INTEGER, digest TEXT, updated REAL,
 PRIMARY KEY(device,project,version,digest)
);
CREATE TABLE IF NOT EXISTS reports (
 id TEXT PRIMARY KEY, device TEXT, project TEXT, version INTEGER, digest TEXT, result TEXT,
 review TEXT, created REAL
);
CREATE TABLE IF NOT EXISTS outbox (
 id TEXT PRIMARY KEY, owner TEXT, message TEXT
);
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT);
"""


def latest(db, project):
    return db.execute("SELECT * FROM releases WHERE project=? ORDER BY version DESC LIMIT 1",
                      (project,)).fetchone()


def active_release(db, project):
    return db.execute("SELECT * FROM releases WHERE project=? AND allowed=1 ORDER BY version DESC LIMIT 1",
                      (project,)).fetchone()


def require_head(db, project, rev):
    row = latest(db, project)
    if not row or revision(row) != rev:
        raise Stale("项目版本已变化，请刷新后再试。")
    return row


def require_runnable(db, project, rev):
    row = latest(db, project)
    if row and revision(row) == rev:
        return row
    act = active_release(db, project)
    if act and revision(act) == rev:
        return act
    raise Stale("项目版本已变化，请刷新后再试。")


def revision(row):
    return f"{row['version']}-{row['digest']}"


def meta(row):
    return dict(project=row["project"], version=row["version"], digest=row["digest"])


class Store:
    def __init__(self, home: Path):
        self.home = home
        self.root = home / "releases"
        self.db_path = home / "projects.sqlite3"
        with self.db(True) as db:
            db.executescript(SCHEMA)
            # Backfill legacy targets into target_history on upgrade so offline reports survive.
            db.execute("""INSERT OR IGNORE INTO target_history(device,project,version,digest,updated)
                          SELECT device,project,version,digest,updated FROM targets""")

    @contextmanager
    def db(self, write=False):
        with closing(sqlite3.connect(self.db_path, timeout=12)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    def set(self, name, value):
        with self.db(True) as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (name, json.dumps(value)))

    def get(self, name, default=None):
        with self.db() as db:
            row = db.execute("SELECT value FROM settings WHERE name=?", (name,)).fetchone()
            return json.loads(row[0]) if row else default

    def _hotfix_on(self, db, project) -> bool:
        row = db.execute("SELECT value FROM settings WHERE name=?", ("hotfix:" + project,)).fetchone()
        return bool(row and json.loads(row[0]) is True)

    def set_hotfix(self, project: str, enabled: bool) -> None:
        self.set("hotfix:" + project, bool(enabled))

    def _verify_hotfix(self, previous, parsed) -> bool:
        """Independently verify on the worker that a remote update is a single-line pure transform fix."""
        try:
            import ast
            import tempfile
            import managed
            if previous["mode"] != "replay":
                return False
            old_pkg = fb_package._verify_blob(previous["project"], previous["digest"], previous["package"])
            if set(old_pkg["data"]) != set(parsed["data"]):
                return False
            changed = [k for k in old_pkg["data"] if old_pkg["data"][k] != parsed["data"][k]]
            if changed != [managed.JOB]:
                return False
            old_text = old_pkg["data"][managed.JOB].decode("utf-8-sig")
            new_text = parsed["data"][managed.JOB].decode("utf-8-sig")
            old_lines = old_text.splitlines()
            new_lines = new_text.splitlines()
            if len(old_lines) != len(new_lines):
                return False
            diff_indices = [i for i, (a, b) in enumerate(zip(old_lines, new_lines), 1) if a != b]
            if len(diff_indices) != 1:
                return False
            old_tree = ast.parse(old_text)
            new_tree = ast.parse(new_text)
            old_fn = next((n for n in old_tree.body if isinstance(n, ast.FunctionDef) and n.name == "transform"), None)
            new_fn = next((n for n in new_tree.body if isinstance(n, ast.FunctionDef) and n.name == "transform"), None)
            if old_fn is None or new_fn is None:
                return False
            if not (old_fn.lineno <= diff_indices[0] <= old_fn.end_lineno):
                return False
            if ([ast.dump(n) for n in old_tree.body if n is not old_fn]
                    != [ast.dump(n) for n in new_tree.body if n is not new_fn]):
                return False
            policy = json.loads(old_pkg["data"]["project.json"].decode("utf-8-sig")).get("fengbai", {})
            allowed_keys = set(policy.get("fields", {}).values()) | set(policy.get("fields", {}).keys())
            managed._verify_pure_transform_ast(new_fn, old_fn, allowed_keys)
            with tempfile.TemporaryDirectory(prefix="fengbai-hotfix-") as tmp:
                folder = Path(tmp)
                managed.install(folder / "project", parsed["data"])
                res = managed.child(folder, "tests", policy=policy)
                require_tests = policy.get("require_tests", True) is not False
                if type(res.get("tests")) is not int:
                    return False
                if require_tests and res["tests"] <= 0:
                    return False
            return True
        except Exception:
            return False

    def receive(self, db, project, version, digest, package, origin, reason):
        previous = latest(db, project)
        if previous:
            if previous["origin"] != origin:
                raise Stale("项目编号已被其他来源占用。")
            if previous["version"] > version:
                raise Stale("版本已过期。")
            if previous["version"] == version and previous["digest"] != digest:
                raise Stale("同一版本不能对应两份代码。")
        parsed = fb_package._verify_blob(project, digest, package)
        cfg = json.loads(parsed["data"]["project.json"].decode("utf-8-sig")).get("fengbai", {})
        if not isinstance(cfg, dict) or cfg.get("mode", "once") not in ("once", "replay"):
            raise ValueError("仅支持 once 或 replay 项目。")
        mode = cfg.get("mode", "once")
        require_tests = cfg.get("require_tests", True) is not False
        has_tests = any(s.startswith("tests/test_") and s.endswith(".py") for s in parsed["data"])
        if mode == "replay" and (cfg.get("ready") is not True or not
                {"modules/job.py", "validation.py"} <= parsed["data"].keys()
                or (require_tests and not has_tests)):
            raise ValueError("受管项目需要就绪标记、业务代码、校验函数和测试。")
        fb_package.install(self.root, project, digest, version, package)
        if previous and previous["version"] == version:
            return meta(previous)
        allowed = int(origin == "local")
        if origin != "local" and self._hotfix_on(db, project):
            act = active_release(db, project)
            if act and self._verify_hotfix(act, parsed):
                allowed = 1
                reason = "自动热修已验证"
        db.execute("INSERT INTO releases VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   (project, version, digest, parsed["name"], origin, json.dumps(parsed["files"]),
                    package, mode, allowed, reason, time.time()))
        return dict(project=project, version=version, digest=digest)

    def register(self, folder, sample=False):
        info, package = fb_package.build(folder)
        project = info["project"]
        with self.db(True) as db:
            current = latest(db, project)
            if current and current["origin"] != "local":
                raise Stale("这个项目已从其他设备签收。")
            if current and sample:
                return meta(current)
            if current and current["digest"] == info["digest"]:
                return meta(current)
            version = current["version"] + 1 if current else 1
            return self.receive(db, project, version, info["digest"], package, "local", "导入")

    def authorize(self, project, rev, allow):
        with self.db(True) as db:
            row = require_head(db, project, rev)
            if allow:
                self.checked(row)
                db.execute("UPDATE releases SET allowed=0 WHERE project=? AND version<>?",
                           (project, row["version"]))
                db.execute("UPDATE releases SET allowed=1 WHERE project=? AND version=?",
                           (project, row["version"]))
            else:
                # Disabling authorization disables the entire project without resurrecting older versions.
                db.execute("UPDATE releases SET allowed=0 WHERE project=?", (project,))

    def restore(self, project, rev, version):
        with self.db(True) as db:
            row = require_head(db, project, rev)
            if row["origin"] != "local" or not 1 <= version < row["version"]:
                raise Stale("只能回滚本机发布的历史版本。")
            old = db.execute("SELECT * FROM releases WHERE project=? AND version=?",
                             (project, version)).fetchone()
            if not old:
                raise Stale("历史版本不存在。")
            return self.receive(db, project, row["version"] + 1, old["digest"], old["package"],
                                "local", f"回滚自 v{version}")

    def checked(self, row):
        directory = self.root / row["project"] / row["digest"]
        fb_package._verify_current(directory, row["digest"])
        return directory

    def tasks(self):
        with self.db() as db:
            rows = db.execute("""SELECT * FROM releases WHERE (project,version) IN
                  (SELECT project,max(version) FROM releases GROUP BY project) ORDER BY created DESC""").fetchall()
            out = []
            for r in rows:
                act = active_release(db, r["project"])
                has_cand = bool(act and act["version"] < r["version"] and not r["allowed"])
                out.append(dict(
                    id="proj-" + r["project"], revision=revision(r), name=r["name"], kind="project",
                    mode=r["mode"], number=r["version"], ready=bool(r["allowed"]),
                    reason="" if r["allowed"] else (
                        f"候选 v{r['version']} 待授权，定时任务继续跑 v{act['version']}" if has_cand
                        else "请在同步中心核对版本并授权"
                    ),
                    project=r["project"], local=r["origin"] == "local",
                    files=sorted(json.loads(r["manifest"])), digest=r["digest"], reason_version=r["reason"],
                    active_number=act["version"] if act else None,
                    active_revision=revision(act) if act else None,
                    has_candidate=has_cand,
                    auto_hotfix=self._hotfix_on(db, r["project"]),
                ))
            return out

    def version_list(self, project):
        with self.db() as db:
            return [dict(r) for r in db.execute("""SELECT version,digest,reason,created FROM releases
                      WHERE project=? ORDER BY version DESC LIMIT 50""", (project,))]
