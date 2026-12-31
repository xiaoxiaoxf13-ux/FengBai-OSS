"""Opt-in LAN HTTPS: pinned transport, one-time invitations and per-device identities.

This listener handles pairing and one authenticated exchange callback only. It never
serves the dashboard or accepts admin commands. The agent needs only stdlib.
"""
from __future__ import annotations

import hashlib
import hmac
import http.client
import ipaddress
import json
import os
import re
import secrets
import socket
import sqlite3
import ssl
import threading
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LIMIT = 6 * 1024 * 1024
NETWORKS = tuple(map(ipaddress.IPv4Network, (
    "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
)))


class TransportError(ValueError):
    """A public diagnostic, without secrets or callback error details."""


def _check(ok, message="同步请求参数无效。"):
    if not ok:
        raise TransportError(message)


def _lan(host):
    try:
        return isinstance(host, str) and any(ipaddress.IPv4Address(host) in n for n in NETWORKS)
    except ValueError:
        return False


def _address(url):
    match = isinstance(url, str) and re.fullmatch(r"https://([0-9.]{7,15}):([0-9]{1,5})/?", url)
    _check(match and _lan(match[1]) and 1 <= int(match[2]) <= 65535,
           "请填写完整的局域网 HTTPS 地址和端口，仅支持私有 IPv4 或回环地址。")
    return match[1], int(match[2])


def _name(value):
    _check(isinstance(value, str) and re.fullmatch(r"[\w. -]{1,48}", value) and value.strip(),
           "设备名限 1 至 48 个字，可用文字、数字、空格、点、横线、下划线。")
    return value.strip()


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _encode(obj):
    _check(isinstance(obj, dict))
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    _check(len(raw) <= LIMIT, "同步消息超出 6 MiB 限制。")
    return raw


def _private(home):
    return Path(home) / "private" / "sync"


def _protect(data, decrypt=False):
    if os.name != "nt":
        return data  # POSIX uses owner-only directory and file permissions.
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("length", wintypes.DWORD), ("ptr", ctypes.c_void_p)]

    buf = ctypes.create_string_buffer(data)
    src, dst = Blob(len(data), ctypes.addressof(buf)), Blob()
    api = ctypes.windll.crypt32
    fn = api.CryptUnprotectData if decrypt else api.CryptProtectData
    if not fn(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dst)):
        raise TransportError("同步凭据保护失败，请使用原 Windows 用户及数据目录。")
    try:
        return ctypes.string_at(dst.ptr, dst.length)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(dst.ptr))


def _write_private(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with os.fdopen(os.open(path, os.O_CREAT | os.O_WRONLY | os.O_EXCL |
                           getattr(os, "O_BINARY", 0), 0o600), "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def _certificate(folder):
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
    except ImportError:
        raise TransportError("主控启用同步需要安装 cryptography>=42。") from None
    now = datetime.now(timezone.utc)
    pem = folder / "listener.pem"
    secret = folder / "listener.key"
    if not pem.exists():
        key = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "FengBai local hub")])
        cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(minutes=5))
                .not_valid_after(now + timedelta(days=730))
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .sign(key, hashes.SHA256()))
        if not secret.exists():
            _write_private(secret, _protect(secrets.token_hex(32).encode()))
        password = _protect(secret.read_bytes(), True)
        _write_private(pem, cert.public_bytes(serialization.Encoding.PEM) + key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(password)))
    cert = x509.load_pem_x509_certificate(pem.read_bytes())
    _check(hasattr(cert, "not_valid_after_utc"), "请将主控 cryptography 更新到 42 或以上。")
    _check(cert.not_valid_before_utc <= now < cert.not_valid_after_utc,
           "请检查系统时间及同步证书有效期。更换证书后需要重新配对。")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(pem, password=_protect(secret.read_bytes(), True))
    return context, cert.fingerprint(hashes.SHA256()).hex()


