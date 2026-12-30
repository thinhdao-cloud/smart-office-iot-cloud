import os
import sys
import ssl
import hmac
import json
import sqlite3
import time
import socket
import threading
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from fastapi import FastAPI, Depends, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, PlainTextResponse
from pydantic import BaseModel
import paho.mqtt.client as mqtt
import uvicorn

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)
from ai_copilot import (
    describe_action,
    generate_shift_report,
    handle_ai_chat,
    predict_thermal_trend,
)

# =====================================================================
# 1. CONFIGURATION & TOPICS (Mini-ThingsBoard Core)
# =====================================================================
MQTT_BROKER = os.environ.get("MQTT_BROKER", "broker.hivemq.com")
MQTT_USE_TLS = os.environ.get("MQTT_USE_TLS", "").strip().lower() in ("1", "true", "yes")
MQTT_PORT = int(os.environ.get("MQTT_PORT", 8883 if MQTT_USE_TLS else 1883))
MQTT_USERNAME = os.environ.get("MQTT_USERNAME", "")
MQTT_PASSWORD = os.environ.get("MQTT_PASSWORD", "")
MQTT_TOPIC_PREFIX = os.environ.get("MQTT_TOPIC_PREFIX", "finn_smart_office").strip("/") or "finn_smart_office"
TOPIC_TELEMETRY = f"{MQTT_TOPIC_PREFIX}/v1/devices/me/telemetry"
TOPIC_RPC_PUB = f"{MQTT_TOPIC_PREFIX}/v1/devices/me/rpc/request/1"
DB_FILE = "smart_office.db"

# Persistent storage (ThingsBoard DAO equivalent). Set DATABASE_URL to a
# Postgres URL to survive restarts on Render; otherwise fall back to SQLite.
DATABASE_URL = os.environ.get("DATABASE_URL", "")
USE_POSTGRES = DATABASE_URL.startswith(("postgres://", "postgresql://"))
if USE_POSTGRES:
    import psycopg

# Shared secret for control endpoints (ThingsBoard JWT/credential check
# equivalent). Empty = auth disabled, e.g. local development.
API_KEY = os.environ.get("API_KEY", "")

# Render servers run in UTC; store and show office local time instead.
# Vietnam = UTC+7 (no daylight saving), override with TZ_OFFSET_HOURS.
LOCAL_TZ = timezone(timedelta(hours=float(os.environ.get("TZ_OFFSET_HOURS", 7))))
STARTED_AT = time.time()

def now_local() -> datetime:
    return datetime.now(LOCAL_TZ)

def db_timestamp() -> str:
    """Full date + time for storage, so multi-day attendance logs stay distinct."""
    return now_local().strftime("%Y-%m-%d %H:%M:%S")

def short_time(ts: str) -> str:
    """Display time only; works for new 'YYYY-MM-DD HH:MM:SS' and legacy 'HH:MM:SS' rows."""
    return (ts or "")[-8:]

# Notification channel (ThingsBoard "Notification Center" equivalent).
# Disabled when either variable is missing.
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

FIREBASE_SERVICE_ACCOUNT_JSON = os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON", "")
FCM_TOPIC = os.environ.get("FCM_TOPIC", "smart_office_alarms")
FCM_READY = False

if FIREBASE_SERVICE_ACCOUNT_JSON:
    try:
        import firebase_admin
        from firebase_admin import credentials, messaging
        cred_dict = json.loads(FIREBASE_SERVICE_ACCOUNT_JSON)
        if not firebase_admin._apps:
            firebase_admin.initialize_app(credentials.Certificate(cred_dict))
        FCM_READY = True
        print("🔔 [FCM] Firebase Cloud Messaging initialized.")
    except Exception as e:
        print(f"⚠️  [FCM] Init failed: {e}")

# Optional LLM APIs for AI Copilot (priority: DeepSeek -> Gemini -> built-in Vietnamese engine)
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "").strip()
DEEPSEEK_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat").strip() or "deepseek-chat"
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"

# Cross-Zone Eco Automation: auto-off Zone 2 fan/light when Zone 1 is vacant for N seconds
ECO_VACANT_SECONDS = int(os.environ.get("ECO_VACANT_SECONDS", 30))

app = FastAPI(title="Custom Mini-ThingsBoard IoT Platform")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

EMPLOYEE_DIRECTORY = {
    "01020304": "Member 1 (Lead Embedded Eng)",
    "11223344": "Member 2 (Cloud Architect)",
    "55667788": "Member 3 (Client Developer)",
    "REMOTE": "Mở khóa từ xa (Admin/App)"
}

live_state = {
    "zone1": {
        "door": "LOCKED",
        "occupied": False,
        "last_badge": "None",
        "last_employee": "None",
        "last_access": "None",
        "security_armed": False,
        "updated_at": "Waiting..."
    },
    "zone2": {
        "temperature": 24.0,
        "humidity": 50.0,
        "light_level": 0,
        "fan": False,
        "light": False,
        "auto_fan": True,
        "auto_light": True,
        "auto_mode": True,
        "updated_at": "Waiting..."
    }
}

cross_zone_state = {
    "eco_mode_enabled": True,
    "vacant_timeout_seconds": ECO_VACANT_SECONDS,
    "vacant_since": None,
    "eco_triggered": False,
    "eco_saved_events": 0,
    "last_action": "Chưa kích hoạt (sẵn sàng liên kết Zone 1 → Zone 2)"
}

rule_cooldowns = {"temp": 0, "pir": 0, "anomaly": 0}
recent_temp_samples = []
thermal_trend_samples = []

# =====================================================================
# 2. DATABASE LAYER (Telemetry, RFID Attendance, & System Alarms)
# =====================================================================
class _Cursor:
    """Thin wrapper so the SQL below works on both SQLite (?) and Postgres (%s)."""
    def __init__(self, cur):
        self._cur = cur

    def execute(self, sql, params=()):
        if USE_POSTGRES:
            sql = sql.replace("?", "%s")
        self._cur.execute(sql, params)
        return self

    def fetchall(self):
        return self._cur.fetchall()

@contextmanager
def get_db():
    """One connection per unit of work; commits on success, always closes."""
    conn = psycopg.connect(DATABASE_URL, connect_timeout=5) if USE_POSTGRES else sqlite3.connect(DB_FILE)
    try:
        yield _Cursor(conn.cursor())
        conn.commit()
    finally:
        conn.close()

def init_db():
    pk = "SERIAL PRIMARY KEY" if USE_POSTGRES else "INTEGER PRIMARY KEY AUTOINCREMENT"
    with get_db() as c:
        _create_tables(c, pk)
    if not USE_POSTGRES:
        # Migration for SQLite files created before employee_name existed
        try:
            with get_db() as c:
                c.execute("ALTER TABLE access_logs ADD COLUMN employee_name TEXT DEFAULT 'Unknown Visitor'")
        except sqlite3.OperationalError:
            pass

def _create_tables(c, pk):
    c.execute(f'''CREATE TABLE IF NOT EXISTS climate_telemetry (
                    id {pk},
                    timestamp TEXT,
                    temperature REAL,
                    humidity REAL,
                    light_level INTEGER,
                    fan INTEGER,
                    light INTEGER,
                    auto_mode INTEGER
                )''')
    c.execute(f'''CREATE TABLE IF NOT EXISTS access_logs (
                    id {pk},
                    timestamp TEXT,
                    badge_id TEXT,
                    employee_name TEXT,
                    access_status TEXT,
                    door_state TEXT
                )''')
    c.execute(f'''CREATE TABLE IF NOT EXISTS system_alarms (
                    id {pk},
                    timestamp TEXT,
                    severity TEXT,
                    source_node TEXT,
                    message TEXT,
                    active INTEGER DEFAULT 1
                )''')

init_db()

def require_api_key(x_api_key: str = Header(default="")):
    if API_KEY and not hmac.compare_digest(x_api_key.encode(), API_KEY.encode()):
        raise HTTPException(status_code=401, detail="Invalid or missing API key")

def _post_telegram(text: str):
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    body = json.dumps({"chat_id": TELEGRAM_CHAT_ID, "text": text}).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=10).close()
    except Exception as e:
        # Never let a notification failure break the rule engine
        print(f"⚠️  [TELEGRAM] Send failed: {e}")

def send_notification(text: str):
    """Fire-and-forget so the MQTT callback is never blocked by network I/O."""
    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID):
        return
    threading.Thread(target=_post_telegram, args=(text,), daemon=True).start()

def send_lockscreen_push(severity: str, source_node: str, message: str):
    """Sends an urgent native Android push via Firebase Cloud Messaging."""
    if not FCM_READY:
        return

    def _post():
        try:
            msg = messaging.Message(
                topic=FCM_TOPIC,
                notification=messaging.Notification(
                    title=f"🚨 [{severity}] {source_node}",
                    body=message,
                ),
                android=messaging.AndroidConfig(
                    priority="high",
                    notification=messaging.AndroidNotification(
                        sound="default",
                        color="#e11d48",
                    ),
                ),
            )
            resp = messaging.send(msg)
            print(f"📲 [FCM] Sent push: {resp}")
        except Exception as e:
            print(f"⚠️  [FCM] Send failed: {e}")

    threading.Thread(target=_post, daemon=True).start()

def trigger_alarm(severity: str, source_node: str, message: str):
    now_str = db_timestamp()
    with get_db() as c:
        c.execute('''INSERT INTO system_alarms (timestamp, severity, source_node, message, active)
                     VALUES (?, ?, ?, ?, 1)''', (now_str, severity, source_node, message))
    print(f"🚨 [ALARM TRIGGERED] [{severity}] {source_node}: {message}")
    send_notification(f"🚨 Smart Office – {severity}\n📍 {source_node}\n{message}\n🕒 {now_str}")
    send_lockscreen_push(severity, source_node, message)

# =====================================================================
# 2.5 CUSTOM THINGSBOARD RULE ENGINE & CROSS-ZONE ECO AUTOMATION
# =====================================================================
def evaluate_cross_zone_eco(occupied: bool, now: float):
    """Cross-zone link: Zone 1 occupancy drives Zone 2 energy-saving mode."""
    if not cross_zone_state["eco_mode_enabled"]:
        cross_zone_state["vacant_since"] = None
        return

    now_hhmmss = now_local().strftime("%H:%M:%S")
    if occupied:
        cross_zone_state["vacant_since"] = None
        if cross_zone_state["eco_triggered"]:
            cross_zone_state["eco_triggered"] = False
            live_state["zone2"]["auto_fan"] = True
            live_state["zone2"]["auto_light"] = True
            live_state["zone2"]["auto_mode"] = True
            mqtt_client.publish(TOPIC_RPC_PUB, json.dumps({"method": "setAutoMode", "params": True}), qos=1)
            cross_zone_state["last_action"] = f"{now_hhmmss} — Có người vào Zone 1 → Khôi phục AUTO cho Zone 2"
        return

    # Room is vacant
    if cross_zone_state["vacant_since"] is None:
        cross_zone_state["vacant_since"] = now
        return

    elapsed = now - cross_zone_state["vacant_since"]
    timeout_s = cross_zone_state["vacant_timeout_seconds"]
    z2 = live_state["zone2"]
    is_overheat = float(z2.get("temperature", 0.0)) > 35.0

    # Safety > Eco: never cut emergency cooling fan when Zone 2 is overheated (> 35°C)
    if elapsed >= timeout_s and not cross_zone_state["eco_triggered"] and (z2["fan"] or z2["light"]):
        if is_overheat:
            if z2["light"]:
                cross_zone_state["eco_triggered"] = True
                cross_zone_state["eco_saved_events"] += 1
                z2["auto_light"] = False
                z2["auto_mode"] = False
                z2["light"] = False
                mqtt_client.publish(TOPIC_RPC_PUB, json.dumps({"method": "setLight", "params": False}), qos=1)
                cross_zone_state["last_action"] = f"{now_hhmmss} — Phòng trống nhưng quá nhiệt (>35°C) → Chỉ tắt Đèn, giữ Quạt an toàn"
            else:
                cross_zone_state["last_action"] = f"{now_hhmmss} — Safety > Eco: Giữ Quạt làm mát do nhiệt độ >35°C"
            return

        cross_zone_state["eco_triggered"] = True
        cross_zone_state["eco_saved_events"] += 1
        z2["auto_fan"] = False
        z2["auto_light"] = False
        z2["auto_mode"] = False
        z2["fan"] = False
        z2["light"] = False
        mqtt_client.publish(TOPIC_RPC_PUB, json.dumps({"method": "setFan", "params": False}), qos=1)
        mqtt_client.publish(TOPIC_RPC_PUB, json.dumps({"method": "setLight", "params": False}), qos=1)
        cross_zone_state["last_action"] = f"{now_hhmmss} — Phòng trống {timeout_s}s → Tự tắt Quạt & Đèn Zone 2 (Eco)"


def compute_smart_analytics() -> dict:
    """Built-in real-time comfort index, power estimate, and thermal anomaly detection."""
    z1 = live_state["zone1"]
    z2 = live_state["zone2"]
    temp = float(z2["temperature"])
    hum = float(z2["humidity"])
    ldr = int(z2["light_level"])

    # Comfort Score (0-100): ideal 22-26°C, 40-65% humidity
    score = 100
    if temp > 26.0:
        score -= min(45, int((temp - 26.0) * 5))
    elif temp < 20.0:
        score -= min(45, int((20.0 - temp) * 4))
    if hum > 65.0:
        score -= min(25, int((hum - 65.0) * 1.2))
    elif hum < 35.0:
        score -= min(25, int((35.0 - hum) * 1.2))
    score = max(0, min(100, score))

    if score >= 80:
        comfort_label = "Thoải mái"
    elif score >= 55:
        comfort_label = "Trung bình"
    else:
        comfort_label = "Kém / Cần điều chỉnh"

    # Estimated instantaneous power draw (Fan ~60W, Office Light ~40W)
    power_watts = (60 if z2["fan"] else 0) + (40 if z2["light"] else 0)

    # Rapid temperature rise anomaly (ΔT >= 3.0°C within recent 30s window)
    anomaly_text = None
    if len(recent_temp_samples) >= 2:
        delta = recent_temp_samples[-1][1] - recent_temp_samples[0][1]
        if delta >= 3.0:
            anomaly_text = f"Nhiệt độ tăng nhanh +{delta:.1f}°C trong thời gian ngắn"

    return {
        "comfort_score": score,
        "comfort_label": comfort_label,
        "power_watts": power_watts,
        "anomaly": anomaly_text,
        "forecast": predict_thermal_trend(thermal_trend_samples),
        "eco_saved_events": cross_zone_state["eco_saved_events"],
        "room_occupied": z1["occupied"],
        "ai_provider": "deepseek" if DEEPSEEK_API_KEY else ("gemini" if GEMINI_API_KEY else "local-analytics"),
    }


