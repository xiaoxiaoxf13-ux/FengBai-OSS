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


def require_head(db, project, rev):
    row = latest(db, project)
    if not row or revision(row) != rev:
        raise Stale("项目版本已变化，请刷新后再试。")
    return row


def revision(row):
    return f"{row['version']}-{row['digest']}"


def meta(row):
    return dict(project=row["project"], version=row["version"], digest=row["digest"])


class Store:
    def __init__(self, home: Path):
        self.home = home
        self.root = home / "releases"
        self.db_path = home / "projects.sqlite3"
        with self.db() as db:
            db.executescript(SCHEMA)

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
        if mode == "replay" and (cfg.get("ready") is not True or not
                {"modules/job.py", "validation.py"} <= parsed["data"].keys()
                or not any(s.startswith("tests/test_") and s.endswith(".py") for s in parsed["data"])):
            raise ValueError("受管项目需要就绪标记、业务代码、校验函数和测试。")
        fb_package.install(self.root, project, digest, version, package)
        if previous and previous["version"] == version:
            return meta(previous)
        db.execute("INSERT INTO releases VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   (project, version, digest, parsed["name"], origin, json.dumps(parsed["files"]),
                    package, mode, int(origin == "local"), reason, time.time()))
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
            db.execute("UPDATE releases SET allowed=? WHERE project=? AND version=?",
                       (int(allow), project, row["version"]))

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
                  (SELECT project,max(version) FROM releases GROUP BY project) ORDER BY created DESC""")
            return [dict(id="proj-" + r["project"], revision=revision(r), name=r["name"], kind="project",
                         mode=r["mode"], number=r["version"], ready=bool(r["allowed"]),
                         reason="" if r["allowed"] else "请在同步中心核对版本并授权",
                         project=r["project"], local=r["origin"] == "local",
                         files=sorted(json.loads(r["manifest"])), digest=r["digest"], reason_version=r["reason"])
                    for r in rows]

    def version_list(self, project):
        with self.db() as db:
            return [dict(r) for r in db.execute("""SELECT version,digest,reason,created FROM releases
                      WHERE project=? ORDER BY version DESC LIMIT 50""", (project,))]
