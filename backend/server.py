import os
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
    "55667788": "Member 3 (Client Developer)"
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

rule_cooldowns = {"temp": 0, "pir": 0}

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
# 2.5 CUSTOM THINGSBOARD RULE ENGINE
# =====================================================================
def evaluate_rule_engine(node: str, payload: dict):
    now = time.time()

    # RULE 1: Overheat Hazard (> 35.0°C) -> Trigger Alarm + Force ONLY Fan to Auto Cooling
    if node == "zone2_workspace":
        temp = float(payload.get("temperature", 0.0))
        if temp > 35.0 and (now - rule_cooldowns["temp"] > 20):
            rule_cooldowns["temp"] = now
            live_state["zone2"]["fan"] = True
            live_state["zone2"]["auto_fan"] = True
            mqtt_client.publish(TOPIC_RPC_PUB, json.dumps({"method": "setAutoFan", "params": True}), qos=1)
            trigger_alarm(
                "CRITICAL",
                "Zone 2 Climate",
                f"High Temperature Hazard ({temp:.1f}°C > 35°C)! Emergency Cooling Engaged."
            )

    # RULE 2 & 3: Zone 1 Unauthorized RFID Badge & After-Hours PIR Intrusion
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
        "history": history,
        "access_logs": logs,
        "alarms": alarms
    }

