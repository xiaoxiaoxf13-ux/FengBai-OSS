"""Version-specific, pull-only synchronization. The admin UI stays on loopback."""
from __future__ import annotations

import base64
import json
import logging
import os
import re
import threading
import time

import sync_transport as wire
from project_store import Store, Stale, latest, meta, require_head, revision


def require(condition):
    if not condition:
        raise ValueError("同步参数无效。")


def assign(db, device, row):
    now_ts = time.time()
    db.execute("""INSERT OR REPLACE INTO targets VALUES(?,?,?,?,'pending',?)""",
               (device, row["project"], row["version"], row["digest"], now_ts))
    db.execute("""INSERT OR REPLACE INTO target_history VALUES(?,?,?,?,?)""",
               (device, row["project"], row["version"], row["digest"], now_ts))


_SCHEMA_LEAVES = frozenset({"int", "float", "bool", "null", "str", "num_str", "empty_str", "nested"})
_SCHEMA_SAFE_KEY = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,31}$")
_SCHEMA_DYNAMIC_KEY = re.compile(
    r"\d{3,}|^[0-9a-fA-F]{12,}$|^(?:cust|customer|client|person|user|uid|oid|order|acct|account|member|buyer|seller|emp|staff|phone|tel|mail|email)[-_]",
    re.I,
)


def validate_safe_skeleton(schema, depth=0):
    """Ensure a reported schema skeleton contains only abstract type tags and safe keys."""
    if depth == 0:
        encoded = json.dumps(schema, ensure_ascii=False, allow_nan=False)
        require(len(encoded.encode("utf-8")) <= 16384)
    require(depth <= 4)
    if isinstance(schema, str):
        require(schema in _SCHEMA_LEAVES)
        return
    if isinstance(schema, list):
        require(len(schema) <= 1)
        for item in schema:
            validate_safe_skeleton(item, depth + 1)
        return
    require(isinstance(schema, dict) and len(schema) <= 32)
    for k, v in schema.items():
        require(isinstance(k, str))
        if k != "<dynamic_key>":
            require(bool(_SCHEMA_SAFE_KEY.fullmatch(k)) and not _SCHEMA_DYNAMIC_KEY.search(k))
        validate_safe_skeleton(v, depth + 1)


def safe_result(value):
    """Explicit whitelist: no logs, dataset, exception strings or absolute paths."""
    require(isinstance(value, dict) and value.get("status") in ("success", "failed"))
    result = {"status": value["status"]}
    for key in ("validated", "repaired"):
        require(type(value.get(key, False)) is bool)
        result[key] = value.get(key, False)
    for key in ("tests", "completed", "reused"):
        n = value.get(key, 0)
        require(type(n) is int and 0 <= n < 1000000)
        result[key] = n
    if result["repaired"]:
        p = value.get("patch")
        require(result["status"] == "success" and result["validated"]
                and isinstance(p, dict) and type(p.get("line")) is int and 0 < p["line"] <= 16384)
        require(isinstance(p.get("error"), str) and 0 < len(p["error"]) <= 64 and len(p["error"].splitlines()) == 1)
        require(isinstance(p.get("before"), str) and 0 < len(p["before"]) <= 2048 and len(p["before"].splitlines()) == 1)
        require(isinstance(p.get("after"), str) and 0 < len(p["after"]) <= 8192)
        result["patch"] = {k: p[k] for k in ("error", "line", "before", "after")}
        if value.get("schema") is not None:
            validate_safe_skeleton(value["schema"])
            result["schema"] = value["schema"]
    return result


