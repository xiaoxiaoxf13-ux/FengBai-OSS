"""Administrative actions. Only called by authenticated same-origin localhost requests."""
import os
import re

import model_provider as ai
from project_store import SAMPLE, Stale


def command(center, data):
    action = data.get("action")
    keys = set(data) - {"action"}
    store = center.store
    if action == "sample" and not keys:
        return store.register(SAMPLE, sample=True)
    if action == "listen" and keys == {"host", "port"}:
        return center.listen(data["host"], data["port"])
    if action == "stop" and not keys:
        center.stop_listening()
    elif action == "invite" and not keys:
        return center.hub.invite()
    elif action == "pair" and keys == {"url", "pin", "code", "name"}:
        return center.pair(data["url"], data["pin"], data["code"], data["name"])
    elif action == "leave" and not keys:
        center.leave()
    elif action == "revoke" and keys == {"device"}:
        center.revoke(data["device"])
    elif action == "publish" and keys == {"project", "revision", "devices"}:
        center.publish(data["project"], data["revision"], data["devices"])
    elif action in ("authorize", "disable") and keys == {"project", "revision"}:
        store.authorize(data["project"], data["revision"], action == "authorize")
    elif action == "versions" and keys == {"project"}:
        return dict(versions=store.version_list(data["project"]))
    elif action == "restore" and keys == {"project", "revision", "version"}:
        if type(data["version"]) is not int:
            raise ValueError()
        return store.restore(data["project"], data["revision"], data["version"])
    elif action == "review" and keys == {"id"}:
        if not re.fullmatch(r"[0-9a-f]{32}", data["id"]):
            raise ValueError()
        with store.db(True) as db:
            changed = db.execute("""UPDATE reports SET review='queued' WHERE id=?
                         AND review IN ('pending','ai_error','failed')""", (data["id"],))
            if not changed.rowcount:
                raise Stale("这条回执已经处理，或不允许发布。")
    elif action == "automatic" and keys == {"enabled"} and type(data["enabled"]) is bool:
        if data["enabled"] and not ai.describe()["enabled"]:
            raise Stale("请先为主控配置 AI 验收。")
        center.auto = data["enabled"]
    elif action == "codex" and not keys:
        if ai.describe()["enabled"]:
            raise Stale("已有模型入口启用。")
        ai._codex_command()
        os.environ["FENGBAI_AI"] = "codex"
        if not ai.describe()["enabled"]:
            raise Stale("无法启用 Codex，请检查模型与 CLI 配置。")
    elif action == "ai_off" and not keys:
        center.auto = False
        os.environ["FENGBAI_AI"] = "off"
    else:
        raise ValueError("Invalid project action")
    return {"ok": True}
