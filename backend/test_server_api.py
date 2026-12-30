import os
import tempfile
import unittest
from unittest.mock import patch

try:
    import fastapi  # noqa: F401
    import httpx  # noqa: F401
    import paho.mqtt.client  # noqa: F401
    from fastapi.testclient import TestClient

    HAS_BACKEND_DEPS = True
except ImportError:
    HAS_BACKEND_DEPS = False


@unittest.skipUnless(HAS_BACKEND_DEPS, "fastapi, httpx, and paho-mqtt are required (installed in CI)")
class TestBackendServerApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp_dir = tempfile.TemporaryDirectory()
        os.environ["API_KEY"] = "ci-test-secret"
        os.environ["MQTT_USE_TLS"] = "true"
        os.environ["MQTT_USERNAME"] = "ci_user"
        os.environ["MQTT_PASSWORD"] = "ci_pass"

        with patch("paho.mqtt.client.Client.connect_async"), patch("paho.mqtt.client.Client.loop_start"):
            import importlib
            import server

            importlib.reload(server)
            server.DB_FILE = os.path.join(cls.tmp_dir.name, "test_smart_office.db")
            server.init_db()
            cls.server = server
            cls.client = TestClient(server.app)

    @classmethod
    def tearDownClass(cls):
        cls.tmp_dir.cleanup()

    def test_health_endpoint_reports_security_flags(self):
        res = self.client.get("/api/health")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["status"], "ok")
        self.assertTrue(body["mqtt_tls"])
        self.assertTrue(body["mqtt_auth"])
        self.assertTrue(body["api_key_enabled"])
        self.assertIn("mqtt_broker", body)
        self.assertIn("telegram_enabled", body)
        self.assertIn("fcm_ready", body)

    def test_telemetry_latest_schema(self):
        res = self.client.get("/api/telemetry/latest")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertIn("live", body)
        self.assertIn("zone1", body["live"])
        self.assertIn("zone2", body["live"])
        self.assertIn("alarms", body)
        self.assertIn("access_logs", body)

    def test_rpc_requires_valid_api_key(self):
        res_unauth = self.client.post("/api/rpc", json={"method": "setFan", "params": True})
        self.assertEqual(res_unauth.status_code, 401)

        with patch.object(self.server.mqtt_client, "publish") as mock_pub:
            res_ok = self.client.post(
                "/api/rpc",
                headers={"X-API-Key": "ci-test-secret"},
                json={"method": "setFan", "params": True},
            )
            self.assertEqual(res_ok.status_code, 200)
            mock_pub.assert_called_once()

    def test_rule_engine_overheat_alarm_and_clear(self):
        with patch.object(self.server.mqtt_client, "publish"):
            self.server.evaluate_rule_engine("zone2_workspace", {"temperature": 39.0})

        latest = self.client.get("/api/telemetry/latest").json()
        self.assertTrue(len(latest["alarms"]) >= 1)

        res_unauth = self.client.post("/api/alarms/clear")
        self.assertEqual(res_unauth.status_code, 401)

        res_clear = self.client.post("/api/alarms/clear", headers={"X-API-Key": "ci-test-secret"})
        self.assertEqual(res_clear.status_code, 200)

        latest_after = self.client.get("/api/telemetry/latest").json()
        self.assertEqual(len(latest_after["alarms"]), 0)

    def test_export_csv(self):
        res = self.client.get("/api/export/csv")
        self.assertEqual(res.status_code, 200)
        self.assertIn("Log_ID,Timestamp,RFID_UID,Employee_Name,Access_Status,Door_Lock_State", res.text)

    def test_remote_unlock_door_and_eco_mode_and_ai_insights(self):
        with patch.object(self.server.mqtt_client, "publish") as mock_pub:
            res_unlock = self.client.post(
                "/api/rpc",
                headers={"X-API-Key": "ci-test-secret"},
                json={"method": "unlockDoor", "params": True},
            )
            self.assertEqual(res_unlock.status_code, 200)
            self.assertEqual(res_unlock.json()["status"], "door_unlock_sent")
            mock_pub.assert_called_once()
            _, kwargs = mock_pub.call_args
            self.assertFalse(kwargs.get("retain", False))

        res_eco = self.client.post(
            "/api/rpc",
            headers={"X-API-Key": "ci-test-secret"},
            json={"method": "setEcoMode", "params": True},
        )
        self.assertEqual(res_eco.status_code, 200)
        self.assertTrue(res_eco.json()["enabled"])

        res_ai = self.client.post("/api/ai/insights")
        self.assertEqual(res_ai.status_code, 200)
        body = res_ai.json()
        self.assertIn("summary", body)
        self.assertIn("analytics", body)
        self.assertIn("comfort_score", body["analytics"])
        self.assertIn("forecast", body["analytics"])

    def test_ai_copilot_chat_and_shift_report(self):
        # Query without actions works without API key
        res_query = self.client.post("/api/ai/chat", json={"message": "Hôm nay ai đã vào văn phòng?"})
        self.assertEqual(res_query.status_code, 200)
        self.assertEqual(res_query.json()["executed_actions"], [])

        # Action command requires valid API key when API_KEY is set
        res_unauth = self.client.post("/api/ai/chat", json={"message": "Bật quạt và tắt đèn"})
        self.assertEqual(res_unauth.status_code, 401)

        with patch.object(self.server.mqtt_client, "publish") as mock_pub:
            res_ok = self.client.post(
                "/api/ai/chat",
                headers={"X-API-Key": "ci-test-secret"},
                json={"message": "Chuẩn bị phòng họp"},
            )
            self.assertEqual(res_ok.status_code, 200)
            data = res_ok.json()
            self.assertEqual(len(data["executed_actions"]), 3)
            self.assertTrue(mock_pub.called)

        res_rep = self.client.post("/api/ai/report")
        self.assertEqual(res_rep.status_code, 200)
        rep = res_rep.json()
        self.assertIn("report_text", rep)
        self.assertIn("metrics", rep)

    def test_fire_failsafe_unlock_and_safety_over_eco(self):
        # 1. Tier 2 Fire Hazard (>55°C) must unlock Zone 1 door and cut Zone 2 lights
        self.server.rule_cooldowns["temp"] = 0
        self.server.live_state["zone1"]["door"] = "LOCKED"
        self.server.live_state["zone2"]["light"] = True
        with patch.object(self.server.mqtt_client, "publish") as mock_pub:
            self.server.evaluate_rule_engine("zone2_workspace", {"temperature": 62.0})
            self.assertEqual(self.server.live_state["zone1"]["door"], "UNLOCKED")
            self.assertFalse(self.server.live_state["zone2"]["light"])
            self.assertTrue(self.server.live_state["zone2"]["fan"])
            self.assertTrue(mock_pub.called)

        # 2. Safety > Eco: when vacant & temperature > 35°C, Eco must NOT turn off cooling fan
        self.server.cross_zone_state["eco_mode_enabled"] = True
        self.server.cross_zone_state["eco_triggered"] = False
        self.server.cross_zone_state["vacant_since"] = 0.0
        self.server.live_state["zone2"]["temperature"] = 45.0
        self.server.live_state["zone2"]["fan"] = True
        self.server.live_state["zone2"]["light"] = True
        with patch.object(self.server.mqtt_client, "publish"):
            self.server.evaluate_cross_zone_eco(occupied=False, now=100.0)
        self.assertTrue(self.server.live_state["zone2"]["fan"])
        self.assertFalse(self.server.live_state["zone2"]["light"])


if __name__ == "__main__":
    unittest.main()
