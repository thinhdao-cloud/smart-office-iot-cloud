# 🏢 Smart Office IoT System — Project Plan & Team Handoff (`docs/PLAN.md`)
**Course:** Embedded System Design (*Thiết kế Hệ thống Nhúng*) — Topic 10  
**Topic:** *Phát triển hệ thống Smart Office dựa trên ThingsBoard (Reverse-Engineered Architecture)*  
**Deliverables Covered:** Cloud IoT Platform + Embedded (`ESP32-S3`) + Web App + Native Mobile App (`.apk` & iOS PWA) + Windows Desktop App + AI-Augmented SDLC Report.

---

## 1. Repository Folder Structure & File Mapping
Every folder in our GitHub repository maps directly to a course rubric requirement:

```text
smart-office-repo/
├── firmware/
│   ├── room1-door/          # Zone 1 Wokwi (ESP32-S3 + MFRC522 RFID + SSD1306 OLED + PIR + Servo + Buzzer)
│   │   ├── sketch.ino
│   │   ├── diagram.json
│   │   └── libraries.txt
│   └── room2-office/        # Zone 2 Wokwi (ESP32-S3 + DHT22 + LDR + AC Fan Relay LED + Light Relay LED)
│       ├── sketch.ino
│       ├── diagram.json
│       └── libraries.txt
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
│   ├── mobile.html          # Extracted Mobile PWA UI (for iPhone Safari "Add to Home Screen")
│   └── desktop_app.py       # Native Windows Tkinter Desktop Control Center
├── infra/
│   └── docker-compose.yml   # Containerized deployment & ThingsBoard CE reference setup
└── docs/
    └── PLAN.md              # This Master Handoff & Architecture Guide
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
* **Zone 1 (Entrance & Meeting Room):** `[PASTE_YOUR_WOKWI_ZONE_1_SHARE_LINK_HERE]`
* **Zone 2 (Main Office Workspace):** `[PASTE_YOUR_WOKWI_ZONE_2_SHARE_LINK_HERE]`

### Zone 1: Entrance & Meeting Room (`firmware/room1-door/`)
| Component | ESP32-S3 Pin | Engineering Notes |
| :--- | :--- | :--- |
| **MFRC522 RFID (SPI)** | `SCK: 4`, `MISO: 5`, `MOSI: 6`, `SS: 7`, `RST: 8` | Uses safe GPIOs to avoid ESP32-S3 GPIO 11–13 Octal SPI Flash conflict |
| **SSD1306 OLED (I2C)** | `SDA: 15`, `SCL: 16` | I2C Address `0x3C` (Displays Access Status & Room State) |
| **PIR Motion Sensor** | `GPIO 1` | Digital Input (`HIGH` = Meeting Room Occupied) |
| **Piezo Buzzer** | `GPIO 2` | Audio feedback on badge swipe & security alert |
| **SG90 Servo Door Lock** | `GPIO 18` | Custom microsecond pulse driver (`0°` Locked, `90°` Unlocked) |

* **Zone 1 Serial Monitor Test Commands (Type in Wokwi Serial Monitor):**
  * `tap` $\rightarrow$ Authorized Card `01020304` (*Finn - Lead Embedded Eng*) $\rightarrow$ Unlocks Door + Logs Attendance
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

### A. Deploying the Cloud Server 24/7 on Render.com (Teammate 2)
1. Sign in to [Render.com](https://render.com) using GitHub and click **New +** $\rightarrow$ **Web Service**.
2. Connect this GitHub repository:
   * **Root Directory:** `backend`
   * **Build Command:** `pip install -r requirements.txt`
   * **Start Command:** `python server.py`
3. Click **Create Web Service** (Free Tier). Copy the live URL (e.g., `https://smart-office-iot-cloud.onrender.com`).

