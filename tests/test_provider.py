"""No cloud calls, Codex sessions or personal configuration in this suite."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

import model_provider as ai


BEFORE = 'total += row["quantity"]'
AFTER = 'total += row["units"]'
CONTEXT = dict(error="KeyError", line=9, before=BEFORE,
               source='def transform(row):\n    total = 0\n    ' + BEFORE + '\n    return total',
               fields={"quantity": "units"}, private_log="do-not-forward")


def result(text):
    return json.dumps({"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}).encode()


@contextmanager
def fixture():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, self.headers.get("Authorization"), payload))
            status, data = responses.pop(0) if responses else (500, b"extra-request")
            self.send_response(status)
            if status in (301, 302, 307, 308):
                self.send_header("Location", "/redirect")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    responses, requests = [], []
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            with patch.dict(os.environ, FENGBAI_AI="openai", FENGBAI_AI_KEY="dummy",
                            FENGBAI_AI_MODEL="test-model",
                            FENGBAI_AI_URL=f"http://127.0.0.1:{server.server_port}/v1/chat/completions"):
                yield responses, requests
        finally:
            server.shutdown()
            thread.join()


class ProviderTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, FENGBAI_AI="off", FENGBAI_AI_MODEL="",
                         FENGBAI_AI_KEY="", FENGBAI_AI_URL="")
        env.start()
        self.addCleanup(env.stop)

    def test_disabled_and_incomplete_settings_do_not_call_any_provider(self):
        with patch.object(ai, "_codex") as codex, patch.object(ai, "_openai") as api:
            for provider in ("", "off", "invalid", "openai"):
                with patch.dict(os.environ, FENGBAI_AI=provider):
                    self.assertFalse(ai.describe()["enabled"])
                    with self.assertRaises(ai.ModelError):
                        ai.propose(CONTEXT)
            codex.assert_not_called()
            api.assert_not_called()

    def test_url_validation_and_config_privacy(self):
        with patch.dict(os.environ, FENGBAI_AI="openai", FENGBAI_AI_KEY="fake-private-key",
                        FENGBAI_AI_MODEL="sample"):
            for url in ("http://example.invalid/v1/chat/completions",
                        "http://127.0.0.1.example.invalid/chat/completions",
                        "https://u:p@example.invalid/chat/completions",
                        "https://example.invalid/v1",
                        "https://example.invalid/chat/completions?token=info",
                        "file:///chat/completions"):
                os.environ["FENGBAI_AI_URL"] = url
                self.assertFalse(ai.describe()["enabled"])
            for url in ("https://example.invalid/v1/chat/completions",
                        "http://localhost:1234/v1/chat/completions",
                        "http://[::1]:1234/chat/completions"):
                os.environ["FENGBAI_AI_URL"] = url
                self.assertEqual(ai.describe(), dict(enabled=True, provider="openai", model="sample"))
            for name in ("--unsafe", "sk-not-a-model", "https://bad.invalid", "two\nlines"):
                os.environ["FENGBAI_AI_MODEL"] = name
                self.assertFalse(ai.describe()["enabled"])
                self.assertNotIn(name, str(ai.describe()))

    def test_local_http_proposal_and_independent_review(self):
        with fixture() as (responses, requests):
            responses.extend((200, result(msg)) for msg in (AFTER, "APPROVE", "REJECT", "APPROVE it"))
            self.assertEqual(ai.propose(CONTEXT), AFTER)
            review = dict(CONTEXT, after=AFTER)
            self.assertTrue(ai.review(review))
            self.assertFalse(ai.review(review))
            self.assertFalse(ai.review(review))
            self.assertEqual(len(requests), 4)
            path, auth, payload = requests[0]
            self.assertEqual((path, auth), ("/v1/chat/completions", "Bearer dummy"))
            self.assertEqual(payload["model"], "test-model")
            self.assertNotIn(CONTEXT["private_log"], json.dumps(requests))
            self.assertNotIn("after", json.loads(payload["messages"][1]["content"]))
            second = requests[1][2]["messages"]
            self.assertEqual(json.loads(second[1]["content"])["after"], AFTER)
            self.assertNotEqual(payload["messages"][0]["content"], second[0]["content"])

    def test_redirect_errors_and_oversize_never_leak_or_retry(self):
        errors = [(307, b"private-url"), (401, b"secret-response"),
                  (200, b"bad-json"), (200, b"x" * (ai.MAX_RESPONSE + 1)),
                  (200, result("first\nsecond")), (200, result("REJECT")),
                  (200, result("x" * (ai.MAX_LINE + 1))), (200, result(None))]
        with fixture() as (responses, requests):
            responses.extend(errors)
            for _ in errors:
                with self.assertRaises(ai.ModelError) as exc:
                    ai.propose(CONTEXT)
                for marker in ("private-url", "dummy", "secret-response", "127.0.0.1", "bad-json"):
                    self.assertNotIn(marker, str(exc.exception))
            with self.assertRaises(ai.ModelError):
                ai.propose(dict(CONTEXT, source="x" * ai.MAX_CONTEXT))
            self.assertEqual(len(requests), len(errors))

    def test_windows_npm_shim_is_never_executed_as_shell_input(self):
        with tempfile.TemporaryDirectory() as folder:
            prefix = Path(folder) / "示例 npm"
            entry = prefix / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
            entry.parent.mkdir(parents=True)
            entry.touch()
            node = prefix / "node.exe"
            node.touch()
            self.assertEqual(ai._npm_command(prefix / "codex.cmd"), [str(node), str(entry)])
            entry.unlink()
            with self.assertRaises(ai.ModelError):
                ai._npm_command(prefix / "codex.cmd")

    def test_codex_uses_stdin_and_empty_temporary_directory(self):
        with patch.dict(os.environ, FENGBAI_AI="codex", FENGBAI_AI_MODEL="test-model",
                        FENGBAI_AI_KEY="private-key"), patch.object(
                ai, "_codex_command", return_value=["mock-codex"]), patch.object(
                ai.subprocess, "Popen") as launch:
            proc = launch.return_value
            proc.returncode = 0

            def reply(_prompt, timeout):
                argv = launch.call_args.args[0]
                path = Path(argv[argv.index("--output-last-message") + 1])
                path.write_text(AFTER, encoding="utf-8")

            proc.communicate.side_effect = reply
            self.assertEqual(ai.propose(CONTEXT), AFTER)
            args = launch.call_args.args[0]
            kwargs = launch.call_args.kwargs
            self.assertFalse(kwargs["shell"])
            self.assertNotIn("FENGBAI_AI_KEY", kwargs["env"])
            self.assertFalse(Path(kwargs["cwd"]).exists())
            for flag in ("--ephemeral", "--no-read-memories", "--no-subagents", "--ignore-user-config"):
                self.assertIn(flag, args)
            self.assertEqual(args[args.index("--sandbox") + 1], "read-only")
            self.assertEqual(args[args.index("--web-search") + 1], "disabled")
            self.assertNotIn(BEFORE, str(args))
            self.assertIn(b"quantity", proc.communicate.call_args.args[0])

    def test_codex_timeout_stops_process_and_does_not_fallback(self):
        with patch.dict(os.environ, FENGBAI_AI="codex"), patch.object(
                ai, "_codex_command", return_value=["mock-codex"]), patch.object(
                ai.subprocess, "Popen") as launch, patch.object(ai, "_stop_tree") as stop, patch.object(
                ai, "_openai") as fallback:
            proc = launch.return_value
            proc.communicate.side_effect = subprocess.TimeoutExpired("mock-codex", 1)
            with self.assertRaises(ai.ModelError):
                ai.propose(CONTEXT)
            stop.assert_called_once_with(proc)
            fallback.assert_not_called()


if __name__ == "__main__":
    unittest.main()
