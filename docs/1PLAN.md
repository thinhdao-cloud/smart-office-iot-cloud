# 🏢 Smart Office IoT System — Project Plan & Team Handoff (`docs/1PLAN.md`)
**Course:** Embedded System Design (*Thiết kế Hệ thống Nhúng*) — Topic 10  
**Topic:** *Phát triển hệ thống Smart Office dựa trên ThingsBoard (Reverse-Engineered Architecture)*  
**Deliverables Covered:** Cloud IoT Platform + Embedded (`ESP32-S3`) + Web App + Native Mobile App (`.apk` & iOS PWA) + Windows Desktop App + AI-Augmented SDLC Report.

---

## 1. Repository Folder Structure & File Mapping
Every folder in our GitHub repository maps directly to a course rubric requirement:

```text
smart-office-repo/
├── firmware/
│   ├── room1-door/          # Zone 1 (ESP32-S3 + MFRC522 RFID + SSD1306 OLED + PIR + Servo + Buzzer)
│   │   ├── Wokwi/           # Source of truth: sketch.ino, diagram.json, libraries.txt
│   │   └── src/, include/   # Old PlatformIO port (not yet synced with sketch.ino)
│   └── room2-office/        # Zone 2 (ESP32-S3 + DHT22 + LDR + AC Fan Relay LED + Light Relay LED)
│       ├── Wokwi/           # Source of truth: sketch.ino, diagram.json, libraries.txt
│       └── src/, include/   # Old PlatformIO port (not yet synced with sketch.ino)
├── backend/
│   ├── server.py            # Custom Reverse-Engineered "Mini-ThingsBoard" (FastAPI + SQLite + MQTT + Rule Engine)
│   ├── mock_nodes.py        # Automated MQTT Hardware Simulator (for testing without Wokwi open)
│   └── requirements.txt     # fastapi, uvicorn, paho-mqtt, pydantic
├── mobile_app/              # Native Flutter Mobile App (Compiles to Android .apk via FlutLab.io)
│   ├── pubspec.yaml
│   └── lib/
│       └── main.dart
├── web/
│   ├── index.html           # Extracted Admin Web Dashboard UI (Chart.js + RPC + CSV Export)
│   └── web_mobile.html      # Extracted Mobile PWA UI (for iPhone Safari "Add to Home Screen")
├── desktop/
│   └── desktop_app.py       # Native Windows Tkinter Desktop Control Center
├── infra/
│   └── docker-compose.yml   # Containerized deployment & ThingsBoard CE reference setup
└── docs/
    ├── 1PLAN.md             # This Master Handoff & Architecture Guide
    ├── EPICS.md             # Work breakdown & status per epic
    └── archive/             # Superseded plans (ThingsBoard Cloud direction)
```

---

## 2. System Architecture & Reverse-Engineered "Mini-ThingsBoard" Mapping
Per the instructor's requirement, we did **not** rely solely on a black-box SaaS. Instead, we reverse-engineered ThingsBoard's core architecture and implemented our own custom platform in `backend/server.py`, hosted 24/7 on **Render.com**:

| Section in `server.py` | Architectural Role | Official ThingsBoard Equivalent | Rubric Deliverable |
| :--- | :--- | :--- | :--- |
| **Section 1: Config & Topics** | Namespace & Device Routing | Device Profile & MQTT Transport Topics (`v1/devices/me/...`) | **Server Cloud / IoT Core** |
| **Section 2: SQLite Database** | Time-Series & Audit Storage | ThingsBoard DAO Layer (PostgreSQL / Cassandra) | **Server Cloud / IoT Core** |
| **Section 2.5: Rule Engine** | Automated Hazard & Security Logic | ThingsBoard Rule Chain Engine (Threshold & Intrusion Alarms) | **Server Cloud / IoT Core** |
| **Section 3: MQTT Transport** | Telemetry Ingestion & RPC Push | ThingsBoard MQTT Transport Service (`broker.hivemq.com`) | **Bridges to Nhúng (ESP32-S3)** |
| **Section 4: REST API** | Multi-Client HTTP JSON Bridge | ThingsBoard Swagger REST API (`/api/plugins/telemetry/...`) | **Powers Web, Mobile & Desktop** |
| **Section 5: Built-in UI** | Responsive Frontend Views | ThingsBoard Angular Web UI (`ui-ngx`) | **Web App (`/`) & iOS PWA (`/mobile`)** |

---

## 3. Hardware Pinout & Wokwi Simulation Guide (`ESP32-S3`)

### 🔗 Live Wokwi Simulation Links
* **Zone 1 (Entrance & Meeting Room):** `https://wokwi.com/projects/479794303950601217`
* **Zone 2 (Main Office Workspace):** `https://wokwi.com/projects/479794624151188481`

### Zone 1: Entrance & Meeting Room (`firmware/room1-door/`)
| Component | ESP32-S3 Pin | Engineering Notes |
| :--- | :--- | :--- |
| **MFRC522 RFID (SPI)** | `SCK: 4`, `MISO: 5`, `MOSI: 6`, `SS: 7`, `RST: 8` | Uses safe GPIOs to avoid ESP32-S3 GPIO 11–13 Octal SPI Flash conflict |
| **SSD1306 OLED (I2C)** | `SDA: 15`, `SCL: 16` | I2C Address `0x3C` (Displays Access Status & Room State) |
| **PIR Motion Sensor** | `GPIO 1` | Digital Input (`HIGH` = Meeting Room Occupied) |
| **Piezo Buzzer** | `GPIO 2` | Audio feedback on badge swipe & security alert |
| **SG90 Servo Door Lock** | `GPIO 18` | Custom microsecond pulse driver (`0°` Locked, `90°` Unlocked) |