def generate_ai_insights(history: list, logs: list, alarms: list) -> dict:
    """Hybrid AI assistant: uses Gemini API when configured, otherwise smart Vietnamese local analysis."""
    analytics = compute_smart_analytics()
    z1 = live_state["zone1"]
    z2 = live_state["zone2"]

    if GEMINI_API_KEY:
        try:
            prompt = (
                "Bạn là Trợ lý AI vận hành Văn phòng Thông minh (Smart Office IoT). "
                "Dựa trên dữ liệu thời gian thực sau, hãy trả lời ngắn gọn bằng tiếng Việt (tối đa 3 gạch đầu dòng: "
                "1. Tình trạng môi trường & năng lượng, 2. An ninh & ra vào, 3. Đề xuất hành động ngay):\n"
                f"- Zone 1 (Lối vào/Phòng họp): occupied={z1['occupied']}, door={z1['door']}, security_armed={z1['security_armed']}, last_employee={z1['last_employee']}\n"
                f"- Zone 2 (Làm việc): temp={z2['temperature']}°C, hum={z2['humidity']}%, ldr={z2['light_level']}, fan={z2['fan']} (auto={z2['auto_fan']}), light={z2['light']} (auto={z2['auto_light']})\n"
                f"- Eco Liên Phòng: enabled={cross_zone_state['eco_mode_enabled']}, saved_events={cross_zone_state['eco_saved_events']}, last_action={cross_zone_state['last_action']}\n"
                f"- Điểm tiện nghi: {analytics['comfort_score']}/100 ({analytics['comfort_label']}), Công suất: {analytics['power_watts']}W, Bất thường: {analytics['anomaly']}\n"
                f"- Cảnh báo đang bật ({len(alarms)}): {[a['message'] for a in alarms[:3]]}\n"
                f"- 3 lượt quẹt thẻ gần nhất: {[(l['name'], l['status']) for l in logs[:3]]}"
            )
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"
            req_body = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
            req = urllib.request.Request(url, data=req_body, headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=10) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                text = body["candidates"][0]["content"]["parts"][0]["text"].strip()
                return {"source": f"Gemini ({GEMINI_MODEL})", "summary": text, "analytics": analytics}
        except Exception as e:
            print(f"⚠️  [AI] Gemini fallback to local analytics: {e}")

    # Local Vietnamese Smart Insight Fallback (always fast & reliable for demos)
    bullets = []
    bullets.append(
        f"• Môi trường & Năng lượng: Nhiệt độ {z2['temperature']:.1f}°C, độ ẩm {z2['humidity']:.0f}% "
        f"(Điểm tiện nghi {analytics['comfort_score']}/100 — {analytics['comfort_label']}). "
        f"Công suất ước tính {analytics['power_watts']}W."
    )
    if analytics["anomaly"]:
        bullets.append(f"• Cảnh báo sớm bất thường: {analytics['anomaly']}. Nên kiểm tra điều hòa hoặc nguồn nhiệt Zone 2.")
    elif alarms:
        bullets.append(f"• Cảnh báo đang kích hoạt ({len(alarms)}): {alarms[0]['message']}.")
    else:
        sec_txt = "đang BẬT" if z1["security_armed"] else "đang TẮT"
        room_txt = "có người" if z1["occupied"] else "trống"
        bullets.append(f"• An ninh & Phòng họp: Phòng họp {room_txt}, chế độ an ninh ngoài giờ {sec_txt}, cửa {('đang mở' if z1['door'] == 'UNLOCKED' else 'đã khóa')}.")

    if not z1["occupied"] and (z2["fan"] or z2["light"]):
        bullets.append("• Đề xuất: Phòng đang trống nhưng thiết bị Zone 2 vẫn bật — hãy bật Eco Liên Phòng hoặc tắt thiết bị để tiết kiệm điện.")
    elif z2["temperature"] > 30.0 and not z2["fan"]:
        bullets.append("• Đề xuất: Nhiệt độ phòng cao (>30°C) mà quạt đang tắt — nên bật Quạt hoặc chuyển sang chế độ Tự động.")
    else:
        bullets.append(f"• Tối ưu: Hệ thống vận hành ổn định (Eco Liên Phòng đã tự tiết kiệm {cross_zone_state['eco_saved_events']} lần).")

    return {"source": "Phân tích thông minh nội bộ", "summary": "\n".join(bullets), "analytics": analytics}


def evaluate_rule_engine(node: str, payload: dict):
    now = time.time()

    # RULE 1: Overheat Hazard (> 35.0°C) + Rapid Thermal Rise Detection
    if node == "zone2_workspace":
        temp = float(payload.get("temperature", 0.0))
        recent_temp_samples.append((now, temp))
        while recent_temp_samples and (now - recent_temp_samples[0][0] > 30):
            recent_temp_samples.pop(0)

        thermal_trend_samples.append((now, temp))
        if len(thermal_trend_samples) > 20:
            thermal_trend_samples.pop(0)

        if len(recent_temp_samples) >= 3:
            delta = recent_temp_samples[-1][1] - recent_temp_samples[0][1]
            if delta >= 3.0 and (now - rule_cooldowns["anomaly"] > 30):
                rule_cooldowns["anomaly"] = now
                trigger_alarm(
                    "WARNING",
                    "AI Thermal Anomaly",
                    f"Phát hiện nhiệt độ tăng đột biến +{delta:.1f}°C trong 30 giây ({temp:.1f}°C)!"
                )

        # Tier 2 Fire Hazard (> 55.0°C): Fail-Safe Unlock Exit Door + Cut Non-Essential Lights + Cooling
        if temp > 55.0 and (now - rule_cooldowns["temp"] > 20):
            rule_cooldowns["temp"] = now
            live_state["zone2"]["fan"] = True
            live_state["zone2"]["auto_fan"] = True
            live_state["zone2"]["light"] = False
            live_state["zone2"]["auto_light"] = False
            live_state["zone2"]["auto_mode"] = False
            live_state["zone1"]["door"] = "UNLOCKED"
            live_state["zone1"]["last_badge"] = "FIRE_EXIT"
            live_state["zone1"]["last_employee"] = "Mở thoát hiểm tự động (>55°C)"
            live_state["zone1"]["last_access"] = "GRANTED"
            db_ts = db_timestamp()
            with get_db() as c:
                c.execute(
                    '''INSERT INTO access_logs (timestamp, badge_id, employee_name, access_status, door_state)
                       VALUES (?, ?, ?, ?, ?)''',
                    (db_ts, "FIRE_EXIT", "Mở thoát hiểm tự động (>55°C)", "GRANTED", "UNLOCKED"),
                )
            mqtt_client.publish(TOPIC_RPC_PUB, json.dumps({"method": "unlockDoor", "params": True}), qos=1, retain=False)
            mqtt_client.publish(TOPIC_RPC_PUB, json.dumps({"method": "setLight", "params": False}), qos=1, retain=True)
            mqtt_client.publish(TOPIC_RPC_PUB, json.dumps({"method": "setAutoFan", "params": True}), qos=1, retain=True)
            trigger_alarm(
                "CRITICAL",
                "FIRE FAIL-SAFE",
                f"NGUY CƠ HỎA HOẠN ({temp:.1f}°C > 55°C)! Tự động mở cửa thoát hiểm Zone 1, ngắt đèn & bật làm mát khẩn cấp."
            )
        # Tier 1 Overheat Hazard (35.0°C - 55.0°C): Force Emergency Fan Cooling
        elif temp > 35.0 and (now - rule_cooldowns["temp"] > 20):
            rule_cooldowns["temp"] = now
            live_state["zone2"]["fan"] = True
            live_state["zone2"]["auto_fan"] = True
            mqtt_client.publish(TOPIC_RPC_PUB, json.dumps({"method": "setAutoFan", "params": True}), qos=1)
            trigger_alarm(
                "CRITICAL",
                "Zone 2 Climate",
                f"High Temperature Hazard ({temp:.1f}°C > 35°C)! Emergency Cooling Engaged."
            )

    # RULE 2, 3 & 4: Zone 1 Unauthorized RFID, After-Hours PIR Intrusion, and Cross-Zone Eco Mode
    elif node == "zone1_entrance":
        if "badge_id" in payload:
            uid = payload.get("badge_id", "UNKNOWN")
            access = payload.get("access", "DENIED")
            if access != "GRANTED":
                trigger_alarm(
                    "SECURITY",
                    "Zone 1 Door Lock",
                    f"Unauthorized RFID Card Swiped! (UID: {uid}) - Door Kept LOCKED."
                )

        occupied = bool(payload.get("occupied", False))
        if occupied and live_state["zone1"]["security_armed"] and (now - rule_cooldowns["pir"] > 15):
            rule_cooldowns["pir"] = now
            trigger_alarm(
                "INTRUSION",
                "Zone 1 Meeting Room",
                "Motion Detected While After-Hours Security Mode is ARMED!"
            )

        evaluate_cross_zone_eco(occupied, now)

# =====================================================================
# 3. MQTT TRANSPORT LAYER
# =====================================================================
def on_connect(client, userdata, flags, rc, properties=None):
    print(f"[MQTT] Connected to {MQTT_BROKER} (rc={rc})")
    client.subscribe(TOPIC_TELEMETRY)

def on_message(client, userdata, msg):
    try:
        payload = json.loads(msg.payload.decode("utf-8"))
        db_ts = db_timestamp()
        now_str = short_time(db_ts)
        node = payload.get("node", "")

        if node == "zone2_workspace":
            live_state["zone2"]["temperature"] = float(payload.get("temperature", 0.0))
            live_state["zone2"]["humidity"] = float(payload.get("humidity", 0.0))
            live_state["zone2"]["light_level"] = int(payload.get("light_level", 0))
            live_state["zone2"]["fan"] = bool(payload.get("fan", False))
            live_state["zone2"]["light"] = bool(payload.get("light", False))
            live_state["zone2"]["auto_fan"] = bool(payload.get("auto_fan", True))
            live_state["zone2"]["auto_light"] = bool(payload.get("auto_light", True))
            live_state["zone2"]["auto_mode"] = (live_state["zone2"]["auto_fan"] and live_state["zone2"]["auto_light"])
            live_state["zone2"]["updated_at"] = now_str

            with get_db() as c:
                c.execute('''INSERT INTO climate_telemetry
                             (timestamp, temperature, humidity, light_level, fan, light, auto_mode)
                             VALUES (?, ?, ?, ?, ?, ?, ?)''',
                          (db_ts, live_state["zone2"]["temperature"], live_state["zone2"]["humidity"],
                           live_state["zone2"]["light_level"], int(live_state["zone2"]["fan"]),
                           int(live_state["zone2"]["light"]), int(live_state["zone2"]["auto_mode"])))

        elif node == "zone1_entrance":
            live_state["zone1"]["updated_at"] = now_str
            if "occupied" in payload:
                live_state["zone1"]["occupied"] = bool(payload["occupied"])
            if "door" in payload and "badge_id" not in payload:
                live_state["zone1"]["door"] = payload["door"]

            if "badge_id" in payload:
                badge = payload.get("badge_id", "UNKNOWN")
                emp_name = EMPLOYEE_DIRECTORY.get(badge, "Unknown Visitor")
                access = payload.get("access", "DENIED")
                door = payload.get("door", "LOCKED")

                live_state["zone1"]["last_badge"] = badge
                live_state["zone1"]["last_employee"] = emp_name
                live_state["zone1"]["last_access"] = access
                live_state["zone1"]["door"] = door

                with get_db() as c:
                    c.execute('''INSERT INTO access_logs (timestamp, badge_id, employee_name, access_status, door_state)
                                 VALUES (?, ?, ?, ?, ?)''', (db_ts, badge, emp_name, access, door))

        evaluate_rule_engine(node, payload)

    except Exception as e:
        print(f"[MQTT Error] {e}")

def configure_mqtt_security(client, use_tls: bool = MQTT_USE_TLS, username: str = MQTT_USERNAME, password: str = MQTT_PASSWORD):
    """Apply optional TLS and username/password credentials (e.g. HiveMQ Cloud)."""
    if username:
        client.username_pw_set(username, password)
    if use_tls:
        client.tls_set(cert_reqs=ssl.CERT_REQUIRED, tls_version=ssl.PROTOCOL_TLS_CLIENT)

mqtt_client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
configure_mqtt_security(mqtt_client)
mqtt_client.on_connect = on_connect
mqtt_client.on_message = on_message
mqtt_client.connect_async(MQTT_BROKER, MQTT_PORT, 60)
mqtt_client.loop_start()

# =====================================================================
# 4. REST API ENDPOINTS (Powers Web, Desktop & Mobile Apps)
# =====================================================================
class RpcCommand(BaseModel):
    method: str
    params: bool


class AiChatRequest(BaseModel):
    message: str
    history: list[dict] = []


