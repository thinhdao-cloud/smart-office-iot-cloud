# SmartOffice

Văn phòng thông minh: ESP32-C3 + RFID (MFRC522) + PIR + Servo + Buzzer → MQTT → ThingsBoard CE (tự host) → Web.

```
firmware/room1-door/    Phòng 1: RFID + PIR + servo + buzzer (ESP32-S3)
firmware/room2-office/  Phòng 2: DHT22 + LDR + 2 LED (ESP32-S3)
infra/      Docker Compose cho ThingsBoard
backend/    (Phase 2) API trung gian, tuỳ chọn
web/        (Phase 2) Web app
docs/       Kế hoạch & tài liệu (xem docs/PLAN.md)
```

## Chạy nhanh
1. `cd infra && docker compose up -d` → mở http://localhost:8080, tạo device, lấy token.
2. Với mỗi phòng: `cp include/secrets.example.h include/secrets.h` rồi điền Wi-Fi/host/token.
3. Mở thư mục phòng bằng PlatformIO → Build & Upload (hoặc dán `src/main.cpp` vào Wokwi).
