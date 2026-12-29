import unittest

from ai_copilot import (
    generate_shift_report,
    normalize_vi,
    parse_vietnamese_intent,
    predict_thermal_trend,
)


def _sample_state():
    live = {
        "zone1": {
            "door": "LOCKED",
            "occupied": True,
            "last_badge": "01020304",
            "last_employee": "Member 1 (Lead Embedded Eng)",
            "last_access": "GRANTED",
            "security_armed": False,
        },
        "zone2": {
            "temperature": 29.5,
            "humidity": 62.0,
            "light_level": 1800,
            "fan": True,
            "light": False,
            "auto_fan": True,
            "auto_light": True,
            "auto_mode": True,
        },
    }
    cross = {"eco_mode_enabled": True, "eco_saved_events": 3, "last_action": "Eco saved"}
    forecast = {"available": True, "predicted_5m": 31.2, "trend_label": "Tăng nhẹ", "slope_per_min": 0.34, "warning": None}
    analytics = {"comfort_score": 78, "comfort_label": "Trung bình", "power_watts": 60, "forecast": forecast}
    logs = [
        {"time": "09:00:00", "badge": "01020304", "name": "Member 1", "status": "GRANTED", "door": "UNLOCKED"},
        {"time": "09:05:00", "badge": "DEADBEEF", "name": "Unknown Visitor", "status": "DENIED", "door": "LOCKED"},
    ]
    alarms = []
    return live, cross, analytics, logs, alarms


class TestAiCopilot(unittest.TestCase):
    def test_normalize_vi_strips_accents(self):
        self.assertEqual(normalize_vi("Chuẩn bị phòng họp, mở cửa & bật đèn!"), "chuan bi phong hop, mo cua & bat den!")

    def test_compound_fan_and_light_command_with_accents(self):
        live, cross, analytics, logs, alarms = _sample_state()
        res = parse_vietnamese_intent("Phòng nóng quá, bật quạt và tắt đèn giúp tôi", live, cross, analytics, logs, alarms)
        methods = {(a["method"], a["params"]) for a in res["actions"]}
        self.assertIn(("setFan", True), methods)
        self.assertIn(("setLight", False), methods)

    def test_compound_command_without_accents(self):
        live, cross, analytics, logs, alarms = _sample_state()
        res = parse_vietnamese_intent("co khach den, mo cua va bat den", live, cross, analytics, logs, alarms)
        methods = {(a["method"], a["params"]) for a in res["actions"]}
        self.assertEqual(methods, {("unlockDoor", True), ("setLight", True)})

    def test_combo_prepare_meeting_room(self):
        live, cross, analytics, logs, alarms = _sample_state()
        res = parse_vietnamese_intent("Chuẩn bị phòng họp", live, cross, analytics, logs, alarms)
        methods = {(a["method"], a["params"]) for a in res["actions"]}
        self.assertEqual(methods, {("setLight", True), ("setAutoFan", True), ("unlockDoor", True)})

    def test_combo_leave_office_energy_saving(self):
        live, cross, analytics, logs, alarms = _sample_state()
        res = parse_vietnamese_intent("Rời văn phòng, tiết kiệm điện", live, cross, analytics, logs, alarms)
        methods = {(a["method"], a["params"]) for a in res["actions"]}
        self.assertEqual(methods, {("setFan", False), ("setLight", False), ("setEcoMode", True)})

    def test_rfid_attendance_query_returns_real_names(self):
        live, cross, analytics, logs, alarms = _sample_state()
        res = parse_vietnamese_intent("Hôm nay ai đã vào văn phòng?", live, cross, analytics, logs, alarms)
        self.assertEqual(res["actions"], [])
        self.assertIn("Member 1", res["reply"])

    def test_thermal_forecast_rising_and_eta_warning(self):
        # Rising +1.0 C per minute from 30.0 to 32.0 over 120 seconds -> ETA to 35C is 3.0 min
        samples = [(1000.0, 30.0), (1060.0, 31.0), (1120.0, 32.0)]
        fc = predict_thermal_trend(samples, overheat_threshold=35.0)
        self.assertTrue(fc["available"])
        self.assertEqual(fc["trend_label"], "Tăng nhanh")
        self.assertAlmostEqual(fc["slope_per_min"], 1.0, places=2)
        self.assertAlmostEqual(fc["predicted_5m"], 37.0, places=1)
        self.assertAlmostEqual(fc["minutes_to_overheat"], 3.0, places=1)
        self.assertIsNotNone(fc["warning"])

    def test_thermal_forecast_stable(self):
        samples = [(0.0, 25.0), (30.0, 25.0), (60.0, 25.0)]
        fc = predict_thermal_trend(samples)
        self.assertTrue(fc["available"])
        self.assertEqual(fc["trend_label"], "Ổn định")
        self.assertIsNone(fc["minutes_to_overheat"])
        self.assertIsNone(fc["warning"])

    def test_thermal_forecast_insufficient_samples(self):
        fc = predict_thermal_trend([(10.0, 26.0)])
        self.assertFalse(fc["available"])

    def test_generate_shift_report_metrics_and_text(self):
        live, cross, analytics, _, _ = _sample_state()
        telemetry_rows = [(26.0, 55.0, 1200), (30.0, 65.0, 1800), (28.0, 60.0, 1500)]
        access_rows = [
            ("2026-12-28 09:00:00", "Member 1", "GRANTED", "UNLOCKED"),
            ("2026-12-28 09:10:00", "Unknown Visitor", "DENIED", "LOCKED"),
        ]
        alarm_rows = [("2026-12-28 09:10:00", "SECURITY", "Zone 1", 0)]
        rep = generate_shift_report(
            live_state=live,
            cross_zone=cross,
            analytics=analytics,
            telemetry_rows=telemetry_rows,
            access_rows=access_rows,
            alarm_rows=alarm_rows,
            server_time="2026-12-28 17:00:00",
        )
        m = rep["metrics"]
        self.assertEqual(m["telemetry_samples"], 3)
        self.assertEqual(m["temp_min"], 26.0)
        self.assertEqual(m["temp_max"], 30.0)
        self.assertEqual(m["temp_avg"], 28.0)
        self.assertEqual(m["access_granted"], 1)
        self.assertEqual(m["access_denied"], 1)
        self.assertEqual(m["eco_saved_events"], 3)
        self.assertIn("BÁO CÁO VẬN HÀNH", rep["report_text"])
        self.assertIn("Member 1", rep["report_text"])


if __name__ == "__main__":
    unittest.main()
