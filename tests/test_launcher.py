"""Exercise the real CLI in fresh temporary homes on a private loopback port."""

from http.client import HTTPConnection
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest

ENTRY = Path(__file__).resolve().parents[1] / "fengbai.py"
HOST = "127.0.0.1"


def temporary_port():
    for _ in range(20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind((HOST, 0))
            port = sock.getsockname()[1]
            if 1024 <= port <= 65535 and port not in (18776, 18777):
                return port
    raise RuntimeError("No temporary loopback port available")


class LauncherTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="fengbai-launcher-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.home = self.root / "全新 测试目录"
        self.other = self.root / "other"
        self.port = temporary_port()
        self.url = f"http://{HOST}:{self.port}/"
        self.addCleanup(self.stop_if_running)

    def cli(self, *args, home=None, success=True):
        folder = home or self.home
        self.assertIn(folder, (self.home, self.other))
        self.assertGreaterEqual(self.port, 1024)
        env = dict(os.environ, FENGBAI_HOME=str(folder), FENGBAI_PORT=str(self.port),
                   PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
        result = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(ENTRY), *args],
            cwd=self.root, env=env, stdin=subprocess.DEVNULL, capture_output=True,
            encoding="utf-8", timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.assertEqual(result.returncode == 0, success,
                         f"{args[0]} returned {result.returncode}: {result.stderr}")
        return result.stdout

    def stop_if_running(self):
        # The launcher verifies the home, port and instance before sending stop.
        if (self.home / ".session.json").is_file():
            self.cli("stop")

    def local_jobs(self):
        self.assertIn(self.url, self.cli("status"))
        conn = HTTPConnection(HOST, self.port, timeout=5)
        try:
            conn.request("GET", "/api/tasks")
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            state = json.loads(response.read())
        finally:
            conn.close()
        self.assertEqual(state["total"], 0)
        return [task for task in state["tasks"] if task["kind"] == "python"]

    def test_launch_duplicate_conflict_and_restart(self):
        session = self.home / ".session.json"
        self.assertFalse(self.home.exists())
        self.assertIn(self.url, self.cli("start"))
        original = session.read_bytes()
        first = json.loads(original)["instance"]
        self.assertEqual(self.local_jobs(), [])
        self.assertIn(self.url, self.cli("start"))
        self.assertEqual(first, json.loads(session.read_bytes())["instance"])

        # A different home cannot take over the port or stop its current owner.
        self.cli("start", home=self.other, success=False)
        self.assertFalse((self.other / ".session.json").exists())
        self.cli("stop", home=self.other)
        self.assertIn(self.url, self.cli("status"))
        self.assertEqual(first, json.loads(session.read_bytes())["instance"])

        fixture = self.root / "fixture.py"
        fixture.write_text("raise AssertionError('registration must not run this')\n", encoding="utf-8")
        self.cli("add", str(fixture), "--name", "持久化验证")
        jobs = self.local_jobs()
        self.assertEqual([job["name"] for job in jobs], ["持久化验证"])
        self.cli("stop")
        self.assertFalse(session.exists())
        self.assertNotIn(self.url, self.cli("status"))

        self.cli("start")
        self.assertNotEqual(first, json.loads(session.read_bytes())["instance"])
        # Even a saved session from a previous test process cannot stop this one.
        (self.other / ".session.json").write_bytes(original)
        self.cli("stop", home=self.other, success=False)
        self.assertEqual(self.local_jobs(), jobs)
        self.cli("stop")
        self.assertFalse(session.exists())
        self.assertNotIn(self.url, self.cli("status"))


if __name__ == "__main__":
    unittest.main()
