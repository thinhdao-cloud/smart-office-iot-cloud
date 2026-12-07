import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from desktop_app import SmartOfficeApiClient, load_config, normalize_url, save_config


class _MockMiniThingsBoardHandler(BaseHTTPRequestHandler):
    expected_api_key = "secret-key-123"
    last_rpc = None
    alarms_cleared = False

    def log_message(self, format, *args):
        pass

    def _send_json(self, code, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/health":
            self._send_json(200, {"status": "ok", "db": "ok"})
        elif self.path == "/api/telemetry/latest":
            self._send_json(
                200,
                {
                    "live": {
                        "zone1": {"occupied": True, "security_armed": False, "last_employee": "Alice"},
                        "zone2": {
                            "temperature": 27.5,
                            "humidity": 60.0,
                            "light_level": 1200,
                            "fan": False,
                            "light": True,
                            "auto_fan": True,
                            "auto_light": False,
                            "updated_at": "21:00:00",
                        },
                    },
                    "alarms": [],
                    "access_logs": [],
                },
            )
        else:
            self._send_json(404, {"detail": "Not found"})

    def do_POST(self):
        api_key = self.headers.get("X-API-Key", "")
        if api_key != self.expected_api_key:
            self._send_json(401, {"detail": "Invalid API key"})
            return

        if self.path == "/api/rpc":
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length).decode("utf-8")
            _MockMiniThingsBoardHandler.last_rpc = json.loads(raw)
            self._send_json(200, {"status": "sent"})
        elif self.path == "/api/alarms/clear":
            _MockMiniThingsBoardHandler.alarms_cleared = True
            self._send_json(200, {"status": "cleared"})
        else:
            self._send_json(404, {"detail": "Not found"})


class TestDesktopAppClient(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), _MockMiniThingsBoardHandler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.port}/"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_normalize_url(self):
        self.assertEqual(normalize_url("https://example.com/// "), "https://example.com")

    def test_config_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "cfg.json"
            save_config("http://localhost:8000/", "my-secret", cfg_path)
            loaded = load_config(cfg_path)
            self.assertEqual(loaded["api_base"], "http://localhost:8000")
            self.assertEqual(loaded["api_key"], "my-secret")

    def test_health_and_telemetry(self):
        client = SmartOfficeApiClient(self.base_url)
        ok, msg = client.check_health()
        self.assertTrue(ok)
        self.assertIn("200", msg)

        data = client.get_latest_telemetry()
        self.assertEqual(data["live"]["zone2"]["temperature"], 27.5)

    def test_rpc_unauthorized_without_key(self):
        client = SmartOfficeApiClient(self.base_url, api_key="wrong-key")
        ok, code, _ = client.send_rpc("setFan", True)
        self.assertFalse(ok)
        self.assertEqual(code, 401)

    def test_rpc_and_clear_alarms_with_valid_key(self):
        client = SmartOfficeApiClient(self.base_url, api_key="secret-key-123")
        ok, code, _ = client.send_rpc("setFan", True)
        self.assertTrue(ok)
        self.assertEqual(code, 200)
        self.assertEqual(_MockMiniThingsBoardHandler.last_rpc, {"method": "setFan", "params": True})

        ok, code, _ = client.clear_alarms()
        self.assertTrue(ok)
        self.assertEqual(code, 200)
        self.assertTrue(_MockMiniThingsBoardHandler.alarms_cleared)


if __name__ == "__main__":
    unittest.main()