* **Zone 1 Serial Monitor Test Commands (Type in Wokwi Serial Monitor):**
  * `tap` $\rightarrow$ Authorized Card `01020304` (*Member 1 - Lead Embedded Eng*) $\rightarrow$ Unlocks Door + Logs Attendance
  * `tap2` $\rightarrow$ Authorized Card `11223344` (*Member 2 - Cloud Architect*) $\rightarrow$ Unlocks Door + Logs Attendance
  * `tap3` $\rightarrow$ Authorized Card `55667788` (*Member 3 - Client Developer*) $\rightarrow$ Unlocks Door + Logs Attendance
  * `hack` $\rightarrow$ Unauthorized Card `DEADBEEF` $\rightarrow$ Keeps Door Locked + Triggers Red Security Alarm!

### Zone 2: Main Office Workspace (`firmware/room2-office/`)
| Component | ESP32-S3 Pin | Engineering Notes |
| :--- | :--- | :--- |
| **DHT22 Climate Sensor** | `GPIO 4` | Custom interrupt-safe pulse-width ratio driver |
| **LDR Light Sensor** | `GPIO 1` | Analog Input (`> 2000` = Dark $\rightarrow$ Auto Light turns ON) |
| **Office Light (Yellow LED)** | `GPIO 6` | Controlled by independent `autoLight` state machine |
| **AC Fan (Blue LED)** | `GPIO 7` | Controlled by independent `autoFan` state machine (`> 28.0°C` = ON) |

---

## 4. Communication Contracts (MQTT & REST API)

### MQTT Topics (Public Cloud Broker: `broker.hivemq.com:1883`)
* **Telemetry Topic (ESP32 $\rightarrow$ Server):** `finn_smart_office/v1/devices/me/telemetry`
* **RPC Command Topic (Server $\rightarrow$ ESP32):** `finn_smart_office/v1/devices/me/rpc/request/+`

### REST API Endpoints (`backend/server.py`)
* `GET /api/telemetry/latest` $\rightarrow$ Returns live Zone 1 & Zone 2 states, last 15 climate readings, last 8 RFID logs, and active Rule Engine alarms.
* `POST /api/rpc` $\rightarrow$ Sends remote commands. JSON payload:
  ```json
  {
    "method": "setFan" | "setLight" | "setAutoFan" | "setAutoLight" | "setAutoMode" | "setSecurityArmed",
    "params": true | false
  }
  ```
* `POST /api/alarms/clear` $\rightarrow$ Acknowledges and clears all active alarms across Web, Mobile, and Desktop.
* `GET /api/export/csv` $\rightarrow$ Downloads the complete SQLite RFID attendance table as an Excel-ready `.csv` file.

---

## 5. Step-by-Step Guide: How Teammates Run & Deploy Everything

### A. Deploying the Cloud Server 24/7 on Render.com 
1. Sign in to [Render.com](https://render.com) using GitHub and click **New +** $\rightarrow$ **Web Service**.
2. Connect this GitHub repository:
   * **Root Directory:** `backend`
   * **Build Command:** `pip install -r requirements.txt`
   * **Start Command:** `python server.py`
3. Click **Create Web Service** (Free Tier). Copy the live URL (e.g., `https://smart-office-iot-cloud.onrender.com`).

### B. Running the Windows Desktop App (`desktop/desktop_app.py`)
1. Open `desktop/desktop_app.py` and set the **`API_BASE`** line to our Render URL (or `http://localhost:8000` if testing locally):
   ```python
   API_BASE = "https://smart-office-iot-cloud.onrender.com"
   ```
2. Run in terminal:
   ```bash
   python desktop/desktop_app.py
   ```

### C. Installing the Mobile App on Android & iPhone 
* **For Android Phones (Native Flutter `.apk`):**
  1. Go to [FlutLab.io](https://flutlab.io/), create a project, and paste `mobile_app/pubspec.yaml` and `mobile_app/lib/main.dart`.
  2. Click **Build** $\rightarrow$ **Build Android APK** (select **`android-arm64`** for modern Android phones like Samsung S20 FE, or **`android-all`** for universal support).
  3. Scan the QR code to download and install the `.apk`. Tap the **⚙️ Gear Icon** inside the app and enter our Render URL.
* **For iPhones / iOS (Safari Standalone Home Screen App):**
  1. Since Apple blocks direct unsigned file installs without a paid $99 developer account, open **Safari** on the iPhone and navigate to `https://YOUR-RENDER-URL.onrender.com/mobile`.
  2. Tap the **Share** button (bottom center) $\rightarrow$ **Add to Home Screen**. It installs as a standalone full-screen iOS app icon with no browser bars.

### D. Testing Without Wokwi Open (`backend/mock_nodes.py`)
If no one has the Wokwi browser tabs open, run:
```bash
python backend/mock_nodes.py
```
This script publishes realistic sensor telemetry every 3 seconds and lets you type `tap`, `hack`, `fire`, `cool`, or `pir` in the terminal to test all alarms and dashboards.