class Hub:
    def __init__(self, home: Path, exchange):
        self.folder = _private(home)
        self._db = self.folder / "hub.sqlite3"
        self._exchange = exchange
        self._lock = threading.RLock()
        self._server = None
        self._tickets = {}

    def info(self):
        with self._lock:
            if self._server is None:
                return dict(active=False, url="", pin="")
            return dict(active=True, url=self._server.url, pin=self._server.pin)

    def start(self, host, port):
        _check(_lan(host), "监听地址必须是本机的私有 IPv4 地址或回环地址。")
        _check(type(port) is int and 0 <= port <= 65535, "同步端口无效。")
        with self._lock:
            if self._server:
                _check(self._server.server_address == (host, port), "请先停止现有同步监听。")
                return self.info()
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            context, pin = _certificate(self.folder)
            with closing(sqlite3.connect(self._db)) as db:
                db.executescript("""
                    CREATE TABLE IF NOT EXISTS devices(
                        id TEXT PRIMARY KEY, name TEXT NOT NULL, auth TEXT NOT NULL UNIQUE,
                        last_seen REAL NOT NULL, revoked INTEGER NOT NULL DEFAULT 0
                    );
                    CREATE UNIQUE INDEX IF NOT EXISTS active_names
                        ON devices(name COLLATE NOCASE) WHERE revoked=0;
                """)
            try:
                server = _Listener((host, port), _Handler)
            except OSError:
                raise TransportError("无法监听此地址，请检查本机地址和端口占用。") from None
            server.hub, server.ctx, server.pin = self, context, pin
            server.url = f"https://{host}:{server.server_port}"
            server.slots = threading.BoundedSemaphore(12)
            self._server = server
            threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True,
                             name="sync-listener").start()
            return self.info()

    def stop(self):
        with self._lock:
            self._tickets.clear()
            server, self._server = self._server, None
        if server:
            server.shutdown()
            server.server_close()

    def invite(self):
        with self._lock:
            _check(self._server, "请先启动同步监听。")
            now = time.time()
            self._tickets = {k: v for k, v in self._tickets.items() if v > now}
            code = secrets.token_hex(12).upper()
            self._tickets[_digest(code.encode())] = now + 300
            return dict(code=code, expires=now + 300)

    def devices(self):
        with self._lock:
            if not self._db.exists():
                return []
            with closing(sqlite3.connect(self._db)) as db:
                return [dict(id=i, name=n, last_seen=t, revoked=bool(r))
                        for i, n, t, r in db.execute(
                            "SELECT id,name,last_seen,revoked FROM devices ORDER BY rowid")]

    def revoke(self, device_id):
        with self._lock:
            _check(self._db.exists() and isinstance(device_id, str), "设备未登记。")
            with closing(sqlite3.connect(self._db)) as db, db:
                found = db.execute("UPDATE devices SET revoked=1 WHERE id=?", (device_id,))
                _check(found.rowcount, "设备未登记。")

    def _pair(self, server, data):
        _check(set(data) == {"code", "name", "auth"})
        code, name, auth = data["code"], _name(data["name"]), data["auth"]
        _check(re.fullmatch("[0-9A-F]{24}", code) and re.fullmatch("[0-9a-f]{64}", auth))
        ticket = _digest(code.encode())
        with self._lock:
            if self._server is not server or self._tickets.get(ticket, 0) <= time.time():
                raise PermissionError
            device = secrets.token_hex(16)
            with closing(sqlite3.connect(self._db)) as db, db:
                db.execute("INSERT INTO devices(id,name,auth,last_seen) VALUES(?,?,?,?)",
                           (device, name, auth, time.time()))
            del self._tickets[ticket]
            return dict(id=device, name=name)

    def _authenticate(self, server, header):
        match = re.fullmatch("Bearer ([0-9a-f]{64})", header)
        if not match:
            raise PermissionError
        with self._lock, closing(sqlite3.connect(self._db)) as db, db:
            row = db.execute("SELECT id FROM devices WHERE auth=? AND revoked=0",
                             (_digest(match[1].encode()),)).fetchone()
            if server is not self._server or not row:
                raise PermissionError
            db.execute("UPDATE devices SET last_seen=? WHERE id=?", (time.time(), row[0]))
            return row[0]


class _Listener(ThreadingHTTPServer):
    allow_reuse_address = not hasattr(socket, "SO_EXCLUSIVEADDRUSE")

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def process_request(self, request, address):
        if not _lan(address[0]) or not self.slots.acquire(False):
            self.shutdown_request(request)
            return
        super().process_request(request, address)

    def process_request_thread(self, request, address):
        try:
            request.settimeout(10)
            with self.ctx.wrap_socket(request, server_side=True) as tls:
                self.finish_request(tls, address)
        except OSError:
            pass
        finally:
            self.shutdown_request(request)
            self.slots.release()


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        hub = self.server.hub
        try:
            _check(self.path in ("/v1/pair", "/v1/exchange"))
            _check("Origin" not in self.headers and "Transfer-Encoding" not in self.headers)
            _check(len(self.headers.get_all("Content-Length", [])) == 1)
            size = int(self.headers["Content-Length"])
            pairing = self.path == "/v1/pair"
            _check(0 < size <= (1024 if pairing else LIMIT))
            _check(self.headers.get_content_type() == "application/json")
            if not pairing:
                token = self.headers.get("Authorization", "")
                try:
                    device = hub._authenticate(self.server, token)
                except PermissionError:
                    # An early close with unread POST data can reset TLS on Windows
                    # before the agent sees the 403. Discard without parsing.
                    remaining = size
                    while remaining:
                        chunk = self.rfile.read(min(remaining, 65536))
                        if not chunk:
                            break
                        remaining -= len(chunk)
                    raise
            raw = self.rfile.read(size)
            _check(len(raw) == size)
            body = json.loads(raw.decode("utf-8"))
            _check(isinstance(body, dict))
            if pairing:
                response = hub._pair(self.server, body)
            else:
                # Do not hold the registry lock across business logic.
                response = hub._exchange(device, body)
                hub._authenticate(self.server, token)
            payload = _encode(response)
        except PermissionError:
            self.send_error(403)
        except sqlite3.IntegrityError:
            self.send_error(409)
        except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
            self.send_error(400)
        except Exception:
            self.send_error(500)
        else:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)


