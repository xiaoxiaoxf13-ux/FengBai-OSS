"""HTTP adapter for one local workbench. No disk paths are accepted from the browser."""
from __future__ import annotations

import json
import logging
import secrets
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import account_store
import challenge
import fengbai_sdk
import model_provider
import project_control
from project_store import Stale
from sync_transport import TransportError
from workbench import Conflict, VERSION

WEB = Path(__file__).resolve().parent / "web"
ASSETS = {"index.html": "text/html", "app.js": "text/javascript", "style.css": "text/css",
          "accounts.js": "text/javascript", "accounts.css": "text/css", "leaf.svg": "image/svg+xml",
          "projects.js": "text/javascript", "projects.css": "text/css"}
HOST = "127.0.0.1"


class Server(ThreadingHTTPServer):
    allow_reuse_address = not hasattr(socket, "SO_EXCLUSIVEADDRUSE")

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def __init__(self, port, app, instance=None):
        super().__init__((HOST, port), Handler)
        self.app = app
        self.origin = f"http://{HOST}:{self.server_port}"
        self.csrf = secrets.token_urlsafe(32)
        self.instance = instance or secrets.token_hex(16)
        self.shutdown_key = secrets.token_hex(32)


class Handler(BaseHTTPRequestHandler):
    server_version = "FengBai"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(12)

    def log_message(self, *args):
        pass

    def send(self, status, result, mime="application/json"):
        payload = result if isinstance(result, bytes) else json.dumps(
            result, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; "
                         "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        self._dispatch(False)

    def do_POST(self):
        self._dispatch(True)

    def _drain(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return
        remaining = min(max(length, 0), 65536)
        while remaining > 0:
            chunk = self.rfile.read(min(remaining, 16384))
            if not chunk:
                break
            remaining -= len(chunk)

    def _reject(self, post, status, message):
        if post:
            self._drain()
        return self.send(status, {"error": message})

    def _dispatch(self, post):
        origin = self.server.origin
        headers = self.headers
        landing = not post and self.path == "/" and headers.get("Sec-Fetch-Mode") == "navigate"
        if (headers.get("Host") != origin[7:] or headers.get("Origin", origin) != origin
                or (not landing and headers.get("Sec-Fetch-Site", "none") not in ("none", "same-origin"))):
            return self._reject(post, 403, "仅支持本机工作台访问。")
        try:
            if not post:
                return self._get()
            if (headers.get("Origin") != origin or headers.get_content_type() != "application/json"
                    or headers.get("Transfer-Encoding") or len(headers.get_all("Content-Length", [])) != 1):
                return self._reject(post, 403, "请求来源或类型不正确。")
            stopping = self.path == "/api/stop"
            key = self.server.shutdown_key if stopping else self.server.csrf
            if not secrets.compare_digest(headers.get("X-FengBai-Token", "").encode(), key.encode()):
                return self._reject(post, 403, "会话已更新，请刷新页面。")
            size = int(headers["Content-Length"])
            if self.path == "/api/accounts/save":
                limit = account_store.MAX_BODY
            elif self.path == "/api/env_check":
                limit = fengbai_sdk.MAX_SCRIPT_BYTES + 2048
            elif self.path == "/api/challenge":
                limit = 12288
            elif self.path == "/api/projects":
                limit = 4096
            else:
                limit = 2048
            if not 0 < size <= limit:
                return self._reject(post, 413, "请求长度超出范围。")
            body = json.loads(self.rfile.read(size).decode("utf-8"))
            if not isinstance(body, dict):
                raise ValueError()
            return self._post(body)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            return
        except (Conflict, Stale, TransportError) as exc:
            self.send(409, {"error": str(exc)})
        except model_provider.ModelError as exc:
            self.send(400, {"error": str(exc)})
        except LookupError:
            self.send(409, {"error": "数据已更新，请刷新后重试。"})
        except (ValueError, TypeError, RecursionError, OverflowError):
            self.send(400, {"error": "参数不符合要求。"})
        except Exception:
            logging.exception("Local request failed")
            self.send(500, {"error": "操作失败，请检查本机服务日志。"})

    def _get(self):
        path, query = urlsplit(self.path)[2:4]
        app = self.server.app
        asset = "index.html" if path == "/" else path[1:]
        if asset in ASSETS:
            return self.send(200, (WEB / asset).read_bytes(), ASSETS[asset])
        if path == "/api/health":
            return self.send(200, {"app": "FengBai-OSS", "mode": "local", "version": VERSION,
                                   "instance": self.server.instance})
        if path in ("/api/state", "/api/tasks"):
            return self.send(200, dict(app.state(), token=self.server.csrf))
        if path == "/api/devices":
            return self.send(200, dict(localName="本机", devices=app.center.hub.devices(),
                                       devicesPending=False, devicesLive=app.center.hub.info()["active"]))
        if path == "/api/history":
            args = parse_qs(query, max_num_fields=3, keep_blank_values=True, strict_parsing=True)
            if set(args) - {"task", "status", "page"} or any(len(v) != 1 for v in args.values()):
                raise ValueError()
            return self.send(200, app.history(int(args.get("page", ["1"])[0]),
                                              args.get("task", [""])[0], args.get("status", [""])[0]))
        self.send(404, {"error": "未找到资源。"})

    def _post(self, body):
        app = self.server.app
        if self.path == "/api/projects":
            return self.send(200, project_control.command(app.center, body))
        if self.path == "/api/challenge":
            if not set(body) <= {"preset", "customJson"} or "preset" not in body:
                raise ValueError()
            if not isinstance(body["preset"], str) or not isinstance(body.get("customJson", ""), str):
                raise ValueError()
            result = challenge.run_challenge(app.home, body["preset"], body.get("customJson", ""))
            if result.get("aiEnabled"):
                result["id"] = app.record_challenge_run(result)
            return self.send(200, result)
        if self.path == "/api/env_check":
            if set(body) != {"source"} or not isinstance(body["source"], str):
                raise ValueError()
            return self.send(200, fengbai_sdk.inspect_script(body["source"]))
        if self.path == "/api/accounts/read" and not body:
            return self.send(200, account_store.read_vault(app.home))
        if self.path == "/api/accounts/save":
            return self.send(200, account_store.save_vault(app.home, body))
        if self.path == "/api/stop" and not body:
            with app.lock:
                if app.state()["active"] or app.center.review_lock.locked():
                    raise Conflict("仍有任务或验收在执行，请完成后再停止。")
                app.stopping.set()
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return self.send(200, dict(stopping=True))
        if not all(isinstance(v, str) for v in body.values()):
            raise ValueError()
        if self.path == "/api/run" and set(body) == {"task", "revision"}:
            return self.send(202, dict(id=app.launch(body["task"], body["revision"])))
        if self.path == "/api/resume" and set(body) == {"id"}:
            return self.send(202, dict(id=app.launch("repair", "1", resume=body["id"])))
        if self.path == "/api/schedule" and set(body) == {"task", "revision", "at"}:
            app.schedule(body["task"], body["revision"], body["at"])
            return self.send(200, {"ok": True})
        self.send(400, {"error": "不支持此操作或参数。"})
