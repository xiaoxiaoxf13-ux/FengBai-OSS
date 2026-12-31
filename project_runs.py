"""Run approved releases, then independently verify repair reports on the publisher."""
from __future__ import annotations

import json
import logging
from pathlib import Path
import tempfile

import fb_package
import jobs
import managed
import model_provider as ai
from project_store import Stale, latest, require_head, require_runnable
from sync_center import assign, validate_safe_skeleton


def execute(center, task, rid, target):
    store = center.store
    with store.db() as db:
        row = require_runnable(db, task["project"], task["revision"])
        if not row["allowed"]:
            raise Stale("该版本尚未授权。")
    directory = store.checked(row)
    if row["mode"] == "replay":
        invoked = False
        with ai.use_home(center.home):
            provider = ai.describe()

            def proposal(ctx):
                nonlocal invoked
                invoked = True
                return ai.propose(ctx)

            result = managed.run(directory, target, proposal if provider["enabled"] else None)
        result.update(invoked=invoked, provider=provider["provider"] if invoked else "")
    else:
        # A non-replay project may have effects: run exactly once in its own snapshot.
        pkg = fb_package._verify_blob(row["project"], row["digest"], row["package"])
        folder = target / "project"
        managed.install(folder, pkg["data"])
        job = jobs.register(target, folder / pkg["entry"], "Python")
        result = jobs.run(target, job["id"], target, expected_revision=job["revision"])
    result.update(project=row["project"], version=row["version"], digest=row["digest"])
    try:
        center.record(row, rid, result)
    except Exception:
        # A receipt error must never trigger repetition of a successful job.
        logging.exception("Could not store project receipt")
        result["message"] += " 回执未保存，需人工核对。"
        result["report_error"] = True
    return result


def baseline(center, db, record):
    row = latest(db, record["project"])
    if (not row or not row["allowed"] or row["origin"] != "local" or row["mode"] != "replay"
            or row["version"] != record["version"] or row["digest"] != record["digest"]):
        raise Stale("基线已变更。")
    if record["device"] != "local":
        allowed = db.execute("""SELECT 1 FROM targets WHERE device=? AND project=? AND version=?
                                AND digest=? AND state='applied'""",
                             (record["device"], row["project"], row["version"], row["digest"])).fetchone()
        if not allowed or record["device"] not in center.active_ids():
            raise Stale("来源设备已失去授权。")
    return row


def verify_and_publish(center, record, automatic):
    store = center.store
    with store.db() as db:
        row = baseline(center, db, record)
    original = store.checked(row)
    result_data = json.loads(record["result"])
    patch = result_data["patch"]
    reported_schema = result_data.get("schema")
    files = managed.snapshot(original)
    policy = managed._policy(files)
    # Authorization mode MUST come from the controller's trusted baseline policy, never the report.
    policy_allows_schema, allow_ml = managed.repair_policy(policy, patch.get("error", ""))
    if not policy_allows_schema:
        if reported_schema is not None:
            raise Stale("该项目未启用动态结构修复。")
        schema = None
    else:
        if reported_schema is not None:
            validate_safe_skeleton(reported_schema)
        schema = reported_schema
        allow_ml = allow_ml and (schema is not None)
    # Only the publisher's trusted original files are ever executed here.
    if schema is not None:
        fixed = managed.verify(original, patch, schema=schema, allow_multiline=allow_ml)
        ctx = managed.context(files, patch["error"], patch["line"], schema=schema, allow_multiline=allow_ml)
    else:
        fixed = managed.verify(original, patch)
        ctx = managed.context(files, patch["error"], patch["line"])
    with ai.use_home(center.home):
        if automatic or ai.describe()["enabled"]:
            if not ai.review(dict(ctx, after=patch["after"])):
                return "denied"
    pkg = fb_package._verify_blob(row["project"], row["digest"], row["package"])
    rebuilt = (managed.corrected(pkg["data"], patch, schema=schema, allow_multiline=allow_ml)
               if schema is not None else managed.corrected(pkg["data"], patch))
    if fixed != rebuilt:
        raise Stale("基线文件已变化。")
    with tempfile.TemporaryDirectory(prefix="fengbai-release-") as stage:
        managed.install(Path(stage), {**pkg["data"], managed.JOB: fixed})
        info, blob = fb_package.build(Path(stage))
    if info["digest"] == row["digest"]:
        raise Stale("没有变更。")
    with center.guard, store.db(True) as db:
        baseline(center, db, record)
        if automatic and not center.auto:
            return "denied"
        store.checked(row)
        version = row["version"] + 1
        new = store.receive(db, row["project"], version, info["digest"], blob, "local", "AI 修复")
        # A manual release never extends the previous device selection.
        targets = db.execute("""SELECT device FROM targets WHERE project=? AND version=? AND digest=?
                                 AND state IN ('applied','pending')""",
                             (row["project"], row["version"], row["digest"])).fetchall()
        active = center.active_ids()
        for target in targets:
            if target[0] in active:
                assign(db, target[0], new)
        db.execute("UPDATE reports SET review='published' WHERE id=?", (record["id"],))
        db.execute("""UPDATE reports SET review='stale' WHERE project=? AND version=?
                      AND review IN ('pending','queued')""", (row["project"], row["version"]))
    return "published"


def review_next(center):
    with center.review_lock:
        with center.store.db(True) as db:
            row = db.execute("""SELECT * FROM reports WHERE review='queued'
                OR (review='pending' AND ?) ORDER BY created LIMIT 1""", (int(center.auto),)).fetchone()
            if row is None:
                return
            db.execute("UPDATE reports SET review='checking' WHERE id=?", (row["id"],))
        try:
            outcome = verify_and_publish(center, row, row["review"] == "pending")
        except Stale:
            outcome = "stale"
        except ai.ModelError:
            outcome = "ai_error"
        except Exception:
            logging.exception("Release verification failed")
            outcome = "failed"
        if outcome != "published":
            with center.store.db(True) as db:
                db.execute("UPDATE reports SET review=? WHERE id=? AND review='checking'", (outcome, row["id"]))


def review_loop(center):
    while not center.quit.is_set():
        try:
            review_next(center)
        except Exception:
            logging.exception("Review queue unavailable")
        center.quit.wait(1)