@app.post("/api/rpc", dependencies=[Depends(require_api_key)])
def send_rpc_command(cmd: RpcCommand):
    if cmd.method == "setSecurityArmed":
        live_state["zone1"]["security_armed"] = cmd.params
        return {"status": "security_mode_updated", "armed": cmd.params}

    if cmd.method == "setFan":
        live_state["zone2"]["auto_fan"] = False
        live_state["zone2"]["fan"] = cmd.params
    elif cmd.method == "setLight":
        live_state["zone2"]["auto_light"] = False
        live_state["zone2"]["light"] = cmd.params
    elif cmd.method == "setAutoFan":
        live_state["zone2"]["auto_fan"] = cmd.params
    elif cmd.method == "setAutoLight":
        live_state["zone2"]["auto_light"] = cmd.params
    elif cmd.method == "setAutoMode":
        live_state["zone2"]["auto_fan"] = cmd.params
        live_state["zone2"]["auto_light"] = cmd.params

    live_state["zone2"]["auto_mode"] = (live_state["zone2"]["auto_fan"] and live_state["zone2"]["auto_light"])
    live_state["zone2"]["updated_at"] = now_local().strftime("%H:%M:%S")
    payload = json.dumps({"method": cmd.method, "params": cmd.params})
    mqtt_client.publish(TOPIC_RPC_PUB, payload, qos=1, retain=True)
    return {"status": "sent", "command": cmd.model_dump()}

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
    return """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Smart Office IoT Platform (Mini-ThingsBoard)</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
</head>
<body class="bg-slate-900 text-slate-100 min-h-screen font-sans p-4 md:p-8">
    <div class="max-w-6xl mx-auto">
        <div class="flex flex-col md:flex-row justify-between items-start md:items-center mb-4 border-b border-slate-700 pb-4">
            <div>
                <h1 class="text-2xl md:text-3xl font-bold text-cyan-400">🏢 Smart Office IoT Platform</h1>
                <p class="text-slate-400 text-sm">Custom Reverse-Engineered ThingsBoard Server • Active Rule Engine</p>
            </div>
            <div class="mt-2 md:mt-0 flex items-center space-x-3">
                <a href="/api/export/csv" class="bg-emerald-600 hover:bg-emerald-500 text-xs px-3 py-2 rounded font-bold">📥 Export RFID Excel (.CSV)</a>
                <div class="text-xs bg-slate-800 px-3 py-2 rounded border border-slate-700">
                    Sync: <span id="z2-time" class="text-amber-300 font-mono">--</span>
                </div>
            </div>
        </div>

        <div id="alarm-banner" class="hidden mb-6 bg-rose-950 border-2 border-rose-500 rounded-xl p-4 animate-pulse shadow-lg shadow-rose-950/50">
            <div class="flex justify-between items-center mb-2">
                <div class="flex items-center space-x-2">
                    <span class="text-2xl">🚨</span>
                    <h2 class="text-lg font-extrabold text-rose-300 uppercase tracking-wide">Active Rule Engine Alarms</h2>
                </div>
                <button onclick="clearAlarms()" class="bg-rose-600 hover:bg-rose-500 text-white text-xs font-bold px-4 py-2 rounded-lg shadow">
                    ✓ Acknowledge & Clear Alarms
                </button>
            </div>
            <div id="alarm-list" class="space-y-1 text-sm font-mono text-rose-200"></div>
        </div>

        <div class="grid grid-cols-2 md:grid-cols-4 gap-4 mb-6">
            <div class="bg-slate-800 p-4 rounded-xl border border-slate-700">
                <p class="text-slate-400 text-xs uppercase">Temperature (Zone 2)</p>
                <p id="val-temp" class="text-3xl font-bold text-rose-400 mt-1">-- °C</p>
                <p class="text-[11px] text-slate-500 mt-1">Auto Fan: >28°C | Alarm: >35°C</p>
            </div>
            <div class="bg-slate-800 p-4 rounded-xl border border-slate-700">
                <p class="text-slate-400 text-xs uppercase">Humidity (Zone 2)</p>
                <p id="val-hum" class="text-3xl font-bold text-sky-400 mt-1">-- %</p>
            </div>
            <div class="bg-slate-800 p-4 rounded-xl border border-slate-700">
                <p class="text-slate-400 text-xs uppercase">Ambient Light (LDR)</p>
                <p id="val-ldr" class="text-3xl font-bold text-amber-400 mt-1">--</p>
                <p class="text-[11px] text-slate-500 mt-1">Auto Light Threshold: > 2000</p>
            </div>
            <div class="bg-slate-800 p-4 rounded-xl border border-slate-700">
                <p class="text-slate-400 text-xs uppercase">Meeting Room (PIR)</p>
                <p id="val-pir" class="text-2xl font-bold text-emerald-400 mt-2">VACANT</p>
                <p id="val-sec" class="text-[11px] text-slate-400 mt-1">Security: DISARMED</p>
            </div>
        </div>

        <div class="grid grid-cols-1 lg:grid-cols-3 gap-6 mb-6">
            <div class="bg-slate-800 p-5 rounded-xl border border-slate-700 flex flex-col justify-between">
                <div>
                    <h2 class="text-lg font-semibold text-white mb-1">⚡ Decoupled RPC Controls</h2>
                    <p class="text-xs text-slate-400 mb-4">Fan and Light operate on independent Auto/Manual state machines</p>
                    
                    <div class="space-y-3">
                        <div class="flex items-center justify-between bg-slate-900 p-3 rounded-lg border border-slate-700">
                            <div>
                                <p class="font-medium text-sm">🛡️ After-Hours PIR Alarm</p>
                                <p id="status-sec" class="text-xs text-slate-400">Status: DISARMED</p>
                            </div>
                            <div class="space-x-1">
                                <button onclick="sendRpc('setSecurityArmed', true)" class="bg-rose-600 hover:bg-rose-500 text-xs px-2.5 py-1.5 rounded font-bold">ARM</button>
                                <button onclick="sendRpc('setSecurityArmed', false)" class="bg-slate-700 hover:bg-slate-600 text-xs px-2.5 py-1.5 rounded font-bold">DISARM</button>
                            </div>
                        </div>

                        <div class="flex items-center justify-between bg-slate-900 p-3 rounded-lg">
                            <div>
                                <p class="font-medium text-sm">❄️ AC Ventilation Fan</p>
                                <p id="status-fan" class="text-xs text-cyan-400">OFF [AUTO]</p>
                            </div>
                            <div class="space-x-1">
                                <button onclick="sendRpc('setFan', true)" class="bg-blue-600 hover:bg-blue-500 text-xs px-2.5 py-1.5 rounded font-bold">ON</button>
                                <button onclick="sendRpc('setFan', false)" class="bg-slate-700 hover:bg-slate-600 text-xs px-2.5 py-1.5 rounded font-bold">OFF</button>
                                <button onclick="sendRpc('setAutoFan', true)" class="bg-teal-600 hover:bg-teal-500 text-xs px-2.5 py-1.5 rounded font-bold">AUTO</button>
                            </div>
                        </div>

                        <div class="flex items-center justify-between bg-slate-900 p-3 rounded-lg">
                            <div>
                                <p class="font-medium text-sm">💡 Workspace Lighting</p>
                                <p id="status-light" class="text-xs text-cyan-400">OFF [AUTO]</p>
                            </div>
                            <div class="space-x-1">
                                <button onclick="sendRpc('setLight', true)" class="bg-amber-500 hover:bg-amber-400 text-slate-950 text-xs px-2.5 py-1.5 rounded font-bold">ON</button>
                                <button onclick="sendRpc('setLight', false)" class="bg-slate-700 hover:bg-slate-600 text-xs px-2.5 py-1.5 rounded font-bold">OFF</button>
                                <button onclick="sendRpc('setAutoLight', true)" class="bg-teal-600 hover:bg-teal-500 text-xs px-2.5 py-1.5 rounded font-bold">AUTO</button>
                            </div>
                        </div>
                    </div>
                </div>
            </div>

            <div class="bg-slate-800 p-5 rounded-xl border border-slate-700 lg:col-span-2">
                <h2 class="text-lg font-semibold text-white mb-2">📈 Real-Time Climate Telemetry</h2>
                <canvas id="telemetryChart" height="130"></canvas>
            </div>
        </div>

        <div class="bg-slate-800 p-5 rounded-xl border border-slate-700">
            <div class="flex justify-between items-center mb-3">
                <h2 class="text-lg font-semibold text-white">🔐 Zone 1: Employee RFID Access & Security Logs</h2>
                <span id="z1-time" class="text-xs text-slate-400">Last event: --</span>
            </div>
            <div class="overflow-x-auto">
                <table class="w-full text-left text-sm">
                    <thead class="bg-slate-900 text-slate-400 uppercase text-xs">
                        <tr>
                            <th class="p-3">Time</th>
                            <th class="p-3">Card UID</th>
                            <th class="p-3">Employee Name</th>
                            <th class="p-3">Authorization</th>
                            <th class="p-3">Servo Lock</th>
                        </tr>
                    </thead>
                    <tbody id="rfid-table" class="divide-y divide-slate-700">
                        <tr><td colspan="5" class="p-3 text-slate-500">Type 'tap' or 'hack' in Wokwi Zone 1 Serial Monitor...</td></tr>
                    </tbody>
                </table>
            </div>
        </div>
    </div>

    <script>
        let lastAlarmCount = 0;

        function playAlarmSound() {
            try {
                const ctx = new (window.AudioContext || window.webkitAudioContext)();
                const osc = ctx.createOscillator();
                const gain = ctx.createGain();
                osc.type = 'sawtooth';
                osc.frequency.setValueAtTime(880, ctx.currentTime);
                osc.frequency.setValueAtTime(440, ctx.currentTime + 0.15);
                gain.gain.setValueAtTime(0.15, ctx.currentTime);
                osc.connect(gain);
                gain.connect(ctx.destination);
                osc.start();
                osc.stop(ctx.currentTime + 0.35);
            } catch (e) {}
        }

        const ctx = document.getElementById('telemetryChart').getContext('2d');
        const chart = new Chart(ctx, {
            type: 'line',
            data: {
                labels: [],
                datasets: [
                    { label: 'Temp (°C)', data: [], borderColor: '#fb7185', tension: 0.3 },
                    { label: 'Humidity (%)', data: [], borderColor: '#38bdf8', tension: 0.3 }
                ]
            },
            options: {
                responsive: true,
                scales: { y: { beginAtZero: false, grid: { color: '#334155' } }, x: { grid: { color: '#334155' } } },
                plugins: { legend: { labels: { color: '#e2e8f0' } } }
            }
        });

        // Control endpoints need the X-API-Key header when the server sets API_KEY.
        // The key is asked once and remembered in this browser.
        function getApiKey() { try { return localStorage.getItem('so_api_key') || ''; } catch (e) { return ''; } }
        async function postApi(url, body) {
            const opts = { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-API-Key': getApiKey() } };
            if (body !== undefined) opts.body = JSON.stringify(body);
            let res = await fetch(url, opts);
            if (res.status === 401) {
                const key = prompt('Nhập API key để điều khiển thiết bị:');
                if (key) {
                    try { localStorage.setItem('so_api_key', key); } catch (e) {}
                    opts.headers['X-API-Key'] = key;
                    res = await fetch(url, opts);
                }
            }
            return res;
        }

        async function sendRpc(method, params) {
            await postApi('/api/rpc', { method, params });
            fetchData();
        }

        async function clearAlarms() {
            await postApi('/api/alarms/clear');
            lastAlarmCount = 0;
            fetchData();
        }

        async function fetchData() {
            try {
                const res = await fetch('/api/telemetry/latest');
                const data = await res.json();
                const z2 = data.live.zone2;
                const z1 = data.live.zone1;

                document.getElementById('val-temp').innerText = z2.temperature.toFixed(1) + ' °C';
                document.getElementById('val-hum').innerText = z2.humidity.toFixed(1) + ' %';
                document.getElementById('val-ldr').innerText = z2.light_level;
                document.getElementById('z2-time').innerText = z2.updated_at;
                document.getElementById('z1-time').innerText = 'Last sync: ' + z1.updated_at;

                const pirEl = document.getElementById('val-pir');
                pirEl.innerText = z1.occupied ? '🚨 OCCUPIED' : '✅ VACANT';
                pirEl.className = z1.occupied ? 'text-2xl font-bold text-amber-400 mt-2' : 'text-2xl font-bold text-emerald-400 mt-2';

                document.getElementById('val-sec').innerText = 'Security: ' + (z1.security_armed ? '🛡️ ARMED' : '🔓 DISARMED');
                document.getElementById('status-sec').innerText = 'Status: ' + (z1.security_armed ? '🛡️ ARMED (Active)' : '🔓 DISARMED');

                const af = z2.auto_fan !== undefined ? z2.auto_fan : z2.auto_mode;
                const al = z2.auto_light !== undefined ? z2.auto_light : z2.auto_mode;

                document.getElementById('status-fan').innerText = (z2.fan ? '🟢 ON' : '⚪ OFF') + (af ? ' • 🤖 AUTO' : ' • 🖐️ MANUAL');
                document.getElementById('status-light').innerText = (z2.light ? '🟡 ON' : '⚪ OFF') + (al ? ' • 🤖 AUTO' : ' • 🖐️ MANUAL');

                const banner = document.getElementById('alarm-banner');
                if (data.alarms && data.alarms.length > 0) {
                    banner.classList.remove('hidden');
                    if (data.alarms.length > lastAlarmCount) {
                        playAlarmSound();
                    }
                    lastAlarmCount = data.alarms.length;
                    document.getElementById('alarm-list').innerHTML = data.alarms.map(a =>
                        `<div>[${a.time}] <b>[${a.severity}] ${a.source}:</b> ${a.message}</div>`
                    ).join('');
                } else {
                    banner.classList.add('hidden');
                    lastAlarmCount = 0;
                }

                chart.data.labels = data.history.map(h => h.time);
                chart.data.datasets[0].data = data.history.map(h => h.temp);
                chart.data.datasets[1].data = data.history.map(h => h.hum);
                chart.update('none');

                if (data.access_logs.length > 0) {
                    document.getElementById('rfid-table').innerHTML = data.access_logs.map(log => `
                        <tr>
                            <td class="p-3 font-mono text-xs">${log.time}</td>
                            <td class="p-3 font-mono text-cyan-300">${log.badge}</td>
                            <td class="p-3 font-medium">${log.name}</td>
                            <td class="p-3"><span class="px-2 py-1 rounded text-xs font-bold ${log.status === 'GRANTED' ? 'bg-emerald-900 text-emerald-300' : 'bg-rose-900 text-rose-300'}">${log.status}</span></td>
                            <td class="p-3 text-xs">${log.door}</td>
                        </tr>
                    `).join('');
                }
            } catch (e) {}
        }

        setInterval(fetchData, 500);
        fetchData();
    </script>
</body>
</html>
"""

