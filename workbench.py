"""Local scheduler and run journal. All times follow the host's clock."""
from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from pathlib import Path

import demo
import jobs
import model_provider
import project_runs
from sync_center import SyncCenter

VERSION = "0.2.0-alpha.1"
BUILTINS = (
    dict(id="repair", revision="1", name="字段变更与断点续跑", ready=True, reason="", kind="repair"),
    dict(id="sample", revision="1", name="分批数据汇总", ready=True, reason="", kind="sample"),
)


class Conflict(Exception):
    """Safe, user-facing explanation of a stale operation."""


def now():
    return datetime.now().astimezone()


def stamp():
    return now().isoformat(timespec="milliseconds")


def unpack(row):
    value = dict(row)
    value["detail"] = json.loads(value["detail"])
    return value


class Workbench:
    def __init__(self, home: Path):
        self.home = home.resolve()
        self.runs = self.home / "runs"
        self.runs.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.stopping = threading.Event()
        self.worker = ThreadPoolExecutor(max_workers=2, thread_name_prefix="task")
        self.timer = threading.Thread(target=self._loop, daemon=True, name="scheduler")
        self.center = SyncCenter(self.home)
        self.reviewer = threading.Thread(target=project_runs.review_loop, args=(self.center,),
                                         daemon=True, name="release-review")
        with self.center.store.db(True) as db:
            db.execute("UPDATE reports SET review='failed' WHERE review='checking'")
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, task TEXT NOT NULL, name TEXT NOT NULL,
                    trigger TEXT NOT NULL, status TEXT NOT NULL, started TEXT NOT NULL,
                    ended TEXT, detail TEXT NOT NULL DEFAULT '{}'
                );
                CREATE INDEX IF NOT EXISTS run_by_task ON runs(task,started);
                CREATE TABLE IF NOT EXISTS plans (
                    task TEXT PRIMARY KEY, revision TEXT NOT NULL, at TEXT NOT NULL,
                    last_day TEXT NOT NULL DEFAULT ''
                );
            """)
            db.execute("UPDATE runs SET status='interrupted', ended=? WHERE status='running'", (stamp(),))

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.home / "workbench.sqlite3", timeout=5)) as conn, conn:
            conn.row_factory = sqlite3.Row
            yield conn

    def start(self):
        self.center.start()
        self.reviewer.start()
        self.timer.start()

    def close(self):
        self.stopping.set()
        self.center.close()
        if self.reviewer.is_alive():
            self.reviewer.join()
        if self.timer.is_alive():
            self.timer.join()
        self.worker.shutdown(wait=True)

    def tasks(self):
        return (self.center.store.tasks() + [dict(x) for x in BUILTINS]
                + [dict(job, kind="python") for job in jobs.list_jobs(self.home)])

    def task(self, key, revision):
        task = next((x for x in self.tasks() if x["id"] == key), None)
        if task is None or task["revision"] != revision:
            raise Conflict("任务已变更，请刷新后重新确认。")
        if not task["ready"]:
            raise Conflict("任务不可用，请先检查本机脚本及授权。")
        return task

    def schedule(self, key, revision, at):
        if key == "repair":
            raise ValueError("interactive task")
        if not isinstance(at, str) or (at and not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", at)):
            raise ValueError("invalid time")
        with self.lock, self.db() as db:
            if not at:
                if not any(t["id"] == key and t["revision"] == revision for t in self.tasks()):
                    raise Conflict("任务已变更，请刷新后重新确认。")
                # Keep today's claim across disable/enable, including a time change.
                db.execute("UPDATE plans SET at='' WHERE task=? AND revision=?", (key, revision))
            else:
                self.task(key, revision)
                db.execute("""INSERT INTO plans(task,revision,at) VALUES(?,?,?)
                    ON CONFLICT(task) DO UPDATE SET revision=excluded.revision,at=excluded.at""",
                           (key, revision, at))

    def launch(self, key, revision, *, resume=None, day=None):
        with self.lock:
            if self.stopping.is_set():
                raise Conflict("服务正在关闭。")
            task = self.task(key, revision)
            with self.db() as db:
                if db.execute("SELECT 1 FROM runs WHERE task=? AND status='running'", (key,)).fetchone():
                    raise Conflict("该任务正在运行，请勿重复提交。")
                if day:
                    # Claim this minute and record the run in one transaction.
                    result = db.execute("""UPDATE plans SET last_day=? WHERE task=? AND revision=?
                        AND last_day<>?""", (day, key, revision, day))
                    if not result.rowcount:
                        raise Conflict("今天的计划已触发。")
                if resume is not None:
                    if key != "repair" or not re.fullmatch(r"[0-9a-f]{32}", resume):
                        raise ValueError("invalid run")
                    result = db.execute("""UPDATE runs SET status='running',ended=NULL
                        WHERE id=? AND task='repair' AND status='needs_fix'""", (resume,))
                    if not result.rowcount:
                        raise Conflict("该次运行没有待应用的修复。")
                    rid = resume
                else:
                    rid = uuid.uuid4().hex
                    db.execute("""INSERT INTO runs(id,task,name,trigger,status,started)
                        VALUES(?,?,?,?,'running',?)""",
                               (rid, key, task["name"], "daily" if day else "manual", stamp()))
            self.worker.submit(self._execute, task, rid, resume is not None)
            return rid

    def _execute(self, task, rid, resume):
        target = self.runs / rid
        try:
            if not resume:
                target.mkdir()
            if task["kind"] == "repair":
                detail = demo.resume(target) if resume else demo.start(target)
            elif task["kind"] == "sample":
                detail = demo.run_clean(target)
            elif task["kind"] == "project":
                detail = project_runs.execute(self.center, task, rid, target)
            else:
                detail = jobs.run(self.home, task["id"], target, expected_revision=task["revision"])
            status = detail["status"]
            if status not in ("success", "needs_fix", "failed"):
                raise ValueError("unknown result")
        except Exception:
            logging.exception("Run failed (%s)", rid)
            status, detail = "failed", {"message": "执行中断或本地文件校验未通过，请检查后重新运行。"}
        with self.db() as db:
            db.execute("UPDATE runs SET status=?,ended=?,detail=? WHERE id=?",
                       (status, stamp(), json.dumps(detail, ensure_ascii=False), rid))

    def tick(self, moment):
        today = moment.date().isoformat()
        with self.lock:
            with self.db() as db:
                items = db.execute("SELECT * FROM plans WHERE at=? AND last_day<>?",
                                   (moment.strftime("%H:%M"), today)).fetchall()
            for plan in items:
                try:
                    self.launch(plan["task"], plan["revision"], day=today)
                except Conflict:
                    # A busy or unavailable job must not be retried every few seconds.
                    with self.db() as db:
                        db.execute("UPDATE plans SET last_day=? WHERE task=?", (today, plan["task"]))

    def _loop(self):
        while not self.stopping.is_set():
            try:
                self.tick(now())
            except Exception:
                logging.exception("Scheduler error")
            self.stopping.wait(4)

    def state(self):
        tasks = self.tasks()
        current = now()
        today = current.date().isoformat()
        days = [(current.date() - timedelta(days=i)).isoformat() for i in reversed(range(7))]
        with self.db() as db:
            db.execute("BEGIN")
            plans = {r["task"]: r for r in db.execute("SELECT * FROM plans")}
            for task in tasks:
                key = task["id"]
                plan = plans.get(key)
                task["at"] = plan["at"] if plan and plan["revision"] == task["revision"] else ""
                task["fired"] = bool(task["at"] and plan["last_day"] == today)
                row = db.execute("SELECT * FROM runs WHERE task=? ORDER BY rowid DESC LIMIT 1", (key,)).fetchone()
                task["latest"] = unpack(row) if row else None
            history = [unpack(r) for r in db.execute("SELECT * FROM runs ORDER BY rowid DESC LIMIT 12")]
            total = db.execute("SELECT count(*) FROM runs").fetchone()[0]
            active = db.execute("SELECT count(*) FROM runs WHERE status='running'").fetchone()[0]
            counts = {d: {} for d in days}
            for d, status, n in db.execute("""SELECT substr(started,1,10),status,count(*) FROM runs
                    WHERE started>=? GROUP BY 1,2""", (days[0],)):
                if d in counts:
                    counts[d][status] = n
        return dict(version=VERSION, time=current.isoformat(timespec="seconds"), tasks=tasks,
                    ai=model_provider.describe(), sync=self.center.view(),
                    runs=history, total=total, active=active, days=counts)

    def history(self, page=1, task="", status="", size=25):
        if not 1 <= page <= 1000000:
            raise ValueError("invalid page")
        where = " WHERE (?='' OR task=?) AND (?='' OR status=?)"
        params = (task, task, status, status)
        with self.db() as db:
            db.execute("BEGIN")
            count = db.execute("SELECT count(*) FROM runs" + where, params).fetchone()[0]
            rows = db.execute("SELECT * FROM runs" + where + " ORDER BY rowid DESC LIMIT ? OFFSET ?",
                              (*params, size, (page - 1) * size))
            return dict(rows=[unpack(row) for row in rows], count=count, page=page, size=size)
