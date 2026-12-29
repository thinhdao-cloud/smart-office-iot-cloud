import argparse
import json
import sys
import threading
import time
import urllib.error
import urllib.request
import paho.mqtt.client as mqtt

DEFAULT_URL = "https://smart-office-iot-cloud.onrender.com"
MQTT_BROKER = "broker.hivemq.com"
MQTT_PORT = 1883
TOPIC_TELEMETRY = "finn_smart_office/v1/devices/me/telemetry"
TOPIC_RPC_SUB = "finn_smart_office/v1/devices/me/rpc/request/+"


class LiveE2ETester:
    def __init__(self, base_url: str, api_key: str = ""):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key.strip()
        self.results = []
        self.rpc_lock = threading.Lock()
        self.received_rpcs = []
        self.mqtt_ready = threading.Event()

        try:
            self.mqtt = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        except Exception:
            self.mqtt = mqtt.Client()

        self.mqtt.on_connect = self._on_connect
        self.mqtt.on_message = self._on_message

    def _on_connect(self, client, userdata, flags, rc, properties=None):
        client.subscribe(TOPIC_RPC_SUB)
        self.mqtt_ready.set()

    def _on_message(self, client, userdata, msg):
        try:
            data = json.loads(msg.payload.decode("utf-8"))
            with self.rpc_lock:
                self.received_rpcs.append((time.time(), data))
        except Exception:
            pass

    def start_mqtt(self):
        self.mqtt.connect(MQTT_BROKER, MQTT_PORT, 60)
        self.mqtt.loop_start()
        if not self.mqtt_ready.wait(timeout=10):
            raise RuntimeError("Could not connect to HiveMQ MQTT broker")

    def stop_mqtt(self):
        self.mqtt.loop_stop()
        self.mqtt.disconnect()

    def publish(self, payload: dict):
        self.mqtt.publish(TOPIC_TELEMETRY, json.dumps(payload), qos=1)

    def clear_rpc_log(self):
        with self.rpc_lock:
            self.received_rpcs.clear()

    def wait_for_rpc(self, method: str, expected_param=None, timeout: float = 5.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self.rpc_lock:
                for _, msg in self.received_rpcs:
                    if msg.get("method") == method:
                        if expected_param is None or msg.get("params") == expected_param:
                            return True
            time.sleep(0.2)
        return False

    def http_req(self, method: str, path: str, body=None, timeout: float = 15.0, retries: int = 3):
        headers = {}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode("utf-8")
        if self.api_key:
            headers["X-API-Key"] = self.api_key

        last_err = None
        for attempt in range(1, retries + 1):
            req = urllib.request.Request(
                f"{self.base_url}{path}", data=data, headers=headers, method=method
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
                    return resp.status, raw
            except urllib.error.HTTPError as e:
                return e.code, e.read().decode("utf-8", errors="replace")
            except (urllib.error.URLError, ConnectionResetError, TimeoutError, OSError) as e:
                last_err = e
                if attempt < retries:
                    time.sleep(0.8 * attempt)
        raise last_err

    def get_latest(self) -> dict:
        code, raw = self.http_req("GET", "/api/telemetry/latest")
        if code != 200:
            raise RuntimeError(f"/api/telemetry/latest returned HTTP {code}")
        return json.loads(raw)

    def wait_until(self, check_fn, timeout: float = 6.0):
        deadline = time.time() + timeout
        last_data = None
        while time.time() < deadline:
            last_data = self.get_latest()
            if check_fn(last_data):
                return True, last_data
            time.sleep(0.6)
        return False, last_data

    def record(self, name: str, passed: bool, detail: str = ""):
        self.results.append((name, passed, detail))
        icon = "PASS" if passed else "FAIL"
        suffix = f" — {detail}" if detail else ""
        print(f"[{icon}] {name}{suffix}")

    def run_all(self, run_eco: bool = False):
        print(f"\n=== Smart Office Automated E2E Test ===")
        print(f"Target Server: {self.base_url}")
        print("(Tip: Pause Wokwi tabs while running so they don't overwrite test values)\n")

        # 1. Health & Web Pages (45s timeout on first call to wake Render free tier)
        code, raw = self.http_req("GET", "/api/health", timeout=45.0)
        health = json.loads(raw) if code == 200 else {}
        self.record(
            "1. /api/health & MQTT bridge",
            code == 200 and health.get("mqtt_connected") is True,
            f"HTTP {code}, mqtt_connected={health.get('mqtt_connected')}",
        )

        c_web, _ = self.http_req("GET", "/")
        c_mob, _ = self.http_req("GET", "/mobile")
        self.record(
            "2. Web Dashboard (/) & Mobile Web (/mobile)",
            c_web == 200 and c_mob == 200,
            f"/ -> {c_web}, /mobile -> {c_mob}",
        )

        # Start MQTT virtual probe
        self.start_mqtt()
        try:
            # Reset baseline state
            self.http_req("POST", "/api/alarms/clear")
            self.http_req("POST", "/api/rpc", {"method": "setSecurityArmed", "params": False})
            self.http_req("POST", "/api/rpc", {"method": "setAutoMode", "params": True})

            # 3. Zone 2 Telemetry Ingestion + Analytics
            self.publish({
                "node": "zone2_workspace",
                "temperature": 26.4,
                "humidity": 54.0,
                "light_level": 1150,
                "fan": False,
                "light": False,
                "auto_fan": True,
                "auto_light": True,
                "auto_mode": True,
            })
            ok, data = self.wait_until(
                lambda d: abs(d["live"]["zone2"].get("temperature", 0) - 26.4) < 0.2
            )
            analytics = (data or {}).get("analytics", {})
            self.record(
                "3. Zone 2 MQTT -> Cloud DB & Analytics",
                ok and "comfort_score" in analytics,
                f"temp={data['live']['zone2'].get('temperature')}°C, comfort={analytics.get('comfort_score')}",
            )

            # 4. Decoupled Zone 2 RPC Round-Trip (REST -> Render -> HiveMQ)
            self.clear_rpc_log()
            rpc_checks = [
                ("setFan", True),
                ("setLight", True),
                ("setAutoFan", True),
                ("setAutoLight", True),
                ("setAutoMode", True),
            ]
            all_rpc_ok = True
            for method, param in rpc_checks:
                c, _ = self.http_req("POST", "/api/rpc", {"method": method, "params": param})
                got_mqtt = self.wait_for_rpc(method, param, timeout=4.0)
                if c != 200 or not got_mqtt:
                    all_rpc_ok = False
                    break
            self.record(
                "4. Zone 2 RPC Round-Trip (Fan/Light/Auto)",
                all_rpc_ok,
                "All 5 RPC commands returned HTTP 200 and arrived via MQTT",
            )

            # 5. Zone 1 Valid RFID Swipe + CSV Export
            self.publish({
                "node": "zone1_entrance",
                "badge_id": "01020304",
                "access": "GRANTED",
                "door": "UNLOCKED",
                "occupied": True,
            })
            ok_rfid, _ = self.wait_until(
                lambda d: any(l.get("badge") == "01020304" for l in d.get("access_logs", []))
            )
            c_csv, csv_text = self.http_req("GET", "/api/export/csv")
            self.record(
                "5. Zone 1 Valid RFID Log & CSV Export",
                ok_rfid and c_csv == 200 and "01020304" in csv_text,
                f"rfid_logged={ok_rfid}, csv_http={c_csv}, bytes={len(csv_text)}",
            )

            # 6. Remote Door Unlock RPC
            self.clear_rpc_log()
            c_unlock, _ = self.http_req("POST", "/api/rpc", {"method": "unlockDoor", "params": True})
            got_unlock = self.wait_for_rpc("unlockDoor", True, timeout=4.0)
            ok_door, _ = self.wait_until(
                lambda d: d["live"]["zone1"].get("door") == "UNLOCKED"
            )
            self.record(
                "6. Remote Door Unlock (unlockDoor RPC)",
                c_unlock == 200 and got_unlock and ok_door,
                f"http={c_unlock}, mqtt_received={got_unlock}, state_unlocked={ok_door}",
            )

            # 7. Rule Engine Alarm #1: Unauthorized RFID ('hack') + Clear
            self.http_req("POST", "/api/alarms/clear")
            self.publish({
                "node": "zone1_entrance",
                "badge_id": "DEADBEEF",
                "access": "DENIED",
                "door": "LOCKED",
                "occupied": False,
            })
            ok_hack, d_hack = self.wait_until(
                lambda d: any("DEADBEEF" in a.get("message", "") or a.get("severity") == "SECURITY"
                              for a in d.get("alarms", []))
            )
            self.http_req("POST", "/api/alarms/clear")
            ok_cleared, _ = self.wait_until(lambda d: len(d.get("alarms", [])) == 0)
            self.record(
                "7. Rule Engine: Unauthorized RFID Alarm & Clear",
                ok_hack and ok_cleared,
                f"triggered={ok_hack}, cleared={ok_cleared}",
            )

            # 8. Rule Engine Alarm #2: Overheat (> 35°C)
            self.publish({
                "node": "zone2_workspace",
                "temperature": 38.5,
                "humidity": 55.0,
                "light_level": 1000,
                "fan": False,
                "light": False,
                "auto_fan": False,
                "auto_light": True,
                "auto_mode": False,
            })
            ok_heat, _ = self.wait_until(
                lambda d: any("35" in a.get("message", "") or a.get("severity") == "CRITICAL"
                              for a in d.get("alarms", []))
            )
            self.record(
                "8. Rule Engine: Overheat Alarm (>35°C)",
                ok_heat,
                "triggered" if ok_heat else "not triggered (may be inside 20s anti-spam cooldown)",
            )
            # Cool back down & clear
            self.publish({
                "node": "zone2_workspace",
                "temperature": 25.0,
                "humidity": 55.0,
                "light_level": 1000,
                "fan": False,
                "light": False,
                "auto_fan": True,
                "auto_light": True,
                "auto_mode": True,
            })
            self.http_req("POST", "/api/alarms/clear")

            # 9. Rule Engine Alarm #3: Armed After-Hours PIR Intrusion
            self.http_req("POST", "/api/rpc", {"method": "setSecurityArmed", "params": True})
            time.sleep(0.5)
            self.publish({"node": "zone1_entrance", "occupied": True})
            ok_pir, _ = self.wait_until(
                lambda d: any(a.get("severity") in ("INTRUSION", "SECURITY", "CRITICAL")
                              for a in d.get("alarms", []))
            )
            self.record(
                "9. Rule Engine: Armed PIR Intrusion Alarm",
                ok_pir,
                "triggered" if ok_pir else "not triggered (may be inside 15s PIR cooldown)",
            )
            self.http_req("POST", "/api/rpc", {"method": "setSecurityArmed", "params": False})
            self.http_req("POST", "/api/alarms/clear")

            # 10. AI Copilot: Q&A + Action Execution
            c_q, raw_q = self.http_req(
                "POST", "/api/ai/chat", {"message": "Dự báo nhiệt độ hiện tại thế nào?"}, timeout=20.0
            )
            q_json = json.loads(raw_q) if c_q == 200 else {}
            self.record(
                "10. AI Copilot Query (/api/ai/chat)",
                c_q == 200 and bool(q_json.get("reply")),
                f"source={q_json.get('source')}",
            )

            self.clear_rpc_log()
            c_a, raw_a = self.http_req(
                "POST", "/api/ai/chat", {"message": "Bật quạt giúp tôi"}, timeout=20.0
            )
            a_json = json.loads(raw_a) if c_a == 200 else {}
            acts = a_json.get("executed_actions", [])
            self.record(
                "11. AI Copilot Action Execution (Turn Fan ON)",
                c_a == 200 and len(acts) > 0,
                f"source={a_json.get('source')}, actions={acts}",
            )

            # 12. Optional Cross-Zone Eco Test (~36s)
            if run_eco:
                print("\n... Running Cross-Zone Eco test (takes ~36s) ...")
                before = self.get_latest().get("cross_zone", {}).get("eco_saved_events", 0)
                # Ensure Zone 2 has active load & Zone 1 transitions OCCUPIED -> VACANT
                self.publish({
                    "node": "zone2_workspace",
                    "temperature": 25.0,
                    "humidity": 55.0,
                    "light_level": 1000,
                    "fan": True,
                    "light": True,
                    "auto_fan": False,
                    "auto_light": False,
                    "auto_mode": False,
                })
                self.publish({"node": "zone1_entrance", "occupied": True})
                time.sleep(2)
                eco_fired = False
                for _ in range(13):  # ~39 seconds of vacant heartbeats
                    self.publish({"node": "zone1_entrance", "occupied": False})
                    time.sleep(3)
                    after = self.get_latest().get("cross_zone", {}).get("eco_saved_events", 0)
                    if after > before:
                        eco_fired = True
                        break
                self.record(
                    "12. Cross-Zone Eco Auto-Shutdown (Z1->Z2, 30s)",
                    eco_fired,
                    f"eco_saved_events: {before} -> {after}",
                )

        finally:
            # Clean up so your live dashboard isn't left in an alarm state
            try:
                self.http_req("POST", "/api/rpc", {"method": "setSecurityArmed", "params": False})
                self.http_req("POST", "/api/rpc", {"method": "setAutoMode", "params": True})
                self.publish({"node": "zone1_entrance", "occupied": False, "door": "LOCKED"})
                self.http_req("POST", "/api/alarms/clear")
            except Exception:
                pass
            self.stop_mqtt()

        # Summary
        passed = sum(1 for _, ok, _ in self.results if ok)
        total = len(self.results)
        print(f"\n=== SUMMARY: {passed}/{total} PASSED ===")
        sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Smart Office E2E Live Test")
    parser.add_argument("--url", default=DEFAULT_URL, help="Backend base URL")
    parser.add_argument("--api-key", default="", help="Optional X-API-Key")
    parser.add_argument("--eco", action="store_true", help="Include 35s Cross-Zone Eco test")
    args = parser.parse_args()

    LiveE2ETester(args.url, args.api_key).run_all(run_eco=args.eco)