# SmartOffice

Thành viên mới nên đọc [Đặc tả SmartOffice](docs/SPEC.md) để hiểu mục tiêu, trách nhiệm từng module và các tình huống nghiệm thu.

Văn phòng thông minh 2 khu vực trên ESP32-S3, chạy qua **"Mini-ThingsBoard"** tự xây (FastAPI + SQLite + MQTT + Rule Engine) – mô phỏng lại kiến trúc ThingsBoard.

```
ESP32-S3 (Wokwi) ──MQTT──► broker.hivemq.com ◄──► backend/server.py (Render) ──REST──► Web · Mobile · Desktop
```

```
firmware/room1-door/Wokwi/    Zone 1: RFID + OLED + PIR + servo + buzzer
firmware/room2-office/Wokwi/  Zone 2: DHT22 + LDR + đèn + quạt
backend/                      Server Mini-ThingsBoard + giả lập thiết bị
web/                          Dashboard admin + PWA mobile
mobile_app/                   App Flutter (Android .apk)
desktop/                      App Windows (Tkinter)
infra/                        Docker Compose
docs/                         1PLAN.md (tài liệu chính), EPICS.md (tiến độ)
```

Server đang chạy: https://smart-office-iot-cloud.onrender.com/

## Chạy nhanh (local)
```bash
pip install -r backend/requirements.txt
python backend/server.py        # http://localhost:8000
python backend/mock_nodes.py    # giả lập 2 khu vực, gõ tap / hack / fire / cool / dark / bright / pir
```
Chạy với Wokwi: mở link trong `docs/1PLAN.md` mục 3. Hướng dẫn deploy, mobile, desktop: `docs/1PLAN.md` mục 5.
