# Hướng dẫn Triển khai Toàn bộ các Module — Smart Office IoT Cloud

Tài liệu này hướng dẫn từng bước triển khai và vận hành đầy đủ **4 module** của hệ thống (**Firmware Wokwi**, **MQTT Broker**, **Server Mini-ThingsBoard + AI Copilot**, **Client Apps: Web / Desktop / Mobile**) cho cả môi trường **Docker**, **Local** và **Cloud Production (Render)**.

---

## Kiến trúc tổng quan

```text
ESP32-S3 (Wokwi Zone 1 & Zone 2)
        │  MQTT (broker.hivemq.com:1883 hoặc HiveMQ Cloud TLS:8883)
        ▼
Mini-ThingsBoard Server (backend/server.py + ai_copilot.py)
  • FastAPI + Paho-MQTT + Rule Engine + Eco Liên Phòng + DeepSeek/Gemini AI
  • Lưu trữ: SQLite (mặc định) hoặc PostgreSQL (DATABASE_URL)
        │  REST API (/api/telemetry/latest, /api/rpc, /api/ai/chat, /api/ai/report)
        ├──► Web Admin Dashboard (/)          — Dành cho Quản trị viên
        ├──► Web User Companion (/mobile)     — PWA cho Nhân viên (iOS/Android/Web)
        ├──► Desktop App (desktop_app.py)     — Windows Tkinter + Toast + Còi WAV
        └──► Mobile App (Flutter android-arm64 APK)
```

---

## 1. Triển khai Server (Backend + AI Copilot)

### Cách A: Chạy bằng Docker Compose (Khuyên dùng khi chạy cục bộ)
File cấu hình Docker nằm trong thư mục **`infra/`** (`infra/docker-compose.yml`), không nằm ở thư mục gốc.

1. Tạo file biến môi trường (đã được `.gitignore` bảo vệ, **không commit**):
   ```bash
   cp infra/.env.example infra/.env
   ```
   Mở `infra/.env` và điền các biến cần dùng (ví dụ `DEEPSEEK_API_KEY=...`; để trống các tính năng chưa dùng).

2. Khởi chạy container từ thư mục gốc repo (hoặc `cd infra`):
   ```bash
   # Từ thư mục gốc smart-office-iot-cloud:
   docker compose -f infra/docker-compose.yml up -d --build

   # Hoặc vào thư mục infra:
   cd infra
   docker compose up -d --build
   ```
3. *(Tuỳ chọn)* Chạy kèm ThingsBoard CE bản gốc để đối chiếu kiến trúc:
   ```bash
   docker compose -f infra/docker-compose.yml --profile reference up -d
   ```
4. Kiểm tra trạng thái:
   - Web Admin: `http://localhost:8000/`
   - Web User (PWA): `http://localhost:8000/mobile`
   - Health Check: `http://localhost:8000/api/health`
   - Xem log container: `docker logs -f smart_office_core`
   - Dừng container: `docker compose -f infra/docker-compose.yml down`

### Cách B: Chạy trực tiếp bằng Python (Không dùng Docker)
```bash
pip install -r backend/requirements.txt
# (Tuỳ chọn) Bật DeepSeek AI trên PowerShell:
# $env:DEEPSEEK_API_KEY="sk-..."
python backend/server.py
```

### Cách C: Triển khai Cloud trên Render.com (Production)
1. Tạo **Web Service** nối với repo GitHub `smart-office-iot-cloud` (nhánh `main`):
   - **Root Directory**: `backend`
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `python server.py`
   - **Health Check Path**: `/api/health`
2. Vào **Render Dashboard → Environment** cấu hình biến môi trường:
   | Biến | Giá trị mẫu / Ghi chú |
   |---|---|
   | `DEEPSEEK_API_KEY` | API Key DeepSeek (ưu tiên 1 cho AI Copilot; không commit lên GitHub) |
   | `DATABASE_URL` | Connection string PostgreSQL (Neon / Supabase) để không mất dữ liệu khi restart |
   | `API_KEY` | Chuỗi bí mật bảo vệ `/api/rpc`, `/api/alarms/clear` và hành động điều khiển của AI |
   | `ECO_VACANT_SECONDS` | `30` (giây phòng trống trước khi Eco Liên Phòng tự tắt Đèn/Quạt Zone 2) |
   | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | *(Tuỳ chọn)* Gửi cảnh báo qua Telegram |
   | `FIREBASE_SERVICE_ACCOUNT_JSON` | *(Tuỳ chọn)* Gửi push lockscreen Android qua FCM |
   | `TZ_OFFSET_HOURS` | `7` (giờ Việt Nam UTC+7) |
3. **Giữ ấm Render Free (tránh ngủ sau 15 phút)**:
   - Workflow `.github/workflows/keep-alive-render.yml` tự động ping `/api/health` mỗi 10 phút trên nhánh `main`.
   - Khuyên gắn thêm **UptimeRobot** (free) ping `https://smart-office-iot-cloud.onrender.com/api/health` mỗi 5 phút.

---

## 2. Triển khai & Bảo mật MQTT Broker

