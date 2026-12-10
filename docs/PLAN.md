```markdown
# 🏢 Smart Office IoT System (Topic 10 – Reverse-Engineered ThingsBoard)

## 1. System Overview & Rubric Deliverables
Built for **Embedded System Design – Topic 10** (*Hệ thống tích hợp: web + mobile + nhúng + desktop*), this project reverse-engineers the core communication and rule-engine architecture of ThingsBoard Community Edition into a custom, lightweight Python platform (**Mini-ThingsBoard**) deployed on Render Cloud.

* **Live Cloud URL (Render):** `https://smart-office-iot-cloud.onrender.com`
* **Embedded (`firmware/`):** 2x ESP32-S3 Nodes (Zone 1 Entrance & Zone 2 Workspace) running non-blocking edge automation over MQTT.
* **Cloud IoT Core (`backend/server.py`):** FastAPI + Paho-MQTT + SQLite/PostgreSQL + Active Rule Engine + Firebase Cloud Messaging (FCM).
* **Web Admin Dashboard (`/`):** Real-time Chart.js telemetry, decoupled Fan/Light RPC controls, flashing alarm banner + Web Audio siren, and one-click `.CSV` export.
* **Mobile App (`mobile_app/` & `/mobile`):** Native Flutter Android APK (`SmartOffice_Android.apk`) with **FCM lock-screen push notifications**, haptic feedback, and in-app alarm dialogs, plus a responsive `/mobile` PWA fallback.
* **Desktop App (`desktop/desktop_app.py`):** Native Windows Tkinter Control Center with persisted settings (`~/.smartoffice_desktop.json`), `/api/health` tester, **Windows 10/11 toast notifications (`winotify`)**, and an **in-memory WAV siren**.

---

## 2. Repository Structure

```text
smart-office-iot-cloud/
├── backend/
│   ├── server.py               # Custom Mini-ThingsBoard Core, Rule Engine, FCM & Web/Mobile UI
│   ├── requirements.txt        # fastapi, uvicorn, paho-mqtt, pydantic, psycopg, firebase-admin
│   ├── mock_nodes.py           # Interactive MQTT simulator (tests system without Wokwi)
│   ├── Dockerfile              # Container build definition
│   ├── test_server_api.py      # REST API & rule engine unit tests
│   └── test_mqtt_security.py   # MQTT TLS/auth configuration tests
├── desktop/
│   ├── desktop_app.py          # Tkinter Desktop Control Center (winotify + WAV siren + Settings)
│   └── test_desktop_app.py     # Desktop API client & config unit tests
├── firmware/
│   ├── room1-door/             # Zone 1 (ESP32-S3): RFID, OLED, PIR, Servo, Buzzer
│   └── room2-office/           # Zone 2 (ESP32-S3): DHT22, LDR, Fan & Light Relays
├── mobile_app/
│   ├── lib/main.dart           # Flutter app (HTTP telemetry/RPC + Firebase Messaging)
│   ├── pubspec.yaml            # Flutter dependencies (http, firebase_core, firebase_messaging)
│   └── SmartOffice_Android.apk # Pre-built Android arm64 APK
├── web/
│   ├── index.html              # Reference Web Admin Dashboard UI
│   └── web_mobile.html         # Reference Mobile Companion Web UI
├── infra/
│   ├── docker-compose.yml      # Local Mini-ThingsBoard + ThingsBoard CE reference container
│   └── .env.example            # Optional backend environment variables
├── docs/
│   ├── PLAN.md                 # This master architecture, pinout & handoff guide
│   └── E10_MQTT_SECURITY_PLAN.md # Optional HiveMQ Cloud TLS migration guide
└── .github/workflows/
    ├── ci.yml                  # Automated pytest + Flutter analyze checks
    └── build-mobile-apk.yml    # Automated Android APK build workflow

```

---

## 3. Hardware Pinout (ESP32-S3 / Wokwi)

### Zone 1: Entrance & Meeting Room (`firmware/room1-door/`)

| Component | ESP32-S3 Pin | Notes |
| --- | --- | --- |
| **MFRC522 RFID (SPI)** | SCK: `4`, MISO: `5`, MOSI: `6`, SDA/SS: `7`, RST: `8` | Avoids GPIO 11–13 (ESP32-S3 Octal Flash conflict) |
| **SSD1306 OLED (I2C)** | SDA: `15`, SCL: `16` | I2C Address `0x3C` |
| **PIR Motion Sensor** | `GPIO 1` | Digital Input (`HIGH` = Occupied) |
| **Active Buzzer** | `GPIO 2` | Audio feedback on badge swipe |
| **SG90 Servo Lock** | `GPIO 18` | Custom microsecond pulse driver (avoids FreeRTOS timer deadlock) |

* **Wokwi Serial Monitor Test Commands (Zone 1):**
* `tap` → Authorized Card `01020304` (Member 1)
* `tap2` → Authorized Card `11223344` (Member 2)
* `tap3` → Authorized Card `55667788` (Member 3)
* `hack` → Unauthorized Card `DEADBEEF` (**Triggers Security Alarm**)



### Zone 2: Main Office Workspace (`firmware/room2-office/`)

| Component | ESP32-S3 Pin | Notes |
| --- | --- | --- |
| **DHT22 Sensor** | `GPIO 4` | Custom `noInterrupts()` pulse-ratio reader |
| **LDR Light Sensor** | `GPIO 1` | ADC1 Analog Input (`> 2000` = Dark → Auto Light ON) |
| **Light Relay (Yellow LED)** | `GPIO 6` | Independent `autoLight` state machine |
| **AC Fan Relay (Blue LED)** | `GPIO 7` | Independent `autoFan` state machine (`> 28.0°C` = ON; `> 35.0°C` = Overheat Alarm) |