@app.get("/mobile", response_class=HTMLResponse)
def serve_mobile_app():
    return """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
    <title>Smart Office Mobile</title>
    <script src="https://cdn.tailwindcss.com"></script>
</head>
<body class="bg-black text-white min-h-screen flex flex-col justify-between select-none font-sans pb-16">
    <div class="bg-slate-900 px-5 py-4 border-b border-slate-800 flex justify-between items-center sticky top-0 z-10">
        <div>
            <h1 class="text-lg font-bold text-cyan-400">📱 SmartOffice Companion</h1>
            <p id="m-sync" class="text-[11px] text-slate-400">Syncing...</p>
        </div>
        <button onclick="rpc('setAutoMode', true)" class="px-3 py-1 rounded-full text-xs font-bold bg-teal-600 text-white">Restore All Auto</button>
    </div>

    <div class="p-4 space-y-4">
        <div id="m-alarm" class="hidden bg-rose-950 border-2 border-rose-500 rounded-2xl p-3.5 animate-pulse">
            <div class="flex justify-between items-center mb-1">
                <span class="text-xs font-extrabold text-rose-300 uppercase">🚨 SECURITY / HAZARD ALARM</span>
                <button onclick="clearAlarms()" class="bg-rose-600 text-white text-[10px] font-bold px-2.5 py-1 rounded">CLEAR</button>
            </div>
            <p id="m-alarm-txt" class="text-xs text-rose-200 font-mono"></p>
        </div>

        <div class="bg-slate-900 border border-slate-800 rounded-2xl p-4 flex items-center justify-between">
            <div>
                <p class="text-xs text-slate-400 uppercase">Zone 1 Meeting Room</p>
                <p id="m-pir" class="text-xl font-bold text-emerald-400 mt-0.5">✅ VACANT</p>
            </div>
            <div class="text-right">
                <p class="text-xs text-slate-400">Last Staff Entry</p>
                <p id="m-badge" class="text-xs font-bold text-cyan-300">None</p>
            </div>
        </div>

        <div class="grid grid-cols-3 gap-3">
            <div class="bg-slate-900 border border-slate-800 rounded-2xl p-3 text-center">
                <p class="text-[10px] text-slate-400 uppercase">Temp</p>
                <p id="m-temp" class="text-xl font-bold text-rose-400 mt-1">--°C</p>
            </div>
            <div class="bg-slate-900 border border-slate-800 rounded-2xl p-3 text-center">
                <p class="text-[10px] text-slate-400 uppercase">Humidity</p>
                <p id="m-hum" class="text-xl font-bold text-sky-400 mt-1">--%</p>
            </div>
            <div class="bg-slate-900 border border-slate-800 rounded-2xl p-3 text-center">
                <p class="text-[10px] text-slate-400 uppercase">Brightness</p>
                <p id="m-ldr" class="text-xl font-bold text-amber-400 mt-1">--</p>
            </div>
        </div>

        <div class="grid grid-cols-2 gap-3">
            <div class="p-4 rounded-2xl border border-slate-800 bg-slate-900">
                <div class="flex justify-between items-center mb-2">
                    <span class="text-xl">❄️</span>
                    <button onclick="rpc('setAutoFan', true)" class="text-[10px] bg-teal-700 px-2 py-0.5 rounded font-bold">AUTO</button>
                </div>
                <p class="font-bold text-sm">AC Ventilation</p>
                <p id="m-fan-txt" class="text-xs text-cyan-400 mt-0.5 mb-2">OFF [AUTO]</p>
                <button onclick="toggleFan()" class="w-full py-1.5 rounded bg-blue-600 text-xs font-bold">Toggle Manual</button>
            </div>

            <div class="p-4 rounded-2xl border border-slate-800 bg-slate-900">
                <div class="flex justify-between items-center mb-2">
                    <span class="text-xl">💡</span>
                    <button onclick="rpc('setAutoLight', true)" class="text-[10px] bg-teal-700 px-2 py-0.5 rounded font-bold">AUTO</button>
                </div>
                <p class="font-bold text-sm">Office Lights</p>
                <p id="m-light-txt" class="text-xs text-cyan-400 mt-0.5 mb-2">OFF [AUTO]</p>
                <button onclick="toggleLight()" class="w-full py-1.5 rounded bg-amber-500 text-slate-950 text-xs font-bold">Toggle Manual</button>
            </div>
        </div>

        <button onclick="toggleSec()" id="btn-sec" class="w-full py-3 rounded-2xl border border-slate-700 bg-slate-900 font-bold text-sm">
            🛡️ After-Hours Alarm: DISARMED
        </button>
    </div>

    <script>
        let fanState = false, lightState = false, secState = false;
        // Control endpoints need the X-API-Key header when the server sets API_KEY.
        function getApiKey() { try { return localStorage.getItem('so_api_key') || ''; } catch (e) { return ''; } }
        async function postApi(url, body) {
            const opts = { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-API-Key': getApiKey() } };
            if (body !== undefined) opts.body = JSON.stringify(body);
            let res = await fetch(url, opts);
            if (res.status === 401) {
                const key = prompt('Nhập API key để điều khiển thiết bị:');
                if (key) {
                    try { localStorage.setItem('so_api_key', key); } catch (e) {}
                    opts.headers['X-API-Key'] = key;
                    res = await fetch(url, opts);
                }
            }
            return res;
        }
        async function rpc(method, params) {
            await postApi('/api/rpc', {method, params});
            sync();
        }
        async function clearAlarms() { await postApi('/api/alarms/clear'); sync(); }
        function toggleFan() { rpc('setFan', !fanState); }
        function toggleLight() { rpc('setLight', !lightState); }
        function toggleSec() { rpc('setSecurityArmed', !secState); }

        async function sync() {
            try {
                const res = await fetch('/api/telemetry/latest');
                const d = await res.json();
                const z2 = d.live.zone2, z1 = d.live.zone1;
                fanState = z2.fan; lightState = z2.light; secState = z1.security_armed;

                document.getElementById('m-sync').innerText = 'Live • ' + z2.updated_at;
                document.getElementById('m-temp').innerText = z2.temperature.toFixed(1) + '°C';
                document.getElementById('m-hum').innerText = z2.humidity.toFixed(0) + '%';
                document.getElementById('m-ldr').innerText = z2.light_level;
                document.getElementById('m-pir').innerText = z1.occupied ? '🚨 OCCUPIED' : '✅ VACANT';
                document.getElementById('m-badge').innerText = z1.last_employee;

                const af = z2.auto_fan !== undefined ? z2.auto_fan : z2.auto_mode;
                const al = z2.auto_light !== undefined ? z2.auto_light : z2.auto_mode;
                document.getElementById('m-fan-txt').innerText = (fanState ? '🟢 ON' : '⚪ OFF') + (af ? ' [AUTO]' : ' [MANUAL]');
                document.getElementById('m-light-txt').innerText = (lightState ? '🟡 ON' : '⚪ OFF') + (al ? ' [AUTO]' : ' [MANUAL]');

                const secBtn = document.getElementById('btn-sec');
                secBtn.innerText = secState ? '🛡️ After-Hours Alarm: ARMED (Tap to Disarm)' : '🔓 After-Hours Alarm: DISARMED (Tap to Arm)';
                secBtn.className = secState ? 'w-full py-3 rounded-2xl border border-rose-500 bg-rose-950 text-rose-300 font-bold text-sm' : 'w-full py-3 rounded-2xl border border-slate-700 bg-slate-900 font-bold text-sm';

                const alBanner = document.getElementById('m-alarm');
                if (d.alarms && d.alarms.length > 0) {
                    alBanner.classList.remove('hidden');
                    document.getElementById('m-alarm-txt').innerText = d.alarms[0].message;
                } else {
                    alBanner.classList.add('hidden');
                }
            } catch (e) {}
        }
        setInterval(sync, 500);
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