- **Chế độ mặc định (chạy ngay không cần cấu hình)**: dùng `broker.hivemq.com` cổng `1883`, topic prefix `finn_smart_office`.
- **Nâng cấp bảo mật lên HiveMQ Cloud Free (TLS 8883 + Username/Password)**:
  1. Tạo cluster miễn phí tại [console.hivemq.cloud](https://console.hivemq.cloud/) → tạo tài khoản trong **Access Management**.
  2. Trên **Render** (hoặc `infra/.env`), đặt đồng bộ:
     - `MQTT_BROKER=<cluster>.s1.eu.hivemq.cloud`
     - `MQTT_USE_TLS=true`
     - `MQTT_PORT=8883`
     - `MQTT_USERNAME=<user>` · `MQTT_PASSWORD=<pass>`
     - `MQTT_TOPIC_PREFIX=<chuỗi-bí-mật>` *(tuỳ chọn)*
  3. Trên cả 2 file `sketch.ino` ở Wokwi, đổi `#define MQTT_USE_TLS 1` và điền khớp `mqtt_server`, `mqtt_user`, `mqtt_pass`, `MQTT_TOPIC_PREFIX`.

---

## 3. Triển khai Firmware ESP32-S3 (Wokwi & Giả lập)

### A. Chạy trên Wokwi Online
- **Zone 1 (Lối vào & Phòng họp)**: `https://wokwi.com/projects/479794303950601217`
  - Nguồn code: `firmware/room1-door/Wokwi/sketch.ino` (đã hỗ trợ nhận RPC `unlockDoor` mở khóa 4s + tự khóa lại).
  - Lệnh test trong Serial Monitor: `tap`, `tap2`, `tap3` (thẻ hợp lệ), `hack` (thẻ trái phép).
- **Zone 2 (Không gian Làm việc)**: `https://wokwi.com/projects/479794624151188481`
  - Nguồn code: `firmware/room2-office/Wokwi/sketch.ino` (DHT22, LDR, tách biệt Auto Fan >28°C & Auto Light >2000).
- **Lưu ý**: Sau khi cập nhật code trong repo, nhớ copy nội dung `sketch.ino` dán lên Wokwi và bấm **Save** rồi nhấn **Start Simulation**.

### B. Giả lập không cần mở Wokwi (Mock Nodes)
```bash
python backend/mock_nodes.py
```
Gõ các lệnh tương tác trong terminal: `tap`, `hack`, `fire` (>35°C), `cool`, `dark`, `bright`, `pir`.

---

## 4. Triển khai các Client App (Web · Desktop · Mobile)

### A. Web Admin & Web User (PWA)
- Tự động chạy cùng Server (`backend/server.py`) — không cần build riêng:
  - **Admin**: `https://smart-office-iot-cloud.onrender.com/` (hoặc `http://localhost:8000/`)
  - **User (PWA)**: `https://smart-office-iot-cloud.onrender.com/mobile` (hoặc `http://localhost:8000/mobile`)

### B. Desktop App (Windows / macOS — Python Tkinter)
```bash
python desktop/desktop_app.py
```
- Bấm nút **Cài đặt** để chuyển đổi giữa Server Render và `http://localhost:8000`, nhập `API_KEY` (nếu server có bật) và bấm **Kiểm tra /api/health**.
- *(Tuỳ chọn)* Cài thêm `pip install winotify` trên Windows để bật thông báo Toast hệ thống kèm còi báo động WAV.

### C. Mobile App (Flutter Android APK — `android-arm64`)
- **Cách 1 — Tự động qua GitHub Actions (Khuyên dùng)**:
  - Mỗi lần push thay đổi trong `mobile_app/**`, workflow `.github/workflows/build-mobile-apk.yml` tự động:
    1. Chèn quyền `INTERNET` & `ACCESS_NETWORK_STATE` vào `AndroidManifest.xml`.
    2. Chạy `flutter analyze` và build bản release `--target-platform android-arm64`.
  - Tải file cài đặt tại: **GitHub → tab Actions → Build SmartOffice Android APK → Artifacts → `SmartOffice_Android.apk`**.
- **Cách 2 — Build trên FlutLab.io**:
  - Upload `mobile_app/pubspec.yaml` và `mobile_app/lib/main.dart` → bấm **Build Project → `android-arm64`**.
- **Cách 3 — Chạy thử trên Laptop bằng Flutter SDK (Chrome)**:
  ```bash
  cd mobile_app
  flutter pub get
  flutter run -d chrome --web-port 8088
  ```

---

## 5. Kiểm thử & Nghiệm thu nhanh sau khi triển khai

1. **Chạy toàn bộ Unit Tests**:
   ```bash
   python -m unittest discover -s backend -p "test_*.py" -v
   python -m unittest discover -s desktop -p "test_*.py" -v
   ```
2. **Kiểm tra `/api/health`**:
   - Xác nhận `"status": "ok"`, `"mqtt_connected": true`, `"deepseek_ai_enabled": true` (khi đã đặt `DEEPSEEK_API_KEY`).
3. **Thử nhanh AI Copilot**:
   - Mở Web/Desktop/Mobile → bấm **AI Copilot** → chọn **"Chuẩn bị phòng họp"** hoặc gõ *"Phòng nóng và tối, mở cửa đón khách giúp tôi"* → xác nhận Wokwi Zone 1 quay Servo + OLED đổi chữ, Zone 2 bật Quạt & Đèn.
