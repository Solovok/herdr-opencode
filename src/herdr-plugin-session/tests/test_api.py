import json
import os
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from api import ApiError, HerdrApi, load_config


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/api/v1/sessions/by-pane/w1K%3Ap1":
            self._send(200, {"id": "sess-1", "herdr_pane_id": "w1K:p1"})
        elif self.path == "/api/v1/sessions/by-pane/w1K%3Ap1?machine_id=desktop":
            self._send(200, {"id": "sess-desktop", "herdr_pane_id": "w1K:p1"})
        elif self.path == "/api/v1/sessions/by-runtime/ses_abc":
            self._send(200, {"id": "sess-1", "runtime_session_id": "ses_abc"})
        elif self.path == "/api/v1/sessions?include_archived=true&limit=1000":
            self._send(200, [{"id": "sess-old", "archived_at": "2026-10-31T00:00:00Z"}])
        else:
            self._send(404, {"detail": "not found"})

    def do_POST(self):
        length = int(self.headers.get("content-length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        if self.path == "/api/v1/sessions/sess-1/transfer":
            self._send(
                409,
                {
                    "detail": {
                        "code": "target_unreachable",
                        "message": "Herdr helper on desktop is unreachable",
                        "target_machine_id": "desktop",
                    }
                },
            )
        elif self.path == "/api/v1/sessions/sess-1/deferred-transfer":
            self._send(200, {"deferred_restore": {"auto_restore": body.get("auto_restore")}})
        else:
            self._send(404, {"detail": "not found"})


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}/api/v1"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_by_pane_escapes_id(self):
        session = HerdrApi(self.base).by_pane("w1K:p1")
        self.assertEqual(session["id"], "sess-1")

    def test_by_pane_scopes_to_machine(self):
        session = HerdrApi(self.base).by_pane("w1K:p1", "desktop")
        self.assertEqual(session["id"], "sess-desktop")

    def test_by_runtime(self):
        session = HerdrApi(self.base).by_runtime("ses_abc")
        self.assertEqual(session["id"], "sess-1")

    def test_sessions_include_archived(self):
        sessions = HerdrApi(self.base).sessions(include_archived=True)
        self.assertEqual(sessions[0]["id"], "sess-old")

    def test_structured_error_is_preserved(self):
        with self.assertRaises(ApiError) as caught:
            HerdrApi(self.base).transfer("sess-1", "desktop", "req-1")
        error = caught.exception
        self.assertEqual(error.status, 409)
        self.assertEqual(error.code, "target_unreachable")
        self.assertEqual(error.details["target_machine_id"], "desktop")
        self.assertIn("unreachable", str(error))

    def test_deferred_transfer_body(self):
        result = HerdrApi(self.base).defer_transfer(
            "sess-1", "desktop", "req-1", auto_restore=False
        )
        self.assertIs(result["deferred_restore"]["auto_restore"], False)

    def test_config_defaults_and_file(self):
        defaults = load_config()
        self.assertIn("orchestrator_url", defaults)
        self.assertIn("machine_id", defaults)
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "config.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(
                    {
                        "orchestrator_url": "http://example",
                        "auto_restore": False,
                        "machine_id": "desktop",
                    },
                    handle,
                )
            previous = os.environ.get("HERDR_PLUGIN_CONFIG_DIR")
            os.environ["HERDR_PLUGIN_CONFIG_DIR"] = directory
            try:
                loaded = load_config()
            finally:
                if previous is None:
                    os.environ.pop("HERDR_PLUGIN_CONFIG_DIR", None)
                else:
                    os.environ["HERDR_PLUGIN_CONFIG_DIR"] = previous
            self.assertEqual(loaded["orchestrator_url"], "http://example")
            self.assertFalse(loaded["auto_restore"])
            self.assertEqual(loaded["machine_id"], "desktop")


if __name__ == "__main__":
    unittest.main()