def execute_rpc_action(method: str, params: bool) -> dict:
    """Shared RPC executor used by both /api/rpc and AI Copilot action execution."""
    if method == "clearAlarms":
        with get_db() as c:
            c.execute("UPDATE system_alarms SET active = 0")
        return {"status": "cleared"}

    if method == "setSecurityArmed":
        live_state["zone1"]["security_armed"] = params
        return {"status": "security_mode_updated", "armed": params}

    if method == "setEcoMode":
        cross_zone_state["eco_mode_enabled"] = params
        if not params:
            cross_zone_state["eco_triggered"] = False
            cross_zone_state["vacant_since"] = None
        return {"status": "eco_mode_updated", "enabled": params}

    if method == "unlockDoor":
        db_ts = db_timestamp()
        now_str = short_time(db_ts)
        live_state["zone1"]["door"] = "UNLOCKED"
        live_state["zone1"]["last_badge"] = "REMOTE"
        live_state["zone1"]["last_employee"] = EMPLOYEE_DIRECTORY["REMOTE"]
        live_state["zone1"]["last_access"] = "GRANTED"
        live_state["zone1"]["updated_at"] = now_str
        with get_db() as c:
            c.execute(
                '''INSERT INTO access_logs (timestamp, badge_id, employee_name, access_status, door_state)
                   VALUES (?, ?, ?, ?, ?)''',
                (db_ts, "REMOTE", EMPLOYEE_DIRECTORY["REMOTE"], "GRANTED", "UNLOCKED"),
            )
        payload = json.dumps({"method": "unlockDoor", "params": True})
        # retain=False so ESP32 does not re-unlock on reconnect!
        mqtt_client.publish(TOPIC_RPC_PUB, payload, qos=1, retain=False)
        return {"status": "door_unlock_sent", "command": {"method": method, "params": params}}

    if method == "lockDoor":
        db_ts = db_timestamp()
        now_str = short_time(db_ts)
        live_state["zone1"]["door"] = "LOCKED"
        live_state["zone1"]["last_badge"] = "REMOTE_LOCK"
        live_state["zone1"]["last_employee"] = "Khóa cửa từ xa (Admin/App)"
        live_state["zone1"]["last_access"] = "GRANTED"
        live_state["zone1"]["updated_at"] = now_str
        with get_db() as c:
            c.execute(
                '''INSERT INTO access_logs (timestamp, badge_id, employee_name, access_status, door_state)
                   VALUES (?, ?, ?, ?, ?)''',
                (db_ts, "REMOTE_LOCK", "Khóa cửa từ xa (Admin/App)", "GRANTED", "LOCKED"),
            )
        payload = json.dumps({"method": "lockDoor", "params": True})
        mqtt_client.publish(TOPIC_RPC_PUB, payload, qos=1, retain=False)
        return {"status": "door_lock_sent", "command": {"method": method, "params": params}}

    if method == "setFan":
        live_state["zone2"]["auto_fan"] = False
        live_state["zone2"]["fan"] = params
    elif method == "setLight":
        live_state["zone2"]["auto_light"] = False
        live_state["zone2"]["light"] = params
    elif method == "setAutoFan":
        live_state["zone2"]["auto_fan"] = params
    elif method == "setAutoLight":
        live_state["zone2"]["auto_light"] = params
    elif method == "setAutoMode":
        live_state["zone2"]["auto_fan"] = params
        live_state["zone2"]["auto_light"] = params

    live_state["zone2"]["auto_mode"] = (live_state["zone2"]["auto_fan"] and live_state["zone2"]["auto_light"])
    live_state["zone2"]["updated_at"] = now_local().strftime("%H:%M:%S")
    payload = json.dumps({"method": method, "params": params})
    mqtt_client.publish(TOPIC_RPC_PUB, payload, qos=1, retain=True)
    return {"status": "sent", "command": {"method": method, "params": params}}

@app.get("/api/telemetry/latest")
def get_latest_telemetry():
    with get_db() as c:
        c.execute("SELECT timestamp, temperature, humidity, light_level FROM climate_telemetry ORDER BY id DESC LIMIT 15")
        # "time" stays HH:MM:SS for existing clients; "timestamp" carries the full date
        history = [{"time": short_time(r[0]), "timestamp": r[0], "temp": r[1], "hum": r[2], "ldr": r[3]} for r in reversed(c.fetchall())]

        c.execute("SELECT timestamp, badge_id, employee_name, access_status, door_state FROM access_logs ORDER BY id DESC LIMIT 8")
        logs = [{"time": short_time(r[0]), "timestamp": r[0], "badge": r[1], "name": r[2], "status": r[3], "door": r[4]} for r in c.fetchall()]

        c.execute("SELECT id, timestamp, severity, source_node, message FROM system_alarms WHERE active = 1 ORDER BY id DESC LIMIT 5")
        alarms = [{"id": r[0], "time": short_time(r[1]), "timestamp": r[1], "severity": r[2], "source": r[3], "message": r[4]} for r in c.fetchall()]

    return {
        "live": live_state,
        "cross_zone": {
            "eco_mode_enabled": cross_zone_state["eco_mode_enabled"],
            "vacant_timeout_seconds": cross_zone_state["vacant_timeout_seconds"],
            "eco_triggered": cross_zone_state["eco_triggered"],
            "eco_saved_events": cross_zone_state["eco_saved_events"],
            "last_action": cross_zone_state["last_action"],
        },
        "analytics": compute_smart_analytics(),
        "history": history,
        "access_logs": logs,
        "alarms": alarms
    }

@app.post("/api/ai/insights")
def get_ai_insights():
    """On-demand AI operational summary (Gemini API or local statistical fallback)."""
    with get_db() as c:
        c.execute("SELECT timestamp, temperature, humidity, light_level FROM climate_telemetry ORDER BY id DESC LIMIT 15")
        history = [{"time": short_time(r[0]), "temp": r[1], "hum": r[2], "ldr": r[3]} for r in reversed(c.fetchall())]
        c.execute("SELECT timestamp, badge_id, employee_name, access_status, door_state FROM access_logs ORDER BY id DESC LIMIT 8")
        logs = [{"time": short_time(r[0]), "badge": r[1], "name": r[2], "status": r[3], "door": r[4]} for r in c.fetchall()]
        c.execute("SELECT id, timestamp, severity, source_node, message FROM system_alarms WHERE active = 1 ORDER BY id DESC LIMIT 5")
        alarms = [{"id": r[0], "time": short_time(r[1]), "severity": r[2], "source": r[3], "message": r[4]} for r in c.fetchall()]
    return generate_ai_insights(history, logs, alarms)


@app.post("/api/ai/chat")
def ai_copilot_chat(req: AiChatRequest, x_api_key: str = Header(default="")):
    """Vietnamese AI Copilot Chat that can answer queries AND execute real IoT RPC actions."""
    msg = (req.message or "").strip()
    if not msg:
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    with get_db() as c:
        c.execute("SELECT timestamp, badge_id, employee_name, access_status, door_state FROM access_logs ORDER BY id DESC LIMIT 10")
        logs = [{"time": short_time(r[0]), "badge": r[1], "name": r[2], "status": r[3], "door": r[4]} for r in c.fetchall()]
        c.execute("SELECT id, timestamp, severity, source_node, message FROM system_alarms WHERE active = 1 ORDER BY id DESC LIMIT 5")
        alarms = [{"id": r[0], "time": short_time(r[1]), "severity": r[2], "source": r[3], "message": r[4]} for r in c.fetchall()]

    analytics = compute_smart_analytics()
    result = handle_ai_chat(
        message=msg,
        live_state=live_state,
        cross_zone=cross_zone_state,
        analytics=analytics,
        logs=logs,
        alarms=alarms,
        history=req.history,
        gemini_api_key=GEMINI_API_KEY,
        gemini_model=GEMINI_MODEL,
        deepseek_api_key=DEEPSEEK_API_KEY,
        deepseek_model=DEEPSEEK_MODEL,
    )

    actions = result.get("actions") or []
    executed_labels = []
    if actions:
        if API_KEY and not hmac.compare_digest(x_api_key, API_KEY):
            raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key for AI device control")
        for act in actions:
            execute_rpc_action(act["method"], bool(act["params"]))
            executed_labels.append(describe_action(act["method"], bool(act["params"])))

    return {
        "source": result["source"],
        "reply": result["reply"],
        "executed_actions": executed_labels,
        "analytics": compute_smart_analytics(),
    }


@app.post("/api/ai/report")
def ai_shift_report():
    """Automated quantitative shift operations report from DB history."""
    with get_db() as c:
        c.execute("SELECT temperature, humidity, light_level FROM climate_telemetry ORDER BY id DESC LIMIT 200")
        telemetry_rows = c.fetchall()
        c.execute("SELECT timestamp, employee_name, access_status, door_state FROM access_logs ORDER BY id DESC LIMIT 100")
        access_rows = c.fetchall()
        c.execute("SELECT timestamp, severity, source_node, active FROM system_alarms ORDER BY id DESC LIMIT 50")
        alarm_rows = c.fetchall()

    return generate_shift_report(
        live_state=live_state,
        cross_zone=cross_zone_state,
        analytics=compute_smart_analytics(),
        telemetry_rows=telemetry_rows,
        access_rows=access_rows,
        alarm_rows=alarm_rows,
        server_time=db_timestamp(),
        gemini_api_key=GEMINI_API_KEY,
        gemini_model=GEMINI_MODEL,
        deepseek_api_key=DEEPSEEK_API_KEY,
        deepseek_model=DEEPSEEK_MODEL,
    )


@app.post("/api/rpc", dependencies=[Depends(require_api_key)])
def send_rpc_command(cmd: RpcCommand):
    return execute_rpc_action(cmd.method, cmd.params)

@app.post("/api/alarms/clear", dependencies=[Depends(require_api_key)])
def clear_all_alarms():
    with get_db() as c:
        c.execute("UPDATE system_alarms SET active = 0")
    return {"status": "cleared"}

@app.get("/api/health")
def health_check():
    """Liveness probe for Render / uptime monitors (ThingsBoard actuator health equivalent)."""
    db_ok = True
    try:
        with get_db() as c:
            c.execute("SELECT 1").fetchall()
    except Exception:
        db_ok = False
    return {
        "status": "ok" if db_ok else "degraded",
        "database": ("postgres" if USE_POSTGRES else "sqlite") + ("" if db_ok else " (unreachable)"),
        "mqtt_connected": mqtt_client.is_connected(),
        "mqtt_broker": MQTT_BROKER,
        "mqtt_tls": MQTT_USE_TLS,
        "mqtt_auth": bool(MQTT_USERNAME),
        "api_key_enabled": bool(API_KEY),
        "telegram_enabled": bool(TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID),
        "fcm_ready": FCM_READY,
        "deepseek_ai_enabled": bool(DEEPSEEK_API_KEY),
        "gemini_ai_enabled": bool(GEMINI_API_KEY),
        "eco_mode_enabled": cross_zone_state["eco_mode_enabled"],
        "uptime_seconds": int(time.time() - STARTED_AT),
        "server_time": now_local().isoformat(timespec="seconds"),
    }

@app.get("/api/export/csv", response_class=PlainTextResponse)
def export_attendance_csv():
    with get_db() as c:
        rows = c.execute("SELECT id, timestamp, badge_id, employee_name, access_status, door_state FROM access_logs ORDER BY id DESC").fetchall()

    csv_lines = ["Log_ID,Timestamp,RFID_UID,Employee_Name,Access_Status,Door_Lock_State"]
    for r in rows:
        csv_lines.append(f"{r[0]},{r[1]},{r[2]},\"{r[3]}\",{r[4]},{r[5]}")
    return PlainTextResponse(
        content="\n".join(csv_lines),
        headers={"Content-Disposition": "attachment; filename=smart_office_attendance.csv"}
    )

