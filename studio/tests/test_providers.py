import getpass
import io
import json
import os
import unittest
import warnings
from contextlib import redirect_stderr, redirect_stdout
from email.message import Message
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

from server import Handler, parse_args
from style import DEFAULTS, MODEL_SCHEMA, interpret


class ProviderTest(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {
            "LITERA_OLLAMA_URL": "", "OPENAI_API_KEY": "test-only", "OPENAI_MODEL": "example",
        })
        environment.start()
        self.addCleanup(environment.stop)

    def test_api_requires_explicit_flag(self):
        self.assertEqual(parse_args([]).provider, "rules")
        self.assertIsNone(parse_args(["--ollama"]).api_key)
        os.environ["LITERA_OLLAMA_URL"] = "http://localhost:11434"
        self.assertEqual(parse_args([]).provider, "ollama")
        self.assertEqual(parse_args(["--api"]).provider, "api")
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parse_args(["--api", "--ollama"])

    def test_missing_key_and_hidden_entry(self):
        os.environ["OPENAI_API_KEY"] = ""
        with patch("sys.stdin.isatty", return_value=False), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parse_args(["--api"])
        with patch("sys.stdin.isatty", return_value=True), patch("getpass.getpass", return_value="typed"):
            self.assertEqual(parse_args(["--api"]).api_key, "typed")

    def test_never_accept_visible_terminal_input(self):
        os.environ["OPENAI_API_KEY"] = ""
        def visible_input(prompt):
            warnings.warn("echo enabled", getpass.GetPassWarning)
            self.fail("Reading from an echoing terminal")

        with patch("sys.stdin.isatty", return_value=True), patch("getpass.getpass", visible_input):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parse_args(["--api"])

    def test_mac_browser_launch_uses_masked_dialog_only(self):
        os.environ["OPENAI_API_KEY"] = ""
        output = io.StringIO()
        with patch("sys.platform", "darwin"), patch("sys.stdin.isatty", return_value=True), \
                patch("getpass.getpass", side_effect=AssertionError), patch("server.subprocess.run") as run, \
                redirect_stdout(output), redirect_stderr(output):
            run.return_value = SimpleNamespace(returncode=0, stdout="dummy-input\n")
            self.assertEqual(parse_args(["--api", "--open-browser"]).api_key, "dummy-input")
            self.assertIn("hiddenAnswer: true", run.call_args.args[0][-1])
            run.return_value = SimpleNamespace(returncode=1, stdout="")
            with self.assertRaises(SystemExit):
                parse_args(["--api", "--open-browser"])
        self.assertNotIn("dummy-input", output.getvalue())

    def test_ollama_flag_uses_loopback_without_key(self):
        with patch("style.build_opener") as opener:
            opener.return_value.open.side_effect = TimeoutError()
            result = interpret("афиша", provider=parse_args(["--ollama"]).provider)
            request = opener.return_value.open.call_args.args[0]
        self.assertEqual(request.full_url, "http://127.0.0.1:11434/api/chat")
        self.assertIsNone(request.get_header("Authorization"))
        self.assertEqual(result["mode"], "rules")

    def test_api_request_and_selection(self):
        reply = DEFAULTS | {"base": "mono", "intent": "neutral"}
        envelope = {"choices": [{"message": {"content": json.dumps(reply)}}]}
        with patch("style.build_opener") as opener:
            opener.return_value.open.return_value = io.BytesIO(json.dumps(envelope).encode())
            result = interpret("надпись", provider="api", api_key="test-only")
            request = opener.return_value.open.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.openai.com/v1/chat/completions")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-only")
        self.assertNotIn(b"test-only", request.data)
        payload = json.loads(request.data)
        self.assertEqual(payload["model"], "example")
        self.assertEqual(payload["response_format"]["json_schema"]["schema"], MODEL_SCHEMA)
        self.assertEqual(result["mode"], "api")
        self.assertEqual(result["variants"][0]["params"]["base"], "mono")
        self.assertNotIn("test-only", json.dumps(result))

    def test_api_requires_manual_selection_from_local_studio(self):
        handler = Handler.__new__(Handler)
        handler.server = SimpleNamespace(provider="api", api_key="test-only", server_port=8765)
        handler.path = "/api/style"
        for extra, origin, status, calls in [
            ({}, "http://localhost:8765", 200, 0),
            ({"preview": True}, "http://localhost:8765", 200, 0),
            ({"preview": False}, "https://example.org", 403, 0),
            ({"preview": False}, "http://localhost:8765", 200, 1),
        ]:
            with self.subTest(extra=extra, origin=origin), patch("style._openai") as api, patch.object(handler, "json") as reply:
                api.return_value = DEFAULTS | {"base": "display", "intent": "neutral"}
                data = json.dumps({"prompt": "афиша", **extra}).encode()
                handler.rfile = io.BytesIO(data)
                handler.headers = Message()
                handler.headers["Host"] = "localhost:8765"
                handler.headers["Origin"] = origin
                handler.headers["Content-Type"] = "application/json"
                handler.headers["Content-Length"] = str(len(data))
                handler.do_POST()
                self.assertEqual(reply.call_args.args[0], status)
                self.assertEqual(api.call_count, calls)
                self.assertNotIn("test-only", str(reply.call_args))

    def test_api_fallback_does_not_expose_provider_error_or_use_ollama(self):
        os.environ["LITERA_OLLAMA_URL"] = "http://localhost:11434"
        for code, message in [(401, "ключ"), (429, "квота")]:
            with self.subTest(code=code), patch("style.build_opener") as opener:
                opener.return_value.open.side_effect = HTTPError("url", code, "test-only", {}, None)
                result = interpret("злой шрифт", provider="api", api_key="test-only")
                opener.return_value.open.assert_called_once()
                self.assertEqual(result["mode"], "rules")
                self.assertIn(message, result["warnings"][0])
                self.assertNotIn("test-only", json.dumps(result))

    def test_api_empty_or_invalid_result_uses_rules(self):
        for body in (b'{"choices":[]}', b'{"choices":[{"message":{"content":"{}"}}]}'):
            with patch("style.build_opener") as opener:
                opener.return_value.open.return_value = io.BytesIO(body)
                result = interpret("злой шрифт", provider="api", api_key="test-only")
                self.assertEqual(result["mode"], "rules")
                self.assertGreaterEqual(result["variants"][0]["params"]["weight"], 700)