---

## 4. MQTT, REST API & Alerting Contracts

### MQTT Transport Layer

* **Default Broker:** `broker.hivemq.com:1883` (configurable for TLS on port `8883` via `MQTT_*` env vars)
* **Telemetry Topic:** `finn_smart_office/v1/devices/me/telemetry`
* **RPC Command Topic:** `finn_smart_office/v1/devices/me/rpc/request/1` (QoS `1`, `retain=True`)

### REST API Endpoints (`backend/server.py`)

| Method & Route | Auth (`X-API-Key`) | Purpose |
| --- | --- | --- |
| `GET /api/telemetry/latest` | Public | Returns `live` state, last 15 climate rows, last 8 RFID logs, and top 5 active alarms |
| `POST /api/rpc` | Optional (`API_KEY`) | Sends `setFan`, `setLight`, `setAutoFan`, `setAutoLight`, `setAutoMode`, or `setSecurityArmed` |
| `POST /api/alarms/clear` | Optional (`API_KEY`) | Marks all active Rule Engine alarms as acknowledged (`active = 0`) |
| `GET /api/health` | Public | Liveness probe: returns DB status, `mqtt_connected`, TLS/auth flags, uptime, and server time |
| `GET /api/export/csv` | Public | Downloads full RFID attendance log as `smart_office_attendance.csv` |

### Active Rule Engine & Multi-Platform Alerts

1. **Overheat Hazard (`CRITICAL`):** Zone 2 `temperature > 35.0°C` (20s anti-spam cooldown) → engages `setAutoFan(true)` + triggers alarm.
2. **Unauthorized Badge (`SECURITY`):** Zone 1 RFID `access != "GRANTED"` → keeps door locked + triggers alarm.
3. **After-Hours Intrusion (`INTRUSION`):** Zone 1 `occupied == true` while `security_armed == true` (15s cooldown) → triggers alarm.

When `trigger_alarm()` fires:

* **Web (`/`):** Displays flashing red banner + plays Web Audio sawtooth siren (tracks `lastAlarmId`).
* **Desktop (`desktop_app.py`):** Displays red banner, fires a native Windows toast (`winotify`), and plays a 2-tone in-memory WAV siren (`winsound.SND_MEMORY`) on every new alarm ID.
* **Mobile (`SmartOffice_Android.apk`):** Receives a **Firebase Cloud Messaging (FCM)** high-priority push on topic `smart_office_alarms` (rings on lock screen even when closed), plus in-app red `AlertDialog` and heavy haptic vibration when open.

---

## 5. Cloud Deployment & Environment Variables (Render)

* **Render Root Directory:** `backend`
* **Build Command:** `pip install -r requirements.txt`
* **Start Command:** `python server.py`

| Environment Variable | Default | Purpose |
| --- | --- | --- |
| `FIREBASE_SERVICE_ACCOUNT_JSON` | *(empty)* | Firebase Admin SDK private key JSON (enables Android FCM lock-screen pushes) |
| `FCM_TOPIC` | `smart_office_alarms` | FCM topic subscribed to by the Flutter mobile app |
| `DATABASE_URL` | *(empty → SQLite)* | Optional PostgreSQL URL for persistence across Render restarts |
| `API_KEY` | *(empty → off)* | Optional shared secret required in `X-API-Key` header for `/api/rpc` and `/api/alarms/clear` |
| `TZ_OFFSET_HOURS` | `7` | Local timezone offset for timestamps (Vietnam UTC+7) |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` | *(empty → off)* | Optional Telegram Bot alert channel |
| `MQTT_BROKER` / `MQTT_PORT` / `MQTT_USE_TLS` / `MQTT_USERNAME` / `MQTT_PASSWORD` / `MQTT_TOPIC_PREFIX` | HiveMQ public defaults | Optional private broker / HiveMQ Cloud TLS settings |

*(Never commit `FIREBASE_SERVICE_ACCOUNT_JSON` or `.env` secrets to GitHub—configure them strictly in **Render Dashboard → Environment**.)*

---

## 6. How to Run & Test

### 1. Run Backend Locally

```bash
pip install -r backend/requirements.txt
python backend/server.py

```

* Web Dashboard: `http://localhost:8000`
* Mobile Web UI: `http://<YOUR_WIFI_IP>:8000/mobile`

### 2. Simulate Hardware Without Wokwi

```bash
python backend/mock_nodes.py

```

Type `tap`, `hack`, `fire`, `cool`, `dark`, or `pir` in the terminal to trigger live telemetry and alarms across all connected clients.

### 3. Run the Windows Desktop App

```bash
python -m pip install winotify
python desktop/desktop_app.py

```

* Click **⚙️ Settings** in the top-right to switch between your Render URL and `http://localhost:8000`, set an `API_KEY`, or test `/api/health`. Settings persist in `~/.smartoffice_desktop.json`.

### 4. Mobile App (Android)

* Install `mobile_app/SmartOffice_Android.apk` on Android, open it once, and tap **Allow** on the notification permission prompt so it subscribes to `smart_office_alarms`.
* Use the top-right **⚙️** icon to change the server URL anytime.

### 5. Run Automated Tests

```bash
pytest backend/test_server_api.py backend/test_mqtt_security.py desktop/test_desktop_app.py

```

---