class SyncCenter:
    def __init__(self, home):
        self.home = home
        self.store = Store(home)
        self.hub = wire.Hub(home, self.exchange)
        self.guard = threading.RLock()
        self.transfer = threading.Lock()
        self.quit = threading.Event()
        self.agent = threading.Thread(target=self.loop, name="sync-agent", daemon=True)
        self.last_contact = None
        self.problem = self.listen_error = ""
        self.review_lock = threading.Lock()
        self.auto = os.getenv("FENGBAI_AUTO_PUBLISH") == "1"

    def start(self):
        listener = self.store.get("listener")
        if listener:
            try:
                self.hub.start(**listener)
            except (ValueError, OSError) as exc:
                self.listen_error = str(exc) if isinstance(exc, wire.TransportError) else "监听初始化失败"
        self.agent.start()

    def close(self):
        self.quit.set()
        self.hub.stop()
        if self.agent.is_alive():
            self.agent.join(timeout=16)

    def listen(self, host, port):
        require(isinstance(host, str) and type(port) is int and 1024 <= port <= 65535)
        result = self.hub.start(host, port)
        self.store.set("listener", dict(host=host, port=port))
        self.listen_error = ""
        return result

    def stop_listening(self):
        self.hub.stop()
        self.store.set("listener", None)
        self.listen_error = ""

    def pair(self, url, pin, code, name):
        with self.transfer:
            if self.hub.info()["url"] == url:
                raise Stale("请在另一台执行设备上配对。")
            peer = wire.pair(self.home, url, pin, code, name)
            self.last_contact, self.problem = time.time(), ""
            return peer

    def leave(self):
        with self.transfer:
            wire.unpair(self.home)
            self.last_contact, self.problem = None, ""

    def active_ids(self):
        return {d["id"] for d in self.hub.devices() if not d["revoked"]}

    def revoke(self, device):
        with self.guard:
            self.hub.revoke(device)
            with self.store.db(True) as db:
                db.execute("UPDATE targets SET state='revoked',updated=? WHERE device=?", (time.time(), device))

    def publish(self, project, rev, devices):
        require(isinstance(devices, list) and 0 < len(devices) <= 50
                and all(isinstance(x, str) for x in devices))
        with self.guard, self.store.db(True) as db:
            row = require_head(db, project, rev)
            if row["origin"] != "local" or not set(devices) <= self.active_ids():
                raise Stale("只能向已配对且未撤销的设备发布本机项目。")
            self.store.checked(row)
            for device in set(devices):
                assign(db, device, row)

    def exchange(self, device, payload):
        action = payload.get("action")
        with self.guard, self.store.db(action != "poll") as db:
            if device not in self.active_ids():
                raise Stale("设备已撤销。")
            if action == "poll":
                row = db.execute("""SELECT r.* FROM targets t JOIN releases r ON t.project=r.project
                    AND t.version=r.version AND t.digest=r.digest WHERE t.device=? AND t.state='pending'
                    ORDER BY t.updated LIMIT 1""", (device,)).fetchone()
                if not row:
                    return {"offer": None}
                return {"offer": dict(meta(row), blob=base64.b64encode(row["package"]).decode("ascii"))}
            require(action in ("receipt", "report"))
            p, v, digest = (payload[k] for k in ("project", "version", "digest"))
            require(isinstance(p, str) and isinstance(digest, str) and type(v) is int)
            target = db.execute("""SELECT state FROM targets WHERE device=? AND project=?
                                    AND version=? AND digest=?""", (device, p, v, digest)).fetchone()
            if not target:
                if action == "report":
                    hist = db.execute("""SELECT 1 FROM target_history WHERE device=? AND project=?
                                         AND version=? AND digest=?""", (device, p, v, digest)).fetchone()
                    if hist:
                        # Archive offline historical run reports without auto-publishing stale patches.
                        self.save_report(db, device, payload, force_stale=True)
                        return {"accepted": True}
                return {"accepted": False, "stale": True}
            if action == "receipt":
                state = payload["state"]
                require(state in ("applied", "rejected"))
                db.execute("""UPDATE targets SET state=?,updated=?
                           WHERE device=? AND project=? AND state='pending'""", (state, time.time(), device, p))
            else:
                if target[0] != "applied":
                    return {"accepted": False, "stale": target[0] != "pending"}
                self.save_report(db, device, payload)
            return {"accepted": True}

    @staticmethod
    def save_report(db, device, payload, force_stale=False):
        rid = payload["id"]
        require(isinstance(rid, str) and re.fullmatch("[0-9a-f]{32}", rid))
        result = safe_result(payload["result"])
        review = "stale" if (force_stale and result["repaired"]) else ("pending" if result["repaired"] else "none")
        db.execute("INSERT OR IGNORE INTO reports VALUES(?,?,?,?,?,?,?,?)",
                   (rid, device, payload["project"], payload["version"], payload["digest"],
                    json.dumps(result), review, time.time()))

    def record(self, row, rid, result):
        payload = dict(meta(row), action="report", id=rid, result=safe_result(result))
        with self.store.db(True) as db:
            if row["origin"] == "local":
                self.save_report(db, "local", payload)
            else:
                db.execute("INSERT OR IGNORE INTO outbox VALUES(?,?,?)",
                           (rid, row["origin"], json.dumps(payload)))

    def pull(self):
        with self.transfer:
            peer = wire.paired(self.home)
            if peer is None:
                return
            with self.store.db() as db:
                events = db.execute("SELECT * FROM outbox WHERE owner=? ORDER BY rowid LIMIT 10",
                                    (peer["id"],)).fetchall()
            for event in events:
                reply = wire.request(self.home, json.loads(event["message"]))
                if reply.get("accepted") or reply.get("stale"):
                    with self.store.db(True) as db:
                        db.execute("DELETE FROM outbox WHERE id=?", (event["id"],))
            offer = wire.request(self.home, {"action": "poll"})["offer"]
            self.last_contact, self.problem = time.time(), ""
            if offer is None:
                return
            package = base64.b64decode(offer.pop("blob"), validate=True)
            require(set(offer) == {"project", "version", "digest"})
            require(type(offer["version"]) is int and offer["version"] > 0)
            try:
                with self.store.db(True) as db:
                    self.store.receive(db, **offer, package=package, origin=peer["id"], reason="设备签收")
            except (OSError, ValueError):
                wire.request(self.home, dict(offer, action="receipt", state="rejected"))
                raise Stale("签收失败，请核对项目编号、依赖和版本目录。")
            wire.request(self.home, dict(offer, action="receipt", state="applied"))

    def loop(self):
        while not self.quit.is_set():
            try:
                self.pull()
            except (wire.TransportError, Stale) as exc:
                self.problem = str(exc)
            except (ConnectionError, OSError):
                self.problem = "主控暂不可用，待恢复后自动重连。"
            except Exception:
                self.problem = "当前同步周期失败，将自动重试。"
                logging.exception("Sync cycle failed")
            self.quit.wait(4)

    def view(self):
        try:
            peer = wire.paired(self.home)
        except wire.TransportError:
            peer = None
            self.problem = "本机配对信息不可用。"
        with self.store.db() as db:
            targets = [dict(r) for r in db.execute("SELECT * FROM targets ORDER BY updated DESC")]
            reports = [dict(dict(r), result=json.loads(r["result"])) for r in db.execute(
                "SELECT * FROM reports ORDER BY created DESC LIMIT 40")]
            queued = db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]
        return dict(listener=self.hub.info(), listenerError=self.listen_error, peer=peer,
                    devices=self.hub.devices(), targets=targets, reports=reports, automatic=self.auto,
                    lastContact=self.last_contact, problem=self.problem, queued=queued)
