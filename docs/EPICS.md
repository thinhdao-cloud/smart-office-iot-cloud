# SmartOffice – Epics

Hướng hiện tại (xem `docs/1PLAN.md`): **tự xây "Mini-ThingsBoard"** – FastAPI + SQLite + MQTT + Rule Engine, mô phỏng lại kiến trúc ThingsBoard theo yêu cầu đề tài (Topic 10). Server chạy trên **Render.com (free)**, thiết bị nói chuyện qua broker công khai `broker.hivemq.com`. ThingsBoard CE thật chỉ dùng làm bản tham chiếu khi đối chiếu kiến trúc.

```
ESP32-S3 (Wokwi) ──MQTT──► broker.hivemq.com ◄──MQTT── backend/server.py (Render)
                                                          │ REST /api/...
                                  ┌───────────────────────┼───────────────────────┐
                               Web (/ , /mobile)    Flutter app (.apk)    Desktop (Tkinter)
```

Trạng thái: ✅ đã có trong repo · 🟡 chạy được nhưng còn việc · ⬜ chưa làm

| Epic | Trạng thái |
|---|---|
| E0 Nền tảng repo | ✅ |
| E1 Firmware Zone 1 | ✅ |
| E2 Firmware Zone 2 | ✅ |
| E3 Server Mini-ThingsBoard | 🟡 |
| E4 Web dashboard + PWA | ✅ |
| E5 Mobile app (Flutter) | ✅ |
| E6 Desktop app (Tkinter) | ✅ |
| E7 Đối chiếu kiến trúc với ThingsBoard | 🟡 |
| E8 Tài liệu, báo cáo, demo | 🟡 |
| E9 Phần cứng thật (tuỳ chọn) | ⬜ |

---

## E0 – Nền tảng repo ✅
- Cấu trúc thư mục, `.gitignore`, quy ước commit.
- **Còn:** file `.apk` 16 MB đang nằm trong git → chuyển sang GitHub Releases.

## E1 – Firmware Zone 1: lối vào & phòng họp ✅
`firmware/room1-door/Wokwi/` – MFRC522, OLED SSD1306, PIR, servo, buzzer. Lệnh thử trong Serial Monitor: `tap`, `tap2`, `tap3`, `hack`.
- **Còn:** thư mục `src/` + `include/` (PlatformIO) là bản cũ, dùng topic khác `sketch.ino` → đồng bộ lại hoặc bỏ. Bản đang chạy là `Wokwi/sketch.ino`.

## E2 – Firmware Zone 2: phòng làm việc ✅
`firmware/room2-office/Wokwi/` – DHT22 (driver tự viết), LDR, đèn (LED vàng), quạt (LED xanh), chế độ auto riêng cho đèn và quạt.
- **Còn:** như E1 – `src/main.cpp` (PlatformIO) chưa khớp `sketch.ino`.

## E3 – Server Mini-ThingsBoard 🟡
`backend/server.py` – MQTT transport, lưu trữ **SQLite hoặc Postgres** (`DATABASE_URL`, ≈ DAO layer của ThingsBoard), Rule Engine (quá nhiệt > 35 °C, quẹt sai thẻ, chuyển động khi bật an ninh), REST API, xuất CSV, **API key** cho lệnh điều khiển, **thông báo Telegram khi có alarm** (≈ Notification Center). Có `Dockerfile`, chạy được bằng `docker compose`. Đã deploy: https://smart-office-iot-cloud.onrender.com/
- **Còn (cấu hình trên Render, hướng dẫn trong `backend/README.md`):**
  - Tạo Postgres free (Neon/Supabase) và đặt `DATABASE_URL` → hết mất dữ liệu khi restart.
  - Đặt `API_KEY`, gửi key cho team; build lại `.apk` để app có ô nhập key.
  - Đặt `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` để bật thông báo.
- **Còn (kỹ thuật):**
  - Broker công khai không xác thực → vẫn publish thẳng lệnh vào topic được, API key không chặn được đường này. Muốn chặn: HiveMQ Cloud free (user/pass + TLS), sửa cả firmware, server, `mock_nodes.py`. Tối thiểu: ghi vào phần hạn chế của báo cáo.
  - Render free tự ngủ khi không có truy cập (lần truy cập đầu chậm) → có thể dùng `/api/health` với dịch vụ ping định kỳ.
- **Đã thêm:** lưu ngày + giờ theo giờ Việt Nam (trước chỉ lưu giờ, và theo UTC trên Render); `GET /api/health`.

## E4 – Web dashboard + PWA ✅
Server phục vụ sẵn `/` (dashboard admin, Chart.js, RPC, xuất CSV) và `/mobile` (PWA cho iPhone). `web/index.html`, `web/web_mobile.html` là bản tách ra.
- **Còn:** giao diện đang có 2 bản (trong `server.py` và trong `web/`) → chọn một nguồn để tránh lệch nhau.

## E5 – Mobile app (Flutter) ✅
`mobile_app/` – build `.apk` qua FlutLab, cấu hình URL server và API key trong app (biểu tượng ⚙️).
- **Còn:** `SmartOffice_Android.apk` trong repo là bản cũ, chưa có ô nhập API key → build lại.

## E6 – Desktop app (Tkinter) ✅
`desktop/desktop_app.py` – gọi cùng REST API; `API_BASE` đầu file, API key lấy từ biến môi trường `SMART_OFFICE_API_KEY`.

## E7 – Đối chiếu kiến trúc với ThingsBoard 🟡
Bảng ánh xạ có trong `docs/1PLAN.md` mục 2.
- **Còn:** chạy ThingsBoard CE tham chiếu (`docker compose --profile reference up`), chụp/đối chiếu từng thành phần (transport, rule chain, DAO, REST) cho báo cáo.

## E8 – Tài liệu, báo cáo, demo 🟡
- `docs/1PLAN.md` là tài liệu chính cho team.
- **Còn:** báo cáo "AI-Augmented SDLC", slide, kịch bản demo (tap → mở cửa, hack → alarm, fire → quạt, dark → đèn), mục hạn chế (bảo mật, mất dữ liệu trên Render free).

## E9 – Phần cứng thật (tuỳ chọn) ⬜
- ESP32-S3 DevKitC-1 ×2 và linh kiện theo sơ đồ; nạp `sketch.ino` bằng Arduino IDE hoặc PlatformIO.