### B. Running the Windows Desktop App (`web/desktop_app.py`)
1. Open `web/desktop_app.py` and set **Line 9** to our Render URL (or `http://localhost:8000` if testing locally):
   ```python
   API_BASE = "https://smart-office-iot-cloud.onrender.com"
   ```
2. Run in terminal:
   ```bash
   python web/desktop_app.py
   ```

### C. Installing the Mobile App on Android & iPhone (Teammate 3)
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

---

## 6. Division of Responsibilities While Finn is Away

* **Teammate 2 (Cloud Deployment & Official ThingsBoard Reference):**
  1. Deploy `backend/server.py` to Render.com and share the live `https://...onrender.com` URL in the group chat.
  2. Create a free account at [thingsboard.cloud](https://thingsboard.cloud), create a reference device, and take screenshots of its Rule Chain and Swagger UI for **Chapter 2 (Reverse Engineering)** of our report.
  3. *(Optional)* Paste your `TB_CLOUD_TOKEN` into `server.py` so our custom server forwards live telemetry to `thingsboard.cloud` simultaneously for a side-by-side demo during the defense.

* **Teammate 3 (Client Polish, Attendance CSV & Documentation):**
  1. Update `EMPLOYEE_DIRECTORY` in `backend/server.py` with our real full names and student IDs.
  2. Test the native Android `.apk` / iOS app, Windows Desktop App (`desktop_app.py`), and the **Export RFID Excel (`.CSV`)** button.
  3. Compile the **Main Project Report (Word + Slides)** and the **AI-Augmented SDLC Methodology Report** using the 7 Engineering Log entries below.

---

## 7. AI-Augmented SDLC Engineering Log (Include in AI Methodology Report)
Use these **7 real hardware/software engineering issues** we diagnosed and resolved as proof of human-in-the-loop verification:

| Log ID | SDLC Phase | Subsystem | Initial AI / System Issue Detected | Engineering Root Cause & Resolution |
| :--- | :--- | :--- | :--- | :--- |
| **PL-01** | Phase 3 (Firmware) | Zone 1 ESP32-S3 SPI | MFRC522 failed to initialize on standard GPIOs 11–13 | GPIOs 11–13 are reserved for internal Octal SPI Flash on ESP32-S3. Remapped hardware SPI to GPIOs `4, 5, 6, 7, 8`. |
| **PL-02** | Phase 3 (Firmware) | Zone 1 Servo Driver | `ESP32Servo` library caused timer conflict with buzzer/MQTT | Replaced external servo library with a deterministic microsecond pulse driver (`moveServo(angle)`) on `GPIO 18`. |
| **PL-03** | Phase 3 (Firmware) | Zone 2 DHT22 | Checksum/timing timeouts during active Wi-Fi transmission | Implemented an interrupt-safe (`noInterrupts()`) pulse-width ratio reader with a 20ms start signal on `GPIO 4`. |
| **PL-04** | Phase 3 (Integration) | Wokwi $\leftrightarrow$ FastAPI | Background browser tab throttling delayed RPC visual feedback | Added immediate event-driven MQTT publishing (`<150ms`) on ESP32 and **Optimistic State Synchronization** (`qos=1, retain=True`) in FastAPI. |
| **PL-05** | Phase 3 (Database) | SQLite Persistence | `OperationalError: no such column: employee_name` after schema upgrade | Added automated non-destructive `ALTER TABLE` schema migration inside `init_db()`. |
| **PL-06** | Phase 3 (Rule Engine) | Overheat Hazard Rule | Forcing `setFan(true)` locked Zone 2 in Manual Mode permanently | Changed emergency rule action to `setAutoFan(true)` + `fan=true` so cooling automatically turns off once temperature drops below $28^\circ\text{C}$. |
| **PL-07** | Phase 4 (Verification) | Zone 2 State Machine | Toggling Office Lights manually disabled automatic AC Fan control | Decoupled single `autoMode` boolean into independent `autoFan` and `autoLight` finite state machines across Firmware, Backend, Web, Desktop, and Flutter Mobile. |