# =====================================================================
# 5. BUILT-IN WEB & MOBILE DASHBOARDS
# =====================================================================
@app.get("/", response_class=HTMLResponse)
def serve_dashboard():
    return """<!DOCTYPE html>
<html lang="vi">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta name="color-scheme" content="light dark">
    <script>
        try {
            const saved = localStorage.getItem("color-scheme");
            if (saved === "light" || saved === "dark") {
                document.querySelector('meta[name="color-scheme"]').content = saved;
            }
        } catch (e) {}
    </script>
    <title>Văn phòng Thông minh — Mini-ThingsBoard</title>
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <style>
        :root {
            color-scheme: light dark;
            --font-display: "SF Pro Display", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            --font-text: "SF Pro Text", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            --font-mono: ui-monospace, "SF Mono", Menlo, Consolas, monospace;

            --bg: light-dark(#FFFFFF, #090F16);
            --surface: light-dark(#F5F5F7, #181D24);
            --surface-raised: light-dark(#EBEBED, #242930);
            --nav-bg: light-dark(rgba(255, 255, 255, 0.86), rgba(9, 15, 22, 0.86));
            --ink: light-dark(#000000, #F5F9FE);
            --body: light-dark(#1D1D1F, #E5EAF0);
            --muted: light-dark(#6E6E73, #9BA0A6);
            --faint: light-dark(#86868B, #6E757D);
            --hairline: light-dark(#D2D2D7, #30353B);
            --primary: light-dark(#0071E3, #007BF7);
            --on-primary: #FFFFFF;
            --accent-warm: light-dark(#B64400, #FF8A4C);
            --status-ok: light-dark(#1E7E34, #34C759);
            --status-danger: light-dark(#C92A2A, #FF5C5C);
            --alarm-bg: light-dark(#FFF2F0, #2A1618);
            --alarm-border: light-dark(#F2B8B5, #6E2B30);
            --badge-ok-bg: light-dark(#E8F5E9, #132A1B);
            --badge-danger-bg: light-dark(#FDECEC, #2F1517);

            --radius-xs: 8px;
            --radius-sm: 12px;
            --radius-md: 20px;
            --radius-pill: 9999px;
        }

        :root:has(> head > meta[name="color-scheme"][content="dark"]) { color-scheme: dark; }
        :root:has(> head > meta[name="color-scheme"][content="light"]) { color-scheme: light; }

        *, *::before, *::after { box-sizing: border-box; }

        body {
            margin: 0;
            background: var(--bg);
            color: var(--body);
            font-family: var(--font-text);
            font-size: 14px;
            line-height: 1.35;
            letter-spacing: -0.015em;
            -webkit-font-smoothing: antialiased;
        }

        a { color: var(--primary); text-decoration: none; }
        a:hover { text-decoration: underline; }
        button:focus-visible, a:focus-visible, [tabindex]:focus-visible {
            outline: 2px solid var(--primary);
            outline-offset: 2px;
        }

        /* Sticky 44px Apple Navigation */
        .top-nav {
            position: sticky;
            top: 0;
            z-index: 30;
            height: 44px;
            background: var(--nav-bg);
            backdrop-filter: saturate(180%) blur(20px);
            -webkit-backdrop-filter: saturate(180%) blur(20px);
            border-bottom: 1px solid var(--hairline);
        }

        .nav-inner {
            max-width: 1360px;
            height: 100%;
            margin: 0 auto;
            padding: 0 16px;
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 12px;
        }

        .brand {
            display: flex;
            align-items: center;
            gap: 8px;
            font-family: var(--font-display);
            font-size: 15px;
            font-weight: 600;
            color: var(--ink);
            white-space: nowrap;
        }

        .brand-sub {
            font-size: 12px;
            font-weight: 400;
            color: var(--muted);
        }

        .live-dot {
            width: 8px;
            height: 8px;
            border-radius: 50%;
            background: var(--status-ok);
            flex-shrink: 0;
        }

        .nav-actions {
            display: flex;
            align-items: center;
            gap: 8px;
        }

        .sync-label {
            font-size: 11px;
            color: var(--muted);
            font-family: var(--font-mono);
            white-space: nowrap;
        }

        /* Buttons */
        .btn-pill {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            border-radius: var(--radius-pill);
            font-family: var(--font-text);
            font-size: 12px;
            font-weight: 600;
            padding: 5px 12px;
            min-height: 28px;
            border: 1px solid transparent;
            cursor: pointer;
            transition: opacity 0.15s ease;
            white-space: nowrap;
            text-decoration: none;
        }
        .btn-pill:hover { opacity: 0.86; text-decoration: none; }
        .btn-primary { background: var(--primary); color: var(--on-primary); }
        .btn-outline { background: transparent; color: var(--primary); border-color: var(--primary); }
        .btn-subtle { background: var(--surface); color: var(--ink); border-color: var(--hairline); }
        .btn-danger { background: var(--status-danger); color: #FFFFFF; }

        .theme-label-light { display: none; }
        .theme-label-dark { display: inline; }
        @media (prefers-color-scheme: dark) {
            :root:not(:has(> head > meta[name="color-scheme"][content="light"])) .theme-label-light { display: inline; }
            :root:not(:has(> head > meta[name="color-scheme"][content="light"])) .theme-label-dark { display: none; }
        }
        :root:has(> head > meta[name="color-scheme"][content="dark"]) .theme-label-light { display: inline; }
        :root:has(> head > meta[name="color-scheme"][content="dark"]) .theme-label-dark { display: none; }

        /* Single-Frame Two-Zone Dashboard Container */
        .container {
            max-width: 1360px;
            margin: 0 auto;
            padding: 14px 16px 20px;
        }

        /* Compact Alarm Strip */
        .alarm-banner {
            display: none;
            background: var(--alarm-bg);
            border: 1px solid var(--alarm-border);
            border-radius: var(--radius-sm);
            padding: 10px 14px;
            margin-bottom: 12px;
        }
        .alarm-banner.is-visible { display: block; }
        .alarm-header {
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            justify-content: space-between;
            gap: 8px;
            margin-bottom: 4px;
        }
        .alarm-title {
            font-family: var(--font-display);
            font-size: 14px;
            font-weight: 600;
            color: var(--status-danger);
            margin: 0;
        }
        .alarm-list {
            display: flex;
            flex-direction: column;
            gap: 3px;
            font-size: 12px;
            font-family: var(--font-mono);
            color: var(--body);
        }

        /* Smart Strip: Cross-Zone Eco + Hybrid AI */
        .smart-strip {
            background: var(--surface);
            border: 1px solid var(--hairline);
            border-radius: var(--radius-md);
            padding: 10px 14px;
            margin-bottom: 12px;
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            justify-content: space-between;
            gap: 10px;
        }
        .smart-metrics {
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            gap: 10px;
            font-size: 12px;
        }
        .smart-pill {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            background: var(--bg);
            border: 1px solid var(--hairline);
            border-radius: var(--radius-pill);
            padding: 4px 10px;
            color: var(--body);
            font-weight: 500;
        }
        .smart-pill strong { color: var(--ink); font-weight: 600; }
        .smart-actions {
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            gap: 8px;
        }
        .ai-drawer {
            display: none;
            background: var(--surface);
            border: 1px solid var(--hairline);
            border-radius: var(--radius-sm);
            padding: 12px 14px;
            margin-bottom: 12px;
        }
        .ai-drawer.is-visible { display: block; }
        .ai-drawer-head {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 8px;
            margin-bottom: 6px;
        }
        .ai-source {
            font-size: 11px;
            font-weight: 600;
            color: var(--primary);
        }
        .ai-body {
            margin: 0;
            font-size: 12.5px;
            line-height: 1.5;
            white-space: pre-line;
            color: var(--body);
        }
        .ai-chat-row {
            display: flex;
            gap: 8px;
            margin-top: 8px;
        }
        .ai-input {
            flex: 1;
            min-height: 34px;
            border-radius: var(--radius-pill);
            border: 1px solid var(--hairline);
            background: var(--bg);
            color: var(--ink);
            font-family: var(--font-text);
            font-size: 12.5px;
            padding: 0 14px;
        }
        .ai-input:focus {
            outline: 2px solid var(--primary);
            outline-offset: 1px;
        }
        .ai-chips {
            display: flex;
            flex-wrap: wrap;
            gap: 6px;
            margin-top: 8px;
        }
        .ai-chip {
            border-radius: var(--radius-pill);
            border: 1px solid var(--hairline);
            background: var(--bg);
            color: var(--body);
            font-family: var(--font-text);
            font-size: 11px;
            font-weight: 500;
            padding: 3px 10px;
            cursor: pointer;
        }
        .ai-chip:hover { border-color: var(--primary); color: var(--primary); }
        .ai-actions-list {
            display: flex;
            flex-wrap: wrap;
            gap: 6px;
            margin-top: 8px;
        }
        .ai-action-badge {
            font-size: 11px;
            font-weight: 600;
            background: var(--badge-ok-bg);
            color: var(--status-ok);
            border-radius: var(--radius-pill);
            padding: 2px 9px;
        }
        .ai-thread {
            display: flex;
            flex-direction: column;
            gap: 8px;
            max-height: 240px;
            overflow-y: auto;
            margin-top: 10px;
            padding: 8px;
            border-radius: var(--radius-sm);
            border: 1px solid var(--hairline);
            background: var(--bg);
        }
        .ai-bubble {
            max-width: 86%;
            padding: 8px 12px;
            border-radius: 14px;
            font-size: 12.5px;
            line-height: 1.45;
            white-space: pre-line;
        }
        .ai-bubble.user {
            align-self: flex-end;
            background: var(--primary);
            color: var(--on-primary);
            border-bottom-right-radius: 4px;
        }
        .ai-bubble.bot {
            align-self: flex-start;
            background: var(--surface);
            color: var(--body);
            border: 1px solid var(--hairline);
            border-bottom-left-radius: 4px;
        }
        .ai-bubble-meta {
            font-size: 10px;
            opacity: 0.78;
            margin-bottom: 3px;
            font-weight: 600;
        }

        /* 2-Zone Side-by-Side Workspace */
        .zones-grid {
            display: grid;
            grid-template-columns: minmax(0, 1fr) minmax(0, 1.15fr);
            gap: 14px;
            align-items: start;
        }

        .zone-frame {
            background: var(--surface);
            border: 1px solid var(--hairline);
            border-radius: var(--radius-md);
            padding: 14px;
            display: flex;
            flex-direction: column;
            gap: 10px;
        }

        .zone-head {
            display: flex;
            align-items: flex-start;
            justify-content: space-between;
            gap: 10px;
            padding-bottom: 10px;
            border-bottom: 1px solid var(--hairline);
        }

        .zone-eyebrow {
            font-size: 10px;
            font-weight: 600;
            color: var(--primary);
            text-transform: uppercase;
            letter-spacing: 0.04em;
            margin: 0 0 2px;
        }

        .zone-title {
            font-family: var(--font-display);
            font-size: 19px;
            font-weight: 600;
            line-height: 1.15;
            color: var(--ink);
            margin: 0 0 6px;
        }

        .module-chips {
            display: flex;
            flex-wrap: wrap;
            gap: 4px;
        }

        .module-chip {
            font-size: 10.5px;
            font-weight: 500;
            color: var(--muted);
            background: var(--bg);
            border: 1px solid var(--hairline);
            border-radius: var(--radius-pill);
            padding: 2px 8px;
        }

        .zone-sync {
            font-size: 11px;
            color: var(--muted);
            font-family: var(--font-mono);
            white-space: nowrap;
        }

        /* Inner Compact Cards */
        .grid-3 {
            display: grid;
            grid-template-columns: repeat(3, minmax(0, 1fr));
            gap: 10px;
        }

        .grid-2 {
            display: grid;
            grid-template-columns: repeat(2, minmax(0, 1fr));
            gap: 10px;
        }

        .card {
            background: var(--bg);
            border: 1px solid var(--hairline);
            border-radius: var(--radius-sm);
            padding: 12px 13px;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            gap: 6px;
        }

        .card-inline {
            flex-direction: row;
            align-items: center;
            justify-content: space-between;
            gap: 12px;
        }

        .card-label {
            font-size: 10.5px;
            font-weight: 600;
            color: var(--muted);
            text-transform: uppercase;
            letter-spacing: 0.02em;
            margin: 0;
        }

        .card-module {
            font-size: 11px;
            color: var(--faint);
            margin: 1px 0 0;
        }

        .metric-value {
            font-family: var(--font-display);
            font-size: 24px;
            font-weight: 600;
            line-height: 1.1;
            letter-spacing: -0.02em;
            color: var(--ink);
            margin: 2px 0 0;
        }

        .metric-value--sm { font-size: 18px; }
        .metric-value.is-warm { color: var(--accent-warm); }
        .metric-value.is-blue { color: var(--primary); }
        .metric-value.is-ok { color: var(--status-ok); }
        .metric-value.is-danger { color: var(--status-danger); }

        .card-footnote {
            font-size: 11px;
            color: var(--muted);
            margin: 0;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }

        .status-row {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 6px;
        }

        .mode-tag {
            font-size: 10px;
            font-weight: 600;
            color: var(--muted);
            background: var(--surface);
            border: 1px solid var(--hairline);
            border-radius: var(--radius-pill);
            padding: 2px 7px;
            white-space: nowrap;
        }

        /* Compact Segmented Pill Controls */
        .segmented {
            display: inline-flex;
            width: 100%;
            background: var(--surface);
            border: 1px solid var(--hairline);
            border-radius: var(--radius-pill);
            padding: 2px;
            gap: 2px;
        }

        .segmented--auto {
            width: auto;
            min-width: 168px;
        }

        .seg-btn {
            flex: 1;
            min-height: 30px;
            padding: 0 10px;
            border: none;
            border-radius: var(--radius-pill);
            background: transparent;
            color: var(--body);
            font-family: var(--font-text);
            font-size: 12px;
            font-weight: 600;
            cursor: pointer;
            transition: background-color 0.15s ease, color 0.15s ease;
            white-space: nowrap;
        }

        .seg-btn:hover { background: var(--surface-raised); }
        .seg-btn.is-active { background: var(--primary); color: var(--on-primary); }
        .seg-btn.is-active-danger { background: var(--status-danger); color: #FFFFFF; }

        /* Compact Sub-panels (Table & Chart) */
        .subpanel {
            background: var(--bg);
            border: 1px solid var(--hairline);
            border-radius: var(--radius-sm);
            padding: 12px 13px;
        }

        .subpanel-head {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 8px;
            margin-bottom: 8px;
        }

        .subpanel-title {
            font-family: var(--font-display);
            font-size: 14px;
            font-weight: 600;
            color: var(--ink);
            margin: 0;
        }

        .chart-box {
            position: relative;
            height: 215px;
            width: 100%;
        }

        /* Responsive Accessible Table */
        .table-wrapper {
            overflow: auto;
            max-inline-size: 100%;
            max-block-size: 270px;
            container-type: inline-size;
            border-radius: var(--radius-xs);
            border: 1px solid var(--hairline);
        }

        table {
            width: 100%;
            border-collapse: separate;
            border-spacing: 0;
            font-size: 12.5px;
            text-align: left;
            --label-1: "Giờ";
            --label-2: "UID";
            --label-3: "Nhân viên";
            --label-4: "Trạng thái";
            --label-5: "Cửa";
        }

        caption {
            position: absolute;
            width: 1px;
            height: 1px;
            padding: 0;
            margin: -1px;
            overflow: hidden;
            clip: rect(0, 0, 0, 0);
            border: 0;
        }

        thead {
            position: sticky;
            inset-block-start: 0;
            z-index: 1;
            background: var(--surface);
        }

        thead th {
            padding: 7px 9px;
            font-size: 10px;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.03em;
            color: var(--muted);
            border-bottom: 1px solid var(--hairline);
            white-space: nowrap;
        }

        tbody th, tbody td {
            padding: 7px 9px;
            border-bottom: 1px solid var(--hairline);
            color: var(--body);
            vertical-align: middle;
        }

        tbody tr:last-child th, tbody tr:last-child td { border-bottom: none; }

        tbody th {
            font-family: var(--font-mono);
            font-size: 11px;
            font-weight: 500;
            color: var(--muted);
            white-space: nowrap;
        }

        .uid-cell {
            font-family: var(--font-mono);
            font-size: 11.5px;
            color: var(--primary);
        }

        .status-badge {
            display: inline-block;
            font-size: 10.5px;
            font-weight: 600;
            padding: 2px 7px;
            border-radius: var(--radius-pill);
            white-space: nowrap;
        }
        .status-badge.is-granted { background: var(--badge-ok-bg); color: var(--status-ok); }
        .status-badge.is-denied { background: var(--badge-danger-bg); color: var(--status-danger); }

        .empty-row {
            color: var(--muted);
            font-size: 12px;
            text-align: center;
            padding: 18px 10px;
        }

        @container (width < 420px) {
            table, thead, tbody, tr, th, td { display: block; }
            thead { display: none; }
            tbody tr { padding: 8px 10px; border-bottom: 1px solid var(--hairline); }
            tbody th, tbody td { padding: 2px 0; border-bottom: none; }
            tbody th::before { content: var(--label-1) ": "; color: var(--faint); font-family: var(--font-text); }
            tbody td:nth-child(2)::before { content: var(--label-2) ": "; color: var(--faint); }
            tbody td:nth-child(3)::before { content: var(--label-3) ": "; color: var(--faint); }
            tbody td:nth-child(4)::before { content: var(--label-4) ": "; color: var(--faint); }
            tbody td:nth-child(5)::before { content: var(--label-5) ": "; color: var(--faint); }
            tbody td[colspan]::before { content: none; }
        }

        .page-footer {
            margin-top: 12px;
            display: flex;
            flex-wrap: wrap;
            justify-content: space-between;
            gap: 8px;
            font-size: 11px;
            color: var(--muted);
        }

        @media (max-width: 1020px) {
            .zones-grid { grid-template-columns: 1fr; }
            .brand-sub { display: none; }
        }
        @media (max-width: 600px) {
            .grid-3, .grid-2 { grid-template-columns: 1fr; }
            .card-inline { flex-direction: column; align-items: stretch; }
            .segmented--auto { width: 100%; }
        }
    </style>
</head>
<body>
    <header class="top-nav">
        <div class="nav-inner">
            <div class="brand">
                <span class="live-dot" aria-hidden="true"></span>
                <span>Smart Office</span>
                <span class="brand-sub">· Trung tâm Điều khiển Mini-ThingsBoard</span>
            </div>
            <div class="nav-actions">
                <span id="z2-time" class="sync-label">Đồng bộ: --</span>
                <a href="/mobile" class="btn-pill btn-subtle">Mobile UI</a>
                <button type="button" class="btn-pill btn-subtle" onclick="toggleTheme()" aria-label="Chuyển đổi giao diện Sáng hoặc Tối">
                    <span class="theme-label-dark">Chế độ tối</span>
                    <span class="theme-label-light">Chế độ sáng</span>
                </button>
                <a href="/api/export/csv" class="btn-pill btn-primary">Xuất CSV</a>
            </div>
        </div>
    </header>

    <main class="container">
        <section id="alarm-banner" class="alarm-banner" role="alert" aria-live="assertive">
            <div class="alarm-header">
                <h2 class="alarm-title">Cảnh báo Hệ thống Đang kích hoạt</h2>
                <button type="button" onclick="clearAlarms()" class="btn-pill btn-danger">Xác nhận &amp; Xóa cảnh báo</button>
            </div>
            <div id="alarm-list" class="alarm-list"></div>
        </section>

        <section class="smart-strip" aria-label="Tự động liên phòng và Trợ lý AI">
            <div class="smart-metrics">
                <span class="smart-pill">Tiện nghi: <strong id="ai-comfort">--/100</strong></span>
                <span class="smart-pill">Dự báo 5p: <strong id="ai-forecast">--</strong></span>
                <span class="smart-pill">Công suất: <strong id="ai-power">-- W</strong></span>
                <span class="smart-pill">Eco (Z1→Z2): <strong id="eco-status">Bật</strong></span>
                <span id="eco-last" class="card-footnote" style="max-width:260px">Sẵn sàng tự tắt khi phòng trống 30s</span>
            </div>
            <div class="smart-actions">
                <button type="button" id="btn-eco-toggle" onclick="toggleEcoMode()" class="btn-pill btn-subtle">Tắt Eco</button>
                <button type="button" id="btn-ai-report" onclick="runShiftReport()" class="btn-pill btn-outline">Báo cáo ca</button>
                <button type="button" id="btn-ai-run" onclick="toggleAiCopilot()" class="btn-pill btn-primary">AI Copilot</button>
            </div>
        </section>

        <section id="ai-drawer" class="ai-drawer" aria-live="polite">
            <div class="ai-drawer-head">
                <span id="ai-source" class="ai-source">AI Copilot Smart Office — Ra lệnh &amp; Hỏi đáp tiếng Việt</span>
                <div style="display:flex;gap:6px">
                    <button type="button" id="btn-ai-copy" onclick="copyAiText()" class="btn-pill btn-subtle" style="display:none;min-height:24px;padding:2px 10px">Sao chép báo cáo</button>
                    <button type="button" onclick="clearAiHistory()" class="btn-pill btn-subtle" style="min-height:24px;padding:2px 10px">Xóa lịch sử</button>
                    <button type="button" onclick="document.getElementById('ai-drawer').classList.remove('is-visible')" class="btn-pill btn-subtle" style="min-height:24px;padding:2px 10px">Đóng</button>
                </div>
            </div>
            <div id="ai-thread" class="ai-thread">
                <div class="ai-bubble bot">
                    <div class="ai-bubble-meta">AI Copilot</div>
                    Xin chào! Bạn hãy gõ câu hỏi hoặc bấm nhanh một lệnh bên dưới — mọi lượt hỏi đáp và hành động đã thực thi sẽ được lưu theo dòng thời gian tại đây.
                </div>
            </div>
            <div class="ai-chips">
                <button type="button" class="ai-chip" onclick="sendAiChat('Chuẩn bị phòng họp')">Chuẩn bị phòng họp</button>
                <button type="button" class="ai-chip" onclick="sendAiChat('Có khách đến, mở cửa giúp tôi')">Mở cửa đón khách</button>
                <button type="button" class="ai-chip" onclick="sendAiChat('Rời văn phòng, tiết kiệm điện')">Rời phòng · Tiết kiệm điện</button>
                <button type="button" class="ai-chip" onclick="sendAiChat('Hôm nay ai đã vào văn phòng?')">Hôm nay ai đã vào?</button>
                <button type="button" class="ai-chip" onclick="sendAiChat('Dự báo nhiệt độ hiện tại thế nào?')">Dự báo nhiệt độ</button>
            </div>
            <form class="ai-chat-row" onsubmit="event.preventDefault(); sendAiChat();">
                <input id="ai-input" class="ai-input" type="text" placeholder="Nhập lệnh tiếng Việt: vd. 'Chuẩn bị phòng họp', 'Bật quạt và tắt đèn', 'Hôm nay ai đã vào?'..." autocomplete="off">
                <button type="submit" id="btn-ai-send" class="btn-pill btn-primary">Gửi lệnh</button>
            </form>
        </section>

        <div class="zones-grid">
            <!-- ZONE 1 (LEFT) -->
            <section id="zone-1" class="zone-frame">
                <div class="zone-head">
                    <div>
                        <p class="zone-eyebrow">Zone 1 · ESP32-S3 Wokwi</p>
                        <h1 class="zone-title">Lối vào &amp; Phòng họp</h1>
                        <div class="module-chips">
                            <span class="module-chip">RFID MFRC522</span>
                            <span class="module-chip">Servo Khóa cửa</span>
                            <span class="module-chip">PIR Chuyển động</span>
                            <span class="module-chip">OLED SSD1306</span>
                            <span class="module-chip">Buzzer</span>
                        </div>
                    </div>
                    <span id="z1-time" class="zone-sync">--</span>
                </div>

                <div class="grid-2">
                    <article class="card">
                        <div>
                            <p class="card-label">Phòng họp (PIR)</p>
                            <p class="card-module">PIR Motion · GPIO 1</p>
                        </div>
                        <p id="val-pir" class="metric-value metric-value--sm is-ok">Phòng trống</p>
                    </article>

                    <article class="card">
                        <div class="status-row">
                            <div>
                                <p class="card-label">Cửa ra vào (RFID · Servo)</p>
                                <p class="card-module">MFRC522 · OLED · Servo</p>
                            </div>
                            <div class="segmented segmented--auto" role="group" aria-label="Điều khiển khóa cửa">
                                <button type="button" id="btn-door-unlock" class="seg-btn" style="padding:3px 9px;font-size:11px" onclick="sendRpc('unlockDoor', true)">Mở cửa</button>
                                <button type="button" id="btn-door-lock" class="seg-btn is-active" style="padding:3px 9px;font-size:11px" onclick="sendRpc('lockDoor', true)">Khóa cửa</button>
                            </div>
                        </div>
                        <p id="val-door" class="metric-value metric-value--sm">Đã khóa</p>
                        <p id="val-last-emp" class="card-footnote">Gần nhất: Chưa có</p>
                    </article>
                </div>

                <article class="card card-inline">
                    <div>
                        <p class="card-label">An ninh ngoài giờ (PIR + Buzzer)</p>
                        <p id="status-sec" class="metric-value metric-value--sm">Đang tắt</p>
                    </div>
                    <div class="segmented segmented--auto" role="group" aria-label="Chế độ an ninh ngoài giờ">
                        <button type="button" id="btn-sec-arm" class="seg-btn" onclick="sendRpc('setSecurityArmed', true)">Bật báo động</button>
                        <button type="button" id="btn-sec-disarm" class="seg-btn is-active" onclick="sendRpc('setSecurityArmed', false)">Tắt</button>
                    </div>
                </article>

                <div id="rfid-logs" class="subpanel">
                    <div class="subpanel-head">
                        <h2 class="subpanel-title">Nhật ký quẹt thẻ RFID</h2>
                        <a href="/api/export/csv" style="font-size:12px;font-weight:600">Tải .CSV</a>
                    </div>
                    <div tabindex="0" role="region" aria-labelledby="rfid-caption" class="table-wrapper">
                        <table>
                            <caption id="rfid-caption">Lịch sử quẹt thẻ RFID và khóa Servo tại Khu vực 1</caption>
                            <thead>
                                <tr>
                                    <th scope="col">Giờ</th>
                                    <th scope="col">UID</th>
                                    <th scope="col">Nhân viên</th>
                                    <th scope="col">Xác thực</th>
                                    <th scope="col">Cửa</th>
                                </tr>
                            </thead>
                            <tbody id="rfid-table">
                                <tr><td colspan="5" class="empty-row">Gõ 'tap' hoặc 'hack' trong Wokwi Zone 1 Serial Monitor...</td></tr>
                            </tbody>
                        </table>
                    </div>
                </div>
            </section>

            <!-- ZONE 2 (RIGHT) -->
            <section id="zone-2" class="zone-frame">
                <div class="zone-head">
                    <div>
                        <p class="zone-eyebrow">Zone 2 · ESP32-S3 Wokwi</p>
                        <h2 class="zone-title">Không gian Làm việc</h2>
                        <div class="module-chips">
                            <span class="module-chip">DHT22 (Nhiệt/Ẩm)</span>
                            <span class="module-chip">LDR Ánh sáng</span>
                            <span class="module-chip">Relay Quạt</span>
                            <span class="module-chip">Relay Đèn</span>
                        </div>
                    </div>
                    <button type="button" onclick="sendRpc('setAutoMode', true)" class="btn-pill btn-outline">Tự động tất cả</button>
                </div>

                <div class="grid-3">
                    <article class="card">
                        <p class="card-label">Nhiệt độ · DHT22</p>
                        <p id="val-temp" class="metric-value is-warm">-- °C</p>
                        <p class="card-footnote">&gt;28°C quạt · &gt;35°C báo</p>
                    </article>

                    <article class="card">
                        <p class="card-label">Độ ẩm · DHT22</p>
                        <p id="val-hum" class="metric-value is-blue">-- %</p>
                        <p class="card-footnote">Cảm biến GPIO 4</p>
                    </article>

                    <article class="card">
                        <p class="card-label">Ánh sáng · LDR</p>
                        <p id="val-ldr" class="metric-value">--</p>
                        <p class="card-footnote">&gt;2000 tự bật đèn</p>
                    </article>
                </div>

                <div class="grid-2">
                    <article class="card">
                        <div class="status-row">
                            <div>
                                <p class="card-label">Quạt điều hòa</p>
                                <p class="card-module">Relay GPIO 7</p>
                            </div>
                            <span id="mode-fan" class="mode-tag">AUTO</span>
                        </div>
                        <p id="status-fan" class="metric-value metric-value--sm">Đang tắt</p>
                        <div class="segmented" role="group" aria-label="Điều khiển quạt điều hòa">
                            <button type="button" id="btn-fan-on" class="seg-btn" onclick="sendRpc('setFan', true)">Bật</button>
                            <button type="button" id="btn-fan-off" class="seg-btn" onclick="sendRpc('setFan', false)">Tắt</button>
                            <button type="button" id="btn-fan-auto" class="seg-btn is-active" onclick="sendRpc('setAutoFan', true)">Tự động</button>
                        </div>
                    </article>

                    <article class="card">
                        <div class="status-row">
                            <div>
                                <p class="card-label">Đèn văn phòng</p>
                                <p class="card-module">Relay GPIO 6</p>
                            </div>
                            <span id="mode-light" class="mode-tag">AUTO</span>
                        </div>
                        <p id="status-light" class="metric-value metric-value--sm">Đang tắt</p>
                        <div class="segmented" role="group" aria-label="Điều khiển đèn văn phòng">
                            <button type="button" id="btn-light-on" class="seg-btn" onclick="sendRpc('setLight', true)">Bật</button>
                            <button type="button" id="btn-light-off" class="seg-btn" onclick="sendRpc('setLight', false)">Tắt</button>
                            <button type="button" id="btn-light-auto" class="seg-btn is-active" onclick="sendRpc('setAutoLight', true)">Tự động</button>
                        </div>
                    </article>
                </div>

                <div class="subpanel">
                    <div class="subpanel-head">
                        <h3 class="subpanel-title">Biểu đồ Nhiệt độ &amp; Độ ẩm thời gian thực</h3>
                        <span class="card-footnote">15 mẫu gần nhất</span>
                    </div>
                    <div class="chart-box">
                        <canvas id="telemetryChart"></canvas>
                    </div>
                </div>
            </section>
        </div>

        <footer class="page-footer">
            <span>Smart Office IoT Cloud · Mini-ThingsBoard (FastAPI + MQTT + Rule Engine)</span>
            <a href="/api/health">Trạng thái máy chủ (/api/health)</a>
        </footer>
    </main>

    <script>
        let lastAlarmCount = 0;
        let ecoEnabled = true;

        function getSystemScheme() {
            return window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
        }

        function getRenderedScheme() {
            const meta = document.querySelector('meta[name="color-scheme"]');
            if (meta && (meta.content === 'dark' || meta.content === 'light')) return meta.content;
            return getSystemScheme();
        }

        function applyScheme(scheme) {
            const meta = document.querySelector('meta[name="color-scheme"]');
            if (meta) meta.content = scheme || 'light dark';
            updateChartTheme();
        }

        function toggleTheme() {
            const current = getRenderedScheme();
            const target = current === 'dark' ? 'light' : 'dark';
            const sys = getSystemScheme();
            try {
                if (target === sys) {
                    localStorage.removeItem('color-scheme');
                    applyScheme('light dark');
                } else {
                    localStorage.setItem('color-scheme', target);
                    applyScheme(target);
                }
            } catch (e) {
                applyScheme(target);
            }
        }

        window.addEventListener('storage', (e) => {
            if (e.key === 'color-scheme') applyScheme(e.newValue || 'light dark');
        });

        function playAlarmSound() {
            try {
                const ctx = new (window.AudioContext || window.webkitAudioContext)();
                const osc = ctx.createOscillator();
                const gain = ctx.createGain();
                osc.type = 'sawtooth';
                osc.frequency.setValueAtTime(880, ctx.currentTime);
                osc.frequency.setValueAtTime(440, ctx.currentTime + 0.15);
                gain.gain.setValueAtTime(0.12, ctx.currentTime);
                osc.connect(gain);
                gain.connect(ctx.destination);
                osc.start();
                osc.stop(ctx.currentTime + 0.35);
            } catch (e) {}
        }

        const chartCtx = document.getElementById('telemetryChart').getContext('2d');
        const chart = new Chart(chartCtx, {
            type: 'line',
            data: {
                labels: [],
                datasets: [
                    { label: 'Nhiệt độ (°C)', data: [], borderColor: '#B64400', backgroundColor: 'rgba(182, 68, 0, 0.08)', borderWidth: 2, pointRadius: 2, tension: 0.3 },
                    { label: 'Độ ẩm (%)', data: [], borderColor: '#0071E3', backgroundColor: 'rgba(0, 113, 227, 0.08)', borderWidth: 2, pointRadius: 2, tension: 0.3 }
                ]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: { mode: 'index', intersect: false },
                scales: {
                    y: { beginAtZero: false, grid: { color: '#D2D2D7' }, ticks: { color: '#6E6E73', font: { size: 11 } } },
                    x: { grid: { color: 'transparent' }, ticks: { color: '#6E6E73', font: { size: 10 }, maxRotation: 0 } }
                },
                plugins: {
                    legend: { labels: { color: '#1D1D1F', usePointStyle: true, boxWidth: 7, font: { size: 11 } } }
                }
            }
        });

        function updateChartTheme() {
            const isDark = getRenderedScheme() === 'dark';
            const gridColor = isDark ? '#30353B' : '#E5E5EA';
            const tickColor = isDark ? '#9BA0A6' : '#6E6E73';
            const legendColor = isDark ? '#F5F9FE' : '#1D1D1F';
            chart.data.datasets[0].borderColor = isDark ? '#FF8A4C' : '#B64400';
            chart.data.datasets[1].borderColor = isDark ? '#2997FF' : '#0071E3';
            chart.options.scales.y.grid.color = gridColor;
            chart.options.scales.y.ticks.color = tickColor;
            chart.options.scales.x.ticks.color = tickColor;
            chart.options.plugins.legend.labels.color = legendColor;
            chart.update('none');
        }
        updateChartTheme();

        if (window.matchMedia) {
            window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', updateChartTheme);
        }

        function getApiKey() { try { return localStorage.getItem('so_api_key') || ''; } catch (e) { return ''; } }
        async function postApi(url, body) {
            const opts = { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-API-Key': getApiKey() } };
            if (body !== undefined) opts.body = JSON.stringify(body);
            let res = await fetch(url, opts);
            if (res.status === 401) {
                const key = prompt('Nhập API Key để điều khiển thiết bị:');
                if (key) {
                    try { localStorage.setItem('so_api_key', key); } catch (e) {}
                    opts.headers['X-API-Key'] = key;
                    res = await fetch(url, opts);
                }
            }
            return res;
        }

        async function sendRpc(method, params) {
            if (method === 'unlockDoor' || method === 'lockDoor') {
                const isUnlock = method === 'unlockDoor';
                const doorEl = document.getElementById('val-door');
                if (doorEl) {
                    doorEl.textContent = isUnlock ? 'Đang mở khóa' : 'Đã khóa';
                    doorEl.className = 'metric-value metric-value--sm ' + (isUnlock ? 'is-blue' : '');
                }
                setSegActive(['btn-door-unlock', 'btn-door-lock'], isUnlock ? 'btn-door-unlock' : 'btn-door-lock');
            }
            await postApi('/api/rpc', { method, params });
            fetchData();
        }

        async function clearAlarms() {
            await postApi('/api/alarms/clear');
            lastAlarmCount = 0;
            fetchData();
        }

        async function toggleEcoMode() {
            await sendRpc('setEcoMode', !ecoEnabled);
        }

        let aiChatHistory = [];
        let lastReportText = '';

        function toggleAiCopilot() {
            const drawer = document.getElementById('ai-drawer');
            drawer.classList.toggle('is-visible');
            if (drawer.classList.contains('is-visible')) {
                document.getElementById('ai-input').focus();
            }
        }

        function appendAiBubble(role, meta, text, actions = []) {
            const thread = document.getElementById('ai-thread');
            const div = document.createElement('div');
            div.className = 'ai-bubble ' + (role === 'user' ? 'user' : 'bot');
            let html = `<div class="ai-bubble-meta">${escapeHtml(meta)}</div><div>${escapeHtml(text)}</div>`;
            if (actions && actions.length > 0) {
                html += '<div class="ai-actions-list">' + actions.map(a => `<span class="ai-action-badge">✓ ${escapeHtml(a)}</span>`).join('') + '</div>';
            }
            div.innerHTML = html;
            thread.appendChild(div);
            thread.scrollTop = thread.scrollHeight;
            return div;
        }

        function clearAiHistory() {
            aiChatHistory = [];
            lastReportText = '';
            document.getElementById('btn-ai-copy').style.display = 'none';
            const thread = document.getElementById('ai-thread');
            thread.innerHTML = '<div class="ai-bubble bot"><div class="ai-bubble-meta">AI Copilot</div>Đã xóa lịch sử trò chuyện. Mời bạn nhập lệnh mới.</div>';
        }

        async function sendAiChat(presetText) {
            const input = document.getElementById('ai-input');
            const msg = (presetText !== undefined ? presetText : input.value).trim();
            if (!msg) return;
            input.value = '';
            const drawer = document.getElementById('ai-drawer');
            const srcEl = document.getElementById('ai-source');
            const sendBtn = document.getElementById('btn-ai-send');
            drawer.classList.add('is-visible');

            const nowStr = new Date().toLocaleTimeString('vi-VN', { hour12: false });
            appendAiBubble('user', `Bạn · ${nowStr}`, msg);
            const pendingEl = appendAiBubble('bot', 'AI Copilot', 'Đang phân tích và thực thi...');

            sendBtn.disabled = true;
            sendBtn.textContent = 'Đang xử lý...';
            try {
                const res = await postApi('/api/ai/chat', { message: msg, history: aiChatHistory.slice(-6) });
                if (res.status === 401) {
                    pendingEl.innerHTML = '<div class="ai-bubble-meta">Yêu cầu xác thực</div><div>Cần nhập API Key hợp lệ để AI thực thi lệnh điều khiển thiết bị.</div>';
                    return;
                }
                if (!res.ok) {
                    pendingEl.innerHTML = `<div class="ai-bubble-meta">Lỗi HTTP ${res.status}</div><div>Không thể xử lý yêu cầu (HTTP ${res.status}).</div>`;
                    return;
                }
                const data = await res.json();
                const src = data.source || 'Smart Office AI';
                const reply = data.reply || 'Đã xử lý xong.';
                const acts = data.executed_actions || [];
                srcEl.textContent = 'AI Copilot · ' + src;

                let html = `<div class="ai-bubble-meta">${escapeHtml(src)} · ${nowStr}</div><div>${escapeHtml(reply)}</div>`;
                if (acts.length > 0) {
                    html += '<div class="ai-actions-list">' + acts.map(a => `<span class="ai-action-badge">✓ ${escapeHtml(a)}</span>`).join('') + '</div>';
                }
                pendingEl.innerHTML = html;
                const thread = document.getElementById('ai-thread');
                thread.scrollTop = thread.scrollHeight;

                aiChatHistory.push({ role: 'user', text: msg });
                aiChatHistory.push({ role: 'assistant', text: reply });
                if (acts.length > 0) fetchData();
            } catch (e) {
                pendingEl.innerHTML = '<div class="ai-bubble-meta">Lỗi kết nối</div><div>Không thể kết nối AI Copilot.</div>';
            } finally {
                sendBtn.disabled = false;
                sendBtn.textContent = 'Gửi lệnh';
            }
        }

        async function runShiftReport() {
            const btn = document.getElementById('btn-ai-report');
            const drawer = document.getElementById('ai-drawer');
            const srcEl = document.getElementById('ai-source');
            const copyBtn = document.getElementById('btn-ai-copy');
            btn.disabled = true;
            btn.textContent = 'Đang tạo...';
            drawer.classList.add('is-visible');
            const nowStr = new Date().toLocaleTimeString('vi-VN', { hour12: false });
            appendAiBubble('user', `Bạn · ${nowStr}`, 'Tạo báo cáo vận hành ca làm việc');
            const pendingEl = appendAiBubble('bot', 'AI Report', 'Đang tổng hợp dữ liệu từ cơ sở dữ liệu...');
            try {
                const res = await fetch('/api/ai/report', { method: 'POST' });
                const data = await res.json();
                const src = data.source || 'AI Report';
                lastReportText = data.report_text || 'Không có dữ liệu.';
                srcEl.textContent = 'Báo cáo Ca · ' + src;
                pendingEl.innerHTML = `<div class="ai-bubble-meta">${escapeHtml(src)} · ${nowStr}</div><div>${escapeHtml(lastReportText)}</div>`;
                copyBtn.style.display = 'inline-flex';
                const thread = document.getElementById('ai-thread');
                thread.scrollTop = thread.scrollHeight;
            } catch (e) {
                pendingEl.innerHTML = '<div class="ai-bubble-meta">Lỗi</div><div>Không thể tạo báo cáo ca.</div>';
            } finally {
                btn.disabled = false;
                btn.textContent = 'Báo cáo ca';
            }
        }

        function copyAiText() {
            if (lastReportText && navigator.clipboard) {
                navigator.clipboard.writeText(lastReportText).then(() => {
                    const btn = document.getElementById('btn-ai-copy');
                    btn.textContent = 'Đã sao chép';
                    setTimeout(() => { btn.textContent = 'Sao chép báo cáo'; }, 1500);
                });
            }
        }

        function setSegActive(buttons, activeId, activeClass = 'is-active') {
            buttons.forEach(id => {
                const el = document.getElementById(id);
                if (!el) return;
                el.classList.remove('is-active', 'is-active-danger');
                if (id === activeId) el.classList.add(activeClass);
            });
        }

        function escapeHtml(text) {
            return String(text ?? '').replace(/[&<>"']/g, m => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[m]));
        }

        async function fetchData() {
            try {
                const res = await fetch('/api/telemetry/latest');
                const data = await res.json();
                const z2 = data.live.zone2;
                const z1 = data.live.zone1;

                if (data.analytics) {
                    const a = data.analytics;
                    document.getElementById('ai-comfort').textContent = `${a.comfort_score}/100 (${a.comfort_label})`;
                    document.getElementById('ai-power').textContent = `${a.power_watts} W`;
                    const fc = a.forecast;
                    const fcEl = document.getElementById('ai-forecast');
                    if (fc && fc.available) {
                        const arrow = fc.slope_per_min >= 0.15 ? '↑' : (fc.slope_per_min <= -0.15 ? '↓' : '→');
                        const eta = (fc.minutes_to_overheat !== null && fc.minutes_to_overheat > 0) ? ` · !35°C ~${fc.minutes_to_overheat}p` : '';
                        fcEl.textContent = `${fc.predicted_5m}°C ${arrow}${eta}`;
                    } else {
                        fcEl.textContent = 'Đang thu thập';
                    }
                }
                if (data.cross_zone) {
                    const cz = data.cross_zone;
                    ecoEnabled = !!cz.eco_mode_enabled;
                    document.getElementById('eco-status').textContent = ecoEnabled ? `Bật (${cz.eco_saved_events} lần)` : 'Đang tắt';
                    document.getElementById('eco-last').textContent = cz.last_action || '';
                    document.getElementById('btn-eco-toggle').textContent = ecoEnabled ? 'Tắt Eco' : 'Bật Eco';
                }

                document.getElementById('val-temp').textContent = z2.temperature.toFixed(1) + ' °C';
                document.getElementById('val-hum').textContent = z2.humidity.toFixed(1) + ' %';
                document.getElementById('val-ldr').textContent = z2.light_level;
                document.getElementById('z2-time').textContent = 'Đồng bộ: ' + (z2.updated_at === 'Waiting...' ? 'Đang chờ' : z2.updated_at);
                document.getElementById('z1-time').textContent = z1.updated_at === 'Waiting...' ? 'Đang chờ' : z1.updated_at;

                const pirEl = document.getElementById('val-pir');
                pirEl.textContent = z1.occupied ? 'Có người' : 'Phòng trống';
                pirEl.className = 'metric-value metric-value--sm ' + (z1.occupied ? 'is-warm' : 'is-ok');

                const doorEl = document.getElementById('val-door');
                const unlocked = z1.door === 'UNLOCKED';
                doorEl.textContent = unlocked ? 'Đang mở khóa' : 'Đã khóa';
                doorEl.className = 'metric-value metric-value--sm ' + (unlocked ? 'is-blue' : '');
                setSegActive(['btn-door-unlock', 'btn-door-lock'], unlocked ? 'btn-door-unlock' : 'btn-door-lock');

                const lastEmp = z1.last_employee && z1.last_employee !== 'None'
                    ? `${z1.last_employee} (${z1.last_badge})`
                    : 'Gần nhất: Chưa có';
                document.getElementById('val-last-emp').textContent = lastEmp;

                const secEl = document.getElementById('status-sec');
                secEl.textContent = z1.security_armed ? 'Đang bật' : 'Đang tắt';
                secEl.className = 'metric-value metric-value--sm ' + (z1.security_armed ? 'is-danger' : '');
                setSegActive(
                    ['btn-sec-arm', 'btn-sec-disarm'],
                    z1.security_armed ? 'btn-sec-arm' : 'btn-sec-disarm',
                    z1.security_armed ? 'is-active-danger' : 'is-active'
                );

                const af = z2.auto_fan !== undefined ? z2.auto_fan : z2.auto_mode;
                const al = z2.auto_light !== undefined ? z2.auto_light : z2.auto_mode;

                const fanEl = document.getElementById('status-fan');
                fanEl.textContent = z2.fan ? 'Đang bật' : 'Đang tắt';
                fanEl.className = 'metric-value metric-value--sm ' + (z2.fan ? 'is-blue' : '');
                document.getElementById('mode-fan').textContent = af ? 'AUTO' : 'THỦ CÔNG';
                setSegActive(['btn-fan-on', 'btn-fan-off', 'btn-fan-auto'], af ? 'btn-fan-auto' : (z2.fan ? 'btn-fan-on' : 'btn-fan-off'));

                const lightEl = document.getElementById('status-light');
                lightEl.textContent = z2.light ? 'Đang bật' : 'Đang tắt';
                lightEl.className = 'metric-value metric-value--sm ' + (z2.light ? 'is-warm' : '');
                document.getElementById('mode-light').textContent = al ? 'AUTO' : 'THỦ CÔNG';
                setSegActive(['btn-light-on', 'btn-light-off', 'btn-light-auto'], al ? 'btn-light-auto' : (z2.light ? 'btn-light-on' : 'btn-light-off'));

                const banner = document.getElementById('alarm-banner');
                if (data.alarms && data.alarms.length > 0) {
                    banner.classList.add('is-visible');
                    if (data.alarms.length > lastAlarmCount) playAlarmSound();
                    lastAlarmCount = data.alarms.length;
                    document.getElementById('alarm-list').innerHTML = data.alarms.map(a =>
                        `<div>[${escapeHtml(a.time)}] <strong>[${escapeHtml(a.severity)}] ${escapeHtml(a.source)}:</strong> ${escapeHtml(a.message)}</div>`
                    ).join('');
                } else {
                    banner.classList.remove('is-visible');
                    lastAlarmCount = 0;
                }

                chart.data.labels = data.history.map(h => h.time);
                chart.data.datasets[0].data = data.history.map(h => h.temp);
                chart.data.datasets[1].data = data.history.map(h => h.hum);
                chart.update('none');

                if (data.access_logs && data.access_logs.length > 0) {
                    document.getElementById('rfid-table').innerHTML = data.access_logs.map(log => {
                        const granted = log.status === 'GRANTED';
                        const statusText = granted ? 'Hợp lệ' : 'Từ chối';
                        const doorText = log.door === 'UNLOCKED' ? 'Mở khóa' : 'Khóa';
                        return `
                            <tr>
                                <th scope="row">${escapeHtml(log.time)}</th>
                                <td class="uid-cell">${escapeHtml(log.badge)}</td>
                                <td>${escapeHtml(log.name)}</td>
                                <td><span class="status-badge ${granted ? 'is-granted' : 'is-denied'}">${statusText}</span></td>
                                <td>${doorText}</td>
                            </tr>
                        `;
                    }).join('');
                }
            } catch (e) {}
        }

        setInterval(() => { if (!document.hidden) fetchData(); }, 2500);
        document.addEventListener('visibilitychange', () => { if (!document.hidden) fetchData(); });
        fetchData();
    </script>
</body>
</html>
"""