def _post(url, pin, route, data, token=None):
    host, port = _address(url)
    _check(isinstance(pin, str) and re.fullmatch("[0-9a-f]{64}", pin), "请填写完整的 SHA-256 指纹。")
    payload = _encode(data)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    # Self-signed server identity is pinned out of band, not validated via a public CA.
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    conn = http.client.HTTPSConnection(host, port, timeout=20, context=context)
    conn.auto_open = False
    try:
        conn.connect()
        fp = _digest(conn.sock.getpeercert(binary_form=True))
        _check(hmac.compare_digest(pin, fp), "主控证书指纹不匹配，未发送配对或同步数据。")
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        conn.request("POST", route, payload, headers)
        reply = conn.getresponse()
        if reply.status == 403:
            raise TransportError("配对码无效、已使用或已过期。" if not token else "设备身份无效或已被撤销。")
        if reply.status == 409:
            raise TransportError("设备名称或身份已登记。")
        if reply.status >= 500:
            raise ConnectionError("主控暂不可用。")
        _check(reply.status == 200, f"主控拒绝同步请求（HTTP {reply.status}）。")
        _check(not reply.chunked and reply.getheader("Content-Type") == "application/json")
        size = int(reply.getheader("Content-Length", "0"))
        _check(0 < size <= LIMIT)
        raw = reply.read(LIMIT + 1)
        _check(len(raw) == size)
        result = json.loads(raw.decode("utf-8"))
        _check(isinstance(result, dict))
        return result
    except TransportError:
        raise
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        raise ConnectionError("无法完成同步，请检查主控地址、局域网和监听状态。") from None
    finally:
        conn.close()


def _read(home):
    try:
        path = _private(home) / "device.key"
        info = json.loads(_protect(path.read_bytes(), True))
        _address(info["url"])
        _name(info["name"])
        _check(re.fullmatch("[0-9a-f]{64}", info["pin"]) and
               re.fullmatch("[0-9a-f]{64}", info["token"]) and
               re.fullmatch("[0-9a-f]{32}", info["id"]))
        return info
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        raise TransportError("无法读取本机配对信息，请检查当前用户和设备配置。") from None


def paired(home: Path):
    """Return local pairing metadata, never the device's access token."""
    info = _read(home)
    if info is None:
        return None
    return {k: info[k] for k in ("id", "name", "url")}


def pair(home: Path, url: str, pin: str, code: str, name: str):
    path = _private(home) / "device.key"
    _check(not path.exists(), "已配对，请先解除原配对。")
    _check(isinstance(code, str) and isinstance(pin, str))
    name = _name(name)
    pin = pin.strip().lower().replace(":", "")
    code = code.strip().upper()
    _check(re.fullmatch("[0-9A-F]{24}", code), "配对码格式错误。")
    token = secrets.token_hex(32)
    result = _post(url, pin, "/v1/pair", dict(name=name, code=code, auth=_digest(token.encode())))
    device = result.get("id")
    _check(isinstance(device, str) and re.fullmatch("[0-9a-f]{32}", device))
    public = dict(id=device, name=name, url=url)
    try:
        _write_private(path, _protect(_encode(dict(public, pin=pin, token=token))))
    except (OSError, TransportError):
        raise TransportError("本机凭据未保存，请在主控撤销此次配对后重试。") from None
    return public


def unpair(home: Path):
    """Forget only the local key. Revoke the registered identity on the hub separately."""
    (_private(home) / "device.key").unlink(missing_ok=True)


def request(home: Path, payload: dict):
    info = _read(home)
    _check(info, "执行端尚未配对。")
    return _post(info["url"], info["pin"], "/v1/exchange", payload, info["token"])
