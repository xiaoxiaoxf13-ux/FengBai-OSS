"""Local scheduler and run journal. All times follow the host's clock."""
from __future__ import annotations

import json
import logging
import re
import shutil
import sqlite3
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from pathlib import Path

import challenge
import demo
import jobs
import model_provider
import project_runs
from sync_center import SyncCenter

VERSION = "0.3.0-alpha.1"
INTERVAL_MINUTES = {"15m": 15, "30m": 30, "1h": 60, "2h": 120, "4h": 240, "6h": 360, "12h": 720}
MAX_RUN_DIRS = 200
BUILTINS = (
    dict(id="repair", revision="1", name="字段变更与断点续跑", ready=True, reason="", kind="repair"),
    dict(id="sample", revision="1", name="分批数据汇总", ready=True, reason="", kind="sample"),
)


def validate_schedule(at: str) -> str:
    """Validate single HH:MM, multi HH:MM,HH:MM, or every:<interval> expressions."""
    if not isinstance(at, str):
        raise ValueError("invalid time")
    at = at.strip()
    if not at:
        return ""
    if at.startswith("every:"):
        token = at[6:]
        if token not in INTERVAL_MINUTES:
            raise ValueError("invalid interval")
        return "every:" + token
    parts = [p.strip() for p in at.split(",")]
    if not 1 <= len(parts) <= 6:
        raise ValueError("invalid time")
    for p in parts:
        if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", p):
            raise ValueError("invalid time")
    return ",".join(sorted(set(parts)))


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
        self.cleanup_runs()

    def cleanup_runs(self, keep: int = MAX_RUN_DIRS) -> None:
        try:
            with self.db() as db:
                protected = {r[0] for r in db.execute("SELECT id FROM runs WHERE status IN ('running','needs_fix')")}
            dirs = [p for p in self.runs.iterdir()
                    if p.is_dir() and not p.is_symlink() and p.name not in protected]
            if len(dirs) <= keep:
                return
            dirs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            for old in dirs[keep:]:
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            pass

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
        if task is None:
            raise Conflict("任务已变更，请刷新后重新确认。")
        if task["revision"] != revision:
            if task.get("active_revision") == revision:
                return {**task, "revision": revision, "ready": True}
            raise Conflict("任务已变更，请刷新后重新确认。")
        if not task["ready"]:
            raise Conflict("任务不可用，请先检查本机脚本及授权。")
        return task

    def schedule(self, key, revision, at):
        if key == "repair":
            raise ValueError("interactive task")
        at = validate_schedule(at)
        with self.lock, self.db() as db:
            if not at:
                if not any(t["id"] == key and (t["revision"] == revision or t.get("active_revision") == revision)
                           for t in self.tasks()):
                    raise Conflict("任务已变更，请刷新后重新确认。")
                # Clear plan by task identity so disabling a migrated v2 schedule never leaves v1 active.
                db.execute("UPDATE plans SET at='', revision=? WHERE task=?", (revision, key))
            else:
                self.task(key, revision)
                prev = db.execute("SELECT at,last_day FROM plans WHERE task=?", (key,)).fetchone()
                if prev and prev["at"] == at:
                    db.execute("UPDATE plans SET revision=?,at=? WHERE task=?", (revision, at, key))
                elif prev and prev["at"] and prev["at"] != at:
                    # Changing schedule slots allows newly added future slots on the same day.
                    db.execute("UPDATE plans SET revision=?,at=?,last_day='' WHERE task=?", (revision, at, key))
                else:
                    db.execute("""INSERT INTO plans(task,revision,at) VALUES(?,?,?)
                        ON CONFLICT(task) DO UPDATE SET revision=excluded.revision,at=excluded.at""",
                               (key, revision, at))

    def launch(self, key, revision, *, resume=None, day=None, trigger_label=None):
        with self.lock:
            if self.stopping.is_set():
                raise Conflict("服务正在关闭。")
            task = self.task(key, revision)
            with self.db() as db:
                if db.execute("SELECT 1 FROM runs WHERE task=? AND status='running'", (key,)).fetchone():
                    raise Conflict("该任务正在运行，请勿重复提交。")
                if day:
                    # Claim this slot and record the run in one transaction.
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
                    mode = trigger_label or ("daily" if day else "manual")
                    db.execute("""INSERT INTO runs(id,task,name,trigger,status,started)
                        VALUES(?,?,?,?,'running',?)""",
                               (rid, key, task["name"], mode, stamp()))
            self.worker.submit(self._execute, task, rid, resume is not None)
            return rid

    def record_challenge_run(self, result: dict) -> str:
        rid = uuid.uuid4().hex
        status = result.get("status", "failed")
        if status not in ("success", "failed"):
            status = "failed"
        title = f"AI 自愈靶场 · {result.get('presetTitle') or result.get('preset', '')}"
        detail = {k: v for k, v in result.items() if k != "aiEnabled"}
        ts = stamp()
        with self.db() as db:
            db.execute("""INSERT INTO runs(id,task,name,trigger,status,started,ended,detail)
                VALUES(?,?,?,?,?,?,?,?)""",
                       (rid, "challenge", title, "challenge", status, ts, ts, json.dumps(detail, ensure_ascii=False)))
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
        hhmm = moment.strftime("%H:%M")
        with self.lock:
            task_map = {t["id"]: t for t in self.tasks()}
            with self.db() as db:
                items = db.execute("SELECT * FROM plans WHERE at<>''").fetchall()
            for plan in items:
                try:
                    at = plan["at"]
                    last = plan["last_day"]
                    slot_key = ""
                    trigger_label = "daily"
                    if at.startswith("every:"):
                        minutes = INTERVAL_MINUTES.get(at[6:])
                        if not minutes:
                            continue
                        trigger_label = "interval"
                        if last and "T" in last:
                            try:
                                prev = datetime.fromisoformat(last)
                                if (prev.tzinfo is None) == (moment.tzinfo is None):
                                    if (moment - prev).total_seconds() < minutes * 60:
                                        continue
                            except ValueError:
                                pass
                        slot_key = moment.isoformat(timespec="minutes")
                    else:
                        times = [p.strip() for p in at.split(",") if p.strip()]
                        if hhmm not in times:
                            continue
                        slot_key = today if len(times) == 1 else f"{today}@{hhmm}"
                        if last == slot_key:
                            continue
                    rev = plan["revision"]
                    tinfo = task_map.get(plan["task"])
                    if tinfo and tinfo["kind"] == "project":
                        act_rev = tinfo.get("active_revision")
                        if not act_rev:
                            continue
                        if act_rev != rev:
                            with self.db() as db:
                                db.execute("UPDATE plans SET revision=? WHERE task=?", (act_rev, plan["task"]))
                            rev = act_rev
                    try:
                        self.launch(plan["task"], rev, day=slot_key, trigger_label=trigger_label)
                    except Conflict as exc:
                        # Only lock today's slot when the task is permanently unavailable; keep busy tasks clear.
                        if "正在运行" not in str(exc):
                            with self.db() as db:
                                db.execute("UPDATE plans SET last_day=? WHERE task=?", (slot_key, plan["task"]))
                except Exception:
                    logging.exception("Scheduler failed for task %s", plan["task"])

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
                valid_rev = plan and (
                    plan["revision"] == task["revision"]
                    or (task["kind"] == "project" and bool(task.get("active_revision")))
                )
                task["at"] = plan["at"] if valid_rev else ""
                task["fired"] = bool(task["at"] and plan["last_day"].startswith(today))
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
                    ai=model_provider.ui_status(self.home), sync=self.center.view(),
                    challenge=challenge.catalog(),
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