@app.get("/mobile", response_class=HTMLResponse)
def serve_mobile_app():
    return """<!DOCTYPE html>
<html lang="vi">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta name="color-scheme" content="light dark">
    <script>
        try {
            const saved = localStorage.getItem("color-scheme");
            if (saved === "light" || saved === "dark") {
                document.querySelector('meta[name="color-scheme"]').content = saved;
            }
        } catch (e) {}
    </script>
    <title>Smart Office Mobile</title>
    <style>
        :root {
            color-scheme: light dark;
            --font-display: "SF Pro Display", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            --font-text: "SF Pro Text", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            --font-mono: ui-monospace, "SF Mono", Menlo, Consolas, monospace;

            --bg: light-dark(#FFFFFF, #090F16);
            --surface: light-dark(#F5F5F7, #181D24);
            --surface-raised: light-dark(#EBEBED, #242930);
            --nav-bg: light-dark(rgba(255, 255, 255, 0.85), rgba(9, 15, 22, 0.85));
            --ink: light-dark(#000000, #F5F9FE);
            --body: light-dark(#1D1D1F, #E5EAF0);
            --muted: light-dark(#6E6E73, #9BA0A6);
            --hairline: light-dark(#D2D2D7, #30353B);
            --primary: light-dark(#0071E3, #007BF7);
            --on-primary: #FFFFFF;
            --accent-warm: light-dark(#B64400, #FF8A4C);
            --status-ok: light-dark(#1E7E34, #34C759);
            --status-danger: light-dark(#C92A2A, #FF5C5C);
            --alarm-bg: light-dark(#FFF2F0, #2A1618);
            --alarm-border: light-dark(#F2B8B5, #6E2B30);
        }

        :root:has(> head > meta[name="color-scheme"][content="dark"]) { color-scheme: dark; }
        :root:has(> head > meta[name="color-scheme"][content="light"]) { color-scheme: light; }

        *, *::before, *::after { box-sizing: border-box; }

        body {
            margin: 0;
            background: var(--bg);
            color: var(--body);
            font-family: var(--font-text);
            font-size: 16px;
            line-height: 1.4;
            letter-spacing: -0.02em;
            padding-bottom: 40px;
        }

        button:focus-visible, a:focus-visible {
            outline: 2px solid var(--primary);
            outline-offset: 2px;
        }

        .top-bar {
            position: sticky;
            top: 0;
            z-index: 20;
            height: 52px;
            padding: 0 16px;
            background: var(--nav-bg);
            backdrop-filter: saturate(180%) blur(20px);
            -webkit-backdrop-filter: saturate(180%) blur(20px);
            border-bottom: 1px solid var(--hairline);
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 8px;
        }

        .top-title {
            font-family: var(--font-display);
            font-size: 16px;
            font-weight: 600;
            color: var(--ink);
            margin: 0;
        }

        .top-sync {
            font-size: 11px;
            color: var(--muted);
            font-family: var(--font-mono);
            margin: 0;
        }

        .top-actions {
            display: flex;
            align-items: center;
            gap: 6px;
        }

        .btn-pill {
            border-radius: 9999px;
            font-family: var(--font-text);
            font-size: 12px;
            font-weight: 600;
            padding: 7px 12px;
            border: 1px solid transparent;
            cursor: pointer;
            white-space: nowrap;
        }

        .btn-primary { background: var(--primary); color: var(--on-primary); }
        .btn-subtle { background: var(--surface); color: var(--ink); border-color: var(--hairline); }
        .btn-danger { background: var(--status-danger); color: #FFFFFF; }

        .theme-label-light { display: none; }
        .theme-label-dark { display: inline; }
        @media (prefers-color-scheme: dark) {
            :root:not(:has(> head > meta[name="color-scheme"][content="light"])) .theme-label-light { display: inline; }
            :root:not(:has(> head > meta[name="color-scheme"][content="light"])) .theme-label-dark { display: none; }
        }
        :root:has(> head > meta[name="color-scheme"][content="dark"]) .theme-label-light { display: inline; }
        :root:has(> head > meta[name="color-scheme"][content="dark"]) .theme-label-dark { display: none; }

        .wrap {
            max-width: 540px;
            margin: 0 auto;
            padding: 16px;
            display: flex;
            flex-direction: column;
            gap: 24px;
        }

        .alarm-card {
            display: none;
            background: var(--alarm-bg);
            border: 1px solid var(--alarm-border);
            border-radius: 20px;
            padding: 16px;
        }
        .alarm-card.is-visible { display: block; }
        .alarm-top {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 8px;
            margin-bottom: 6px;
        }
        .alarm-heading {
            font-size: 13px;
            font-weight: 600;
            color: var(--status-danger);
        }
        .alarm-msg {
            font-size: 12px;
            font-family: var(--font-mono);
            margin: 0;
        }

        .zone-block {
            display: flex;
            flex-direction: column;
            gap: 12px;
        }

        .zone-label {
            font-size: 11px;
            font-weight: 600;
            color: var(--primary);
            text-transform: uppercase;
            letter-spacing: 0.03em;
            margin: 0;
        }

        .zone-heading {
            font-family: var(--font-display);
            font-size: 22px;
            font-weight: 600;
            color: var(--ink);
            margin: 2px 0 4px;
        }

        .zone-modules {
            font-size: 12px;
            color: var(--muted);
            margin: 0;
        }

        .card {
            background: var(--surface);
            border: 1px solid var(--hairline);
            border-radius: 22px;
            padding: 16px;
        }

        .row-between {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 12px;
        }

        .k-label {
            font-size: 11px;
            font-weight: 600;
            color: var(--muted);
            text-transform: uppercase;
            margin: 0 0 4px;
        }

        .k-val {
            font-family: var(--font-display);
            font-size: 20px;
            font-weight: 600;
            color: var(--ink);
            margin: 0;
        }

        .k-sub {
            font-size: 12px;
            color: var(--muted);
            margin: 4px 0 0;
        }

        .is-ok { color: var(--status-ok); }
        .is-warm { color: var(--accent-warm); }
        .is-blue { color: var(--primary); }
        .is-danger { color: var(--status-danger); }

        .grid-3 {
            display: grid;
            grid-template-columns: repeat(3, minmax(0, 1fr));
            gap: 10px;
        }

        .grid-2 {
            display: grid;
            grid-template-columns: repeat(2, minmax(0, 1fr));
            gap: 10px;
        }

        .metric-mini {
            text-align: center;
            padding: 14px 8px;
        }

        .metric-mini .k-val {
            font-size: 22px;
        }

        .full-btn {
            width: 100%;
            min-height: 44px;
            border-radius: 9999px;
            border: 1px solid var(--hairline);
            background: var(--surface);
            color: var(--ink);
            font-family: var(--font-text);
            font-size: 14px;
            font-weight: 600;
            cursor: pointer;
        }

        .full-btn.is-armed {
            background: var(--alarm-bg);
            border-color: var(--alarm-border);
            color: var(--status-danger);
        }

        .btn-stack {
            display: flex;
            flex-direction: column;
            gap: 8px;
            margin-top: 12px;
        }

        .ctrl-btn {
            width: 100%;
            min-height: 40px;
            border-radius: 9999px;
            border: none;
            font-family: var(--font-text);
            font-size: 13px;
            font-weight: 600;
            cursor: pointer;
        }

        .ctrl-btn.primary { background: var(--primary); color: var(--on-primary); }
        .ctrl-btn.secondary { background: var(--surface-raised); color: var(--ink); }
    </style>
</head>
<body>
    <header class="top-bar">
        <div>
            <h1 class="top-title">Smart Office</h1>
            <p id="m-sync" class="top-sync">Đang đồng bộ...</p>
        </div>
        <div class="top-actions">
            <button type="button" class="btn-pill btn-subtle" onclick="toggleTheme()">
                <span class="theme-label-dark">Tối</span>
                <span class="theme-label-light">Sáng</span>
            </button>
            <button type="button" onclick="rpc('setAutoMode', true)" class="btn-pill btn-primary">Tự động</button>
        </div>
    </header>

    <main class="wrap">
        <section id="m-alarm" class="alarm-card" role="alert">
            <div class="alarm-top">
                <span class="alarm-heading">Cảnh báo An ninh / Môi trường</span>
                <button type="button" onclick="clearAlarms()" class="btn-pill btn-danger">Xóa</button>
            </div>
            <p id="m-alarm-txt" class="alarm-msg"></p>
        </section>

        <!-- ZONE 1 -->
        <section class="zone-block">
            <div>
                <p class="zone-label">Zone 1 · ESP32-S3</p>
                <h2 class="zone-heading">Lối vào &amp; Phòng họp</h2>
                <p class="zone-modules">RFID MFRC522 · Servo · PIR · OLED · Buzzer</p>
            </div>

            <div class="card row-between">
                <div>
                    <p class="k-label">Phòng họp (PIR)</p>
                    <p id="m-pir" class="k-val is-ok">Phòng trống</p>
                    <p id="m-door" class="k-sub">Cửa: Đã khóa</p>
                </div>
                <div style="text-align:right">
                    <p class="k-label">Quẹt thẻ gần nhất</p>
                    <p id="m-badge" class="k-val" style="font-size:14px">Chưa có</p>
                </div>
            </div>

            <div class="grid-2">
                <button type="button" id="m-btn-unlock" onclick="rpc('unlockDoor', true)" class="ctrl-btn secondary" style="min-height:44px;font-size:14px">
                    Mở cửa (4s)
                </button>
                <button type="button" id="m-btn-lock" onclick="rpc('lockDoor', true)" class="ctrl-btn primary" style="min-height:44px;font-size:14px">
                    Khóa cửa ngay
                </button>
            </div>
        </section>

        <!-- SMART AI COPILOT -->
        <section class="zone-block">
            <div class="card">
                <div class="row-between" style="margin-bottom:8px">
                    <div>
                        <p class="k-label">AI Copilot &amp; Dự báo 5 phút</p>
                        <p id="m-comfort" class="k-sub" style="margin:0">Tiện nghi: --/100 · Dự báo: --</p>
                    </div>
                    <button type="button" onclick="clearMobileAi()" class="btn-pill btn-subtle" style="font-size:11px;padding:4px 10px">Xóa</button>
                </div>
                <div id="m-ai-thread" style="display:flex;flex-direction:column;gap:8px;max-height:220px;overflow-y:auto;padding:8px;border-radius:14px;border:1px solid var(--hairline);background:var(--bg);margin-bottom:8px">
                    <div style="font-size:12px;color:var(--muted)">AI Copilot sẵn sàng! Bấm nhanh kịch bản hoặc gõ yêu cầu bên dưới.</div>
                </div>
                <div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:8px">
                    <button type="button" class="btn-pill btn-subtle" style="font-size:11px;padding:4px 10px" onclick="sendMobileAi('Chuẩn bị phòng họp')">Chuẩn bị họp</button>
                    <button type="button" class="btn-pill btn-subtle" style="font-size:11px;padding:4px 10px" onclick="sendMobileAi('Có khách đến, mở cửa giúp tôi')">Mở cửa</button>
                    <button type="button" class="btn-pill btn-subtle" style="font-size:11px;padding:4px 10px" onclick="sendMobileAi('Rời phòng tiết kiệm điện')">Rời phòng</button>
                    <button type="button" class="btn-pill btn-subtle" style="font-size:11px;padding:4px 10px" onclick="sendMobileAi('Dự báo nhiệt độ')">Dự báo nhiệt</button>
                </div>
                <form style="display:flex;gap:6px" onsubmit="event.preventDefault(); sendMobileAi();">
                    <input id="m-ai-input" type="text" placeholder="Ra lệnh: 'Bật quạt', 'Mở cửa', 'Chuẩn bị họp'..." style="flex:1;min-height:38px;border-radius:9999px;border:1px solid var(--hairline);background:var(--bg);color:var(--ink);padding:0 12px;font-size:13px">
                    <button type="submit" id="m-ai-btn" class="btn-pill btn-primary" style="min-height:38px">Gửi</button>
                </form>
            </div>
        </section>

        <!-- ZONE 2 -->
        <section class="zone-block">
            <div>
                <p class="zone-label">Zone 2 · ESP32-S3</p>
                <h2 class="zone-heading">Không gian Làm việc</h2>
                <p class="zone-modules">DHT22 · LDR · Relay Quạt · Relay Đèn</p>
            </div>

            <div class="grid-3">
                <div class="card metric-mini">
                    <p class="k-label">Nhiệt độ</p>
                    <p id="m-temp" class="k-val is-warm">--°C</p>
                </div>
                <div class="card metric-mini">
                    <p class="k-label">Độ ẩm</p>
                    <p id="m-hum" class="k-val is-blue">--%</p>
                </div>
                <div class="card metric-mini">
                    <p class="k-label">Ánh sáng</p>
                    <p id="m-ldr" class="k-val">--</p>
                </div>
            </div>

            <div class="grid-2">
                <div class="card">
                    <p class="k-label">Quạt điều hòa</p>
                    <p id="m-fan-txt" class="k-val" style="font-size:17px">Tắt · AUTO</p>
                    <div class="btn-stack">
                        <button type="button" onclick="toggleFan()" class="ctrl-btn primary">Bật / Tắt</button>
                        <button type="button" onclick="rpc('setAutoFan', true)" class="ctrl-btn secondary">Tự động</button>
                    </div>
                </div>

                <div class="card">
                    <p class="k-label">Đèn văn phòng</p>
                    <p id="m-light-txt" class="k-val" style="font-size:17px">Tắt · AUTO</p>
                    <div class="btn-stack">
                        <button type="button" onclick="toggleLight()" class="ctrl-btn primary">Bật / Tắt</button>
                        <button type="button" onclick="rpc('setAutoLight', true)" class="ctrl-btn secondary">Tự động</button>
                    </div>
                </div>
            </div>
        </section>
    </main>

    <script>
        let fanState = false, lightState = false;

        function getSystemScheme() {
            return window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
        }
        function getRenderedScheme() {
            const meta = document.querySelector('meta[name="color-scheme"]');
            if (meta && (meta.content === 'dark' || meta.content === 'light')) return meta.content;
            return getSystemScheme();
        }
        function toggleTheme() {
            const target = getRenderedScheme() === 'dark' ? 'light' : 'dark';
            const meta = document.querySelector('meta[name="color-scheme"]');
            try {
                if (target === getSystemScheme()) {
                    localStorage.removeItem('color-scheme');
                    if (meta) meta.content = 'light dark';
                } else {
                    localStorage.setItem('color-scheme', target);
                    if (meta) meta.content = target;
                }
            } catch (e) {
                if (meta) meta.content = target;
            }
        }

        function getApiKey() { try { return localStorage.getItem('so_api_key') || ''; } catch (e) { return ''; } }
        async function postApi(url, body) {
            const opts = { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-API-Key': getApiKey() } };
            if (body !== undefined) opts.body = JSON.stringify(body);
            let res = await fetch(url, opts);
            if (res.status === 401) {
                const key = prompt('Nhập API Key để điều khiển thiết bị:');
                if (key) {
                    try { localStorage.setItem('so_api_key', key); } catch (e) {}
                    opts.headers['X-API-Key'] = key;
                    res = await fetch(url, opts);
                }
            }
            return res;
        }
        function updateDoorButtons(unlocked) {
            const uBtn = document.getElementById('m-btn-unlock');
            const lBtn = document.getElementById('m-btn-lock');
            const dEl = document.getElementById('m-door');
            if (uBtn && lBtn) {
                uBtn.className = 'ctrl-btn ' + (unlocked ? 'primary' : 'secondary');
                lBtn.className = 'ctrl-btn ' + (unlocked ? 'secondary' : 'primary');
            }
            if (dEl) {
                dEl.textContent = 'Cửa: ' + (unlocked ? 'Đang mở' : 'Đã khóa');
                dEl.className = 'k-sub ' + (unlocked ? 'is-blue' : '');
            }
        }
        async function rpc(method, params) {
            if (method === 'unlockDoor') updateDoorButtons(true);
            else if (method === 'lockDoor') updateDoorButtons(false);
            await postApi('/api/rpc', { method, params });
            sync();
        }
        async function clearAlarms() { await postApi('/api/alarms/clear'); sync(); }
        function toggleFan() { rpc('setFan', !fanState); }
        function toggleLight() { rpc('setLight', !lightState); }
        let mAiHistory = [];
        function escM(t) { return String(t ?? '').replace(/[&<>"']/g, m => ({ '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;' }[m])); }
        function clearMobileAi() {
            mAiHistory = [];
            document.getElementById('m-ai-thread').innerHTML = '<div style="font-size:12px;color:var(--muted)">Đã xóa lịch sử chat.</div>';
        }
        function addMobileBubble(role, meta, text) {
            const box = document.getElementById('m-ai-thread');
            const d = document.createElement('div');
            const isUser = role === 'user';
            d.style.cssText = isUser
                ? 'align-self:flex-end;max-width:85%;padding:8px 11px;border-radius:14px;background:var(--primary);color:#fff;font-size:12.5px;white-space:pre-line;'
                : 'align-self:flex-start;max-width:88%;padding:8px 11px;border-radius:14px;background:var(--surface);border:1px solid var(--hairline);color:var(--body);font-size:12.5px;white-space:pre-line;';
            d.innerHTML = `<div style="font-size:10px;opacity:0.78;font-weight:600;margin-bottom:2px">${escM(meta)}</div><div>${escM(text)}</div>`;
            box.appendChild(d);
            box.scrollTop = box.scrollHeight;
            return d;
        }
        async function sendMobileAi(preset) {
            const input = document.getElementById('m-ai-input');
            const msg = (preset !== undefined ? preset : input.value).trim();
            if (!msg) return;
            input.value = '';
            const btn = document.getElementById('m-ai-btn');
            const nowStr = new Date().toLocaleTimeString('vi-VN', { hour12: false });
            addMobileBubble('user', `Bạn · ${nowStr}`, msg);
            const pending = addMobileBubble('bot', 'AI Copilot', 'Đang xử lý...');
            btn.disabled = true;
            btn.textContent = '...';
            try {
                const res = await postApi('/api/ai/chat', { message: msg, history: mAiHistory.slice(-6) });
                if (res.status === 401) {
                    pending.innerHTML = '<div style="font-size:10px;font-weight:600">Yêu cầu API Key</div><div>Cần nhập API Key để AI điều khiển thiết bị.</div>';
                    return;
                }
                const data = await res.json();
                const acts = (data.executed_actions && data.executed_actions.length)
                    ? '\n✓ ' + data.executed_actions.join(' · ')
                    : '';
                const reply = data.reply || 'Đã xử lý xong.';
                pending.innerHTML = `<div style="font-size:10px;opacity:0.78;font-weight:600;margin-bottom:2px">${escM(data.source || 'AI')} · ${nowStr}</div><div>${escM(reply + acts)}</div>`;
                mAiHistory.push({ role: 'user', text: msg });
                mAiHistory.push({ role: 'assistant', text: reply });
                document.getElementById('m-ai-thread').scrollTop = document.getElementById('m-ai-thread').scrollHeight;
                if (acts) sync();
            } catch (e) {
                pending.innerHTML = '<div>Không thể kết nối AI Copilot.</div>';
            } finally {
                btn.disabled = false;
                btn.textContent = 'Gửi';
            }
        }

        async function sync() {
            try {
                const res = await fetch('/api/telemetry/latest');
                const d = await res.json();
                const z2 = d.live.zone2, z1 = d.live.zone1;
                fanState = z2.fan; lightState = z2.light;

                if (d.analytics) {
                    const fc = d.analytics.forecast;
                    const fcStr = (fc && fc.available) ? ` · 5p: ${fc.predicted_5m}°C` : '';
                    document.getElementById('m-comfort').textContent = `Tiện nghi: ${d.analytics.comfort_score}/100 · ${d.analytics.power_watts}W${fcStr}`;
                }

                document.getElementById('m-sync').textContent = 'Trực tuyến • ' + (z2.updated_at === 'Waiting...' ? 'Đang chờ' : z2.updated_at);
                document.getElementById('m-temp').textContent = z2.temperature.toFixed(1) + '°C';
                document.getElementById('m-hum').textContent = z2.humidity.toFixed(0) + '%';
                document.getElementById('m-ldr').textContent = z2.light_level;

                const pirEl = document.getElementById('m-pir');
                pirEl.textContent = z1.occupied ? 'Có người' : 'Phòng trống';
                pirEl.className = 'k-val ' + (z1.occupied ? 'is-warm' : 'is-ok');
                updateDoorButtons(z1.door === 'UNLOCKED');
                document.getElementById('m-badge').textContent = z1.last_employee && z1.last_employee !== 'None' ? z1.last_employee : 'Chưa có';

                const af = z2.auto_fan !== undefined ? z2.auto_fan : z2.auto_mode;
                const al = z2.auto_light !== undefined ? z2.auto_light : z2.auto_mode;
                document.getElementById('m-fan-txt').textContent = (fanState ? 'Bật' : 'Tắt') + (af ? ' · AUTO' : ' · Thủ công');
                document.getElementById('m-light-txt').textContent = (lightState ? 'Bật' : 'Tắt') + (al ? ' · AUTO' : ' · Thủ công');

                const alBanner = document.getElementById('m-alarm');
                if (d.alarms && d.alarms.length > 0) {
                    alBanner.classList.add('is-visible');
                    document.getElementById('m-alarm-txt').textContent = d.alarms[0].message;
                } else {
                    alBanner.classList.remove('is-visible');
                }
            } catch (e) {}
        }
        setInterval(() => { if (!document.hidden) sync(); }, 2500);
        document.addEventListener('visibilitychange', () => { if (!document.hidden) sync(); });
        sync();
    </script>
</body>
</html>
"""

def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    ip = get_local_ip()
    print("\n" + "="*60)
    print(f"🖥️  WEB DASHBOARD:  http://localhost:{port}")
    print(f"📱 MOBILE APP URL: http://{ip}:{port}/mobile")
    print(f"🗄️  DATABASE:        {'Postgres (DATABASE_URL)' if USE_POSTGRES else f'SQLite ({DB_FILE}) - data lost on Render restart'}")
    print(f"🔑 API KEY:         {'ON' if API_KEY else 'OFF (set API_KEY to protect control endpoints)'}")
    print(f"🔔 TELEGRAM ALERTS: {'ON' if TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID else 'OFF (set TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID)'}")
    print("="*60 + "\n")
    uvicorn.run(app, host="0.0.0.0", port=port)