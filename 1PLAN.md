# 🏢 Smart Office IoT System (Topic 10 - Reverse-Engineered ThingsBoard)

## 1. System Architecture & Rubric Deliverables
- **Embedded (`firmware/`):** 2x ESP32-S3 Nodes (Zone 1 Entrance & Zone 2 Workspace) communicating via MQTT (`broker.hivemq.com`).
- **Cloud Server (`backend/server.py`):** Custom Reverse-Engineered "Mini-ThingsBoard" built with FastAPI + SQLite + Active Rule Engine.
- **Web App (`/`):** Real-time Admin Dashboard (Chart.js, Decoupled RPC Controls, Flashing Alarm Banner, CSV Attendance Export).
- **Mobile App (`/mobile`):** Smartphone Companion PWA & Flutter Native Client.
- **Desktop App (`web/desktop_app.py`):** Native Windows Tkinter Control Center with audio/visual alarm sync.

---

## 2. Hardware Pinout (Wokwi ESP32-S3)

### Zone 1: Entrance & Meeting Room (`firmware/room1-door/`)
| Component | ESP32-S3 Pin | Notes |
| :--- | :--- | :--- |
| **MFRC522 RFID (SPI)** | SCK: `4`, MISO: `5`, MOSI: `6`, SDA/SS: `7`, RST: `8` | Hardware SPI (avoids GPIO 11-13 Octal Flash conflict) |
| **SSD1306 OLED (I2C)** | SDA: `15`, SCL: `16` | I2C Address `0x3C` |
| **PIR Motion Sensor** | `GPIO 1` | Digital Input (`HIGH` = Occupied) |
| **Buzzer** | `GPIO 2` | Audio feedback on badge swipe |
| **Servo Door Lock** | `GPIO 18` | Custom microsecond pulse driver |

* **Serial Monitor Test Commands (Zone 1):**
  - Type `tap` -> Simulates Authorized Card `01020304` (Member 1)
  - Type `tap2` -> Simulates Authorized Card `11223344` (Member 2)
  - Type `tap3` -> Simulates Authorized Card `55667788` (Member 3)
  - Type `hack` -> Simulates Unauthorized Card `DEADBEEF` (Triggers Security Alarm!)

### Zone 2: Main Office Workspace (`firmware/room2-office/`)
| Component | ESP32-S3 Pin | Notes |
| :--- | :--- | :--- |
| **DHT22 Sensor** | `GPIO 4` | Custom interrupt-safe pulse ratio driver |
| **LDR Light Sensor** | `GPIO 1` | Analog Input (`> 2000` = Dark -> Auto Light ON) |
| **Light Relay (Yellow LED)** | `GPIO 6` | Independent `autoLight` state machine |
| **AC Fan Relay (Blue LED)** | `GPIO 7` | Independent `autoFan` state machine (`> 28.0°C` = ON) |

---

## 3. MQTT & REST API Interface Contracts

- **MQTT Broker:** `broker.hivemq.com` (Port `1883`)
- **Telemetry Topic:** `finn_smart_office/v1/devices/me/telemetry`
- **RPC Command Topic:** `finn_smart_office/v1/devices/me/rpc/request/+`

### REST API Endpoints (`server.py`)
- `GET /api/telemetry/latest` -> Returns live state, last 15 telemetry rows, RFID logs, and active alarms.
- `POST /api/rpc` -> Body: `{"method": "setFan"|"setLight"|"setAutoFan"|"setAutoLight"|"setSecurityArmed", "params": true|false}`
- `POST /api/alarms/clear` -> Acknowledges and clears active Rule Engine alarms.
- `GET /api/export/csv` -> Downloads RFID attendance history as an Excel `.csv` file.

---

## 4. How to Run Locally or Connect to Cloud
1. **Install dependencies:** `pip install -r backend/requirements.txt`
2. **Start Backend & Web/Mobile Server:** `python backend/server.py`
   - Web Dashboard: `http://localhost:8000`
   - Mobile App: `http://<YOUR_WIFI_IP>:8000/mobile`
3. **Start Windows Desktop App:** `python web/desktop_app.py` (Change `API_BASE` on Line 9 to the Render URL once deployed).
