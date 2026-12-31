"""FengBai local edition. Run this file with Python 3.10 or newer."""
from __future__ import annotations

import argparse
import http.client
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time

import fengbai_sdk
from fengbai_sdk import healable, step, validate
import jobs
from project_store import Store, SAMPLE
from server import HOST, Server
from workbench import VERSION, Workbench

ROOT = Path(__file__).resolve().parent
DEFAULT_PORT = 18776


def settings():
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
    home = Path(os.environ.get("FENGBAI_HOME") or base / "FengBai-Preview").expanduser().resolve()
    port = int(os.environ.get("FENGBAI_PORT") or DEFAULT_PORT)
    if not 1024 <= port <= 65535:
        raise ValueError("端口须在 1024–65535 范围内。")
    home.mkdir(parents=True, exist_ok=True)
    return home, port


def lock_home(path):
    # Keep an OS lock for the lifetime of the service, even on a different port.
    lock = path.open("a+b")
    try:
        if sys.platform == "win32":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return lock
    except OSError:
        lock.close()
        raise ValueError("数据目录正在使用，请检查已启动的枫白实例。") from None


def serve(home, port):
    logging.basicConfig(handlers=[RotatingFileHandler(
        home / "service.log", maxBytes=512000, backupCount=2, encoding="utf-8")])
    with lock_home(home / ".lock"), Server(port, None) as httpd:
        session = home / ".session.json"
        app = Workbench(home)
        httpd.app = app
        try:
            info = dict(port=port, instance=httpd.instance, stop=httpd.shutdown_key)
            tmp = home / ".session.tmp"
            tmp.write_text(json.dumps(info), encoding="utf-8")
            if os.name != "nt":
                tmp.chmod(0o600)
            tmp.replace(session)
            app.start()
            print(f"FengBai {VERSION}  {httpd.origin}/", flush=True)
            httpd.serve_forever(poll_interval=0.2)
        except KeyboardInterrupt:
            pass
        finally:
            app.close()
            session.unlink(missing_ok=True)


def local_call(port, stop=None):
    conn = http.client.HTTPConnection(HOST, port, timeout=4)
    try:
        if stop:
            conn.request("POST", "/api/stop", b"{}", {
                "Origin": f"http://{HOST}:{port}", "X-FengBai-Token": stop, "Content-Type": "application/json"})
        else:
            conn.request("GET", "/api/health")
        reply = conn.getresponse()
        data = json.loads(reply.read(4096))
        if reply.status != 200:
            raise ValueError(data.get("error", "本机服务拒绝了请求。"))
        return data
    finally:
        conn.close()


def status(home, port):
    if not (home / ".session.json").is_file():
        return None
    try:
        data = local_call(port)
    except ConnectionRefusedError:
        return None
    except (OSError, http.client.HTTPException, ValueError, AttributeError):
        raise ValueError(f"端口 {port} 不可用，请更换端口。") from None
    try:
        info = json.loads((home / ".session.json").read_text(encoding="utf-8"))
        if (data["app"] == "FengBai-OSS" and info["port"] == port
                and secrets.compare_digest(info["instance"], data["instance"])):
            return info
    except (OSError, TypeError, KeyError, ValueError):
        pass
    raise ValueError(f"端口 {port} 已由其他实例占用。")


def start(home, port):
    if status(home, port):
        return
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    with (home / "startup.log").open("ab") as log:
        child = subprocess.Popen([sys.executable, "-B", "-X", "utf8", str(ROOT / "fengbai.py"), "serve"],
                                 env=dict(os.environ, FENGBAI_HOME=str(home), FENGBAI_PORT=str(port)),
                                 cwd=ROOT, creationflags=flags, start_new_session=os.name != "nt",
                                 stdin=subprocess.DEVNULL, stdout=log, stderr=log)
    for _ in range(80):
        if child.poll() is not None:
            break
        time.sleep(0.1)
        if status(home, port):
            return
    raise ValueError(f"请检查端口 {port} 是否被占用或数据目录是否已在使用。日志位于 {home / 'startup.log'}")


def main():
    cli = argparse.ArgumentParser(description="枫白工作台 · 本机版")
    cli.add_argument("--version", action="version", version=VERSION)
    sub = cli.add_subparsers(dest="command")
    for cmd in ("serve", "stop", "status", "list"):
        sub.add_parser(cmd)
    sub.add_parser("start").add_argument("--open", action="store_true", help="打开工作台")
    add = sub.add_parser("add")
    add.add_argument("script", type=Path)
    add.add_argument("--name", default="")
    sub.add_parser("remove").add_argument("id")
    sub.add_parser("project", help="导入本地可信项目的不可变快照").add_argument("folder", type=Path)
    sub.add_parser("sample", help="导入库存汇总 AI 故障样例")
    args = cli.parse_args()
    home, port = settings()
    url = f"http://{HOST}:{port}/"
    if args.command in ("project", "sample"):
        sample = args.command == "sample"
        item = Store(home).register(SAMPLE if sample else args.folder, sample=sample)
        print(f"本机项目 {item['project']} v{item['version']}  {item['digest']}，未同步、未执行。")
    elif args.command == "add":
        script_path = Path(args.script).expanduser()
        if str(script_path).startswith(("\\\\", "//")):
            raise ValueError("请选择可读取的本地 .py 文件")
        script_path = script_path.resolve(strict=True)
        if not script_path.is_file() or script_path.suffix.lower() != ".py":
            raise ValueError("请选择可读取的本地 .py 文件")
        inspection = fengbai_sdk.inspect_script(script_path)
        if inspection["readyForAutoHeal"]:
            with tempfile.TemporaryDirectory(prefix="fengbai-sdk-") as stage:
                compiled = fengbai_sdk.compile_decorator_project(script_path, Path(stage), args.name)
                item = Store(home).register(Path(stage))
            print(f"已将单文件装饰器脚本登记为可自愈项目 {item['project']} v{item['version']}  {compiled['name']}，未执行。")
            print(f"  采集步骤: {', '.join(inspection['steps'])}  自愈函数: {inspection['healable']}  校验: {inspection['validator'] or '默认非空检查'}")
            if inspection["missing"]:
                print(f"  ⚠ 当前 Python 缺少依赖: {', '.join(inspection['missing'])}")
        else:
            job = jobs.register(home, args.script, args.name)
            print(f"已登记 {job['id']}  {job['name']}，未执行。")
            if inspection["missing"]:
                print(f"  ⚠ 当前 Python 缺少依赖: {', '.join(inspection['missing'])}")
    elif args.command == "remove":
        jobs.remove(home, args.id)
        print("已撤销后续运行授权，历史记录保留。")
    elif args.command == "list":
        for row in jobs.list_jobs(home):
            print(row["id"], row["name"], row["reason"] or "就绪")
    elif args.command == "status":
        print(url if status(home, port) else "未启动")
        print("数据目录", home)
    elif args.command == "stop":
        info = status(home, port)
        if info:
            local_call(port, info["stop"])
            for _ in range(60):
                time.sleep(0.1)
                if not (home / ".session.json").exists():
                    break
            else:
                raise ValueError("服务仍在退出，请稍后查看 status。")
        print("工作台已停止。")
    elif args.command == "start":
        start(home, port)
        print(url)
        if args.open:
            import webbrowser
            webbrowser.open(url)
    else:
        serve(home, port)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, http.client.HTTPException) as exc:
        sys.exit(str(exc))
