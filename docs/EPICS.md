# SmartOffice – Epics

Hướng hiện tại (xem `docs/1PLAN.md`): **tự xây "Mini-ThingsBoard"** – FastAPI + SQLite/Postgres + MQTT + Rule Engine, mô phỏng lại kiến trúc ThingsBoard theo yêu cầu đề tài (Topic 10). Server chạy trên **Render.com (free)**, thiết bị nói chuyện qua broker công khai `broker.hivemq.com`. ThingsBoard CE thật chỉ dùng làm bản tham chiếu khi đối chiếu kiến trúc.

```
ESP32-S3 (Wokwi) ──MQTT──► broker.hivemq.com ◄──MQTT── backend/server.py (Render)
                                                          │ REST /api/...
                                  ┌───────────────────────┼───────────────────────┐
                               Web (/ , /mobile)    Flutter app (.apk)    Desktop (Tkinter)
```

_Cập nhật lần cuối: 2026-11-24 (sau khi PR #1 merge vào `main`)._

Trạng thái: ✅ xong · 🟡 code xong nhưng còn việc · ⬜ chưa làm

| Epic | Trạng thái |
|---|---|
| E0 Nền tảng repo | ✅ |
| E1 Firmware Zone 1 | ✅ |
| E2 Firmware Zone 2 | ✅ |
| E3 Server Mini-ThingsBoard | 🟡 code xong, **Render chưa chạy bản mới** |
| E4 Web dashboard + PWA | ✅ |
| E5 Mobile app (Flutter) | 🟡 cần build lại `.apk` |
| E6 Desktop app (Tkinter) | ✅ |
| E7 Đối chiếu kiến trúc với ThingsBoard | 🟡 |
| E8 Tài liệu, báo cáo, demo | 🟡 |
| E9 Phần cứng thật (tuỳ chọn) | ⬜ |
| E10 Bảo mật broker MQTT | ⬜ |
| E11 Dọn dẹp kỹ thuật | ⬜ |

## Việc tiếp theo (theo thứ tự)
1. **Render** (E3): kiểm tra deploy lại để lấy code mới (kiểm tra bằng `/api/health` – hiện trả 404 nghĩa là vẫn bản cũ) → đặt `DATABASE_URL`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`; Health Check Path = `/api/health`.
2. **Build lại `.apk`** (E5) trên FlutLab, rồi **mới** đặt `API_KEY` trên Render (đặt trước thì app cũ không điều khiển được).
3. **Bảo mật MQTT** (E10) – điểm yếu lớn nhất hiện tại.
4. **Báo cáo, slide, demo** (E8) và đối chiếu ThingsBoard CE (E7).
5. Dọn dẹp (E11) khi còn thời gian.

---

## E0 – Nền tảng repo ✅
- Cấu trúc thư mục, `.gitignore`, quy ước commit, tài liệu hướng cũ chuyển vào `docs/archive/`.
- PR #1 (Telegram, API key, Postgres, health, Dockerfile) đã merge.

## E1 – Firmware Zone 1: lối vào & phòng họp ✅
`firmware/room1-door/Wokwi/` – MFRC522, OLED SSD1306, PIR, servo, buzzer. Lệnh thử trong Serial Monitor: `tap`, `tap2`, `tap3`, `hack`.

## E2 – Firmware Zone 2: phòng làm việc ✅
`firmware/room2-office/Wokwi/` – DHT22 (driver tự viết), LDR, đèn (LED vàng), quạt (LED xanh), chế độ auto riêng cho đèn và quạt.

## E3 – Server Mini-ThingsBoard 🟡
`backend/server.py` – đã có trong `main`:
- MQTT transport, Rule Engine (quá nhiệt > 35 °C, quẹt sai thẻ, chuyển động khi bật an ninh), REST API, xuất CSV.
- Lưu **SQLite hoặc Postgres** (`DATABASE_URL`, ≈ DAO layer), ngày + giờ theo giờ Việt Nam (`TZ_OFFSET_HOURS`).
- **API key** cho `/api/rpc`, `/api/alarms/clear` (`API_KEY`), **thông báo Telegram** khi có alarm (≈ Notification Center), `GET /api/health`.
- `Dockerfile`, chạy được bằng `docker compose`.

Đã test trong Docker (Postgres + broker local). **Chưa test:** bot Telegram thật.
- **Còn (cấu hình Render, hướng dẫn trong `backend/README.md`):** deploy bản mới, `DATABASE_URL`, `TELEGRAM_*`, `API_KEY` (sau khi có `.apk` mới), Health Check Path.
- **Còn:** Render free tự ngủ khi không có truy cập → dịch vụ ping định kỳ vào `/api/health` (vd. UptimeRobot).
- Dữ liệu cũ trong SQLite không tự chuyển sang Postgres.

## E4 – Web dashboard + PWA ✅
Server phục vụ sẵn `/` (dashboard admin, Chart.js, RPC, xuất CSV) và `/mobile` (PWA cho iPhone); hỏi API key 1 lần rồi nhớ trong trình duyệt. `web/index.html`, `web/web_mobile.html` là bản tách ra.
- Giao diện có 2 bản (trong `server.py` và trong `web/`) → xem E11.

## E5 – Mobile app (Flutter) 🟡
`mobile_app/` – build `.apk` qua FlutLab, cấu hình URL server và API key trong app (biểu tượng ⚙️). Code Dart đã sửa nhưng **chưa build thử**.
- **Còn:** `SmartOffice_Android.apk` trong repo là bản cũ, chưa có ô nhập API key → build lại và kiểm tra trên điện thoại.

## E6 – Desktop app (Tkinter) ✅
`desktop/desktop_app.py` – gọi cùng REST API; `API_BASE` đầu file, API key lấy từ biến môi trường `SMART_OFFICE_API_KEY`. Mới kiểm tra cú pháp với phần API key, chưa chạy thử với server bật key.

## E7 – Đối chiếu kiến trúc với ThingsBoard 🟡
Bảng ánh xạ có trong `docs/1PLAN.md` mục 2. Chưa có trong bảng (đề xuất team bổ sung): Telegram ↔ Notification Center, Postgres ↔ DAO layer, `/api/health` ↔ actuator health, API key ↔ xác thực REST.
- **Còn:** chạy ThingsBoard CE tham chiếu (`docker compose --profile reference up`), chụp/đối chiếu từng thành phần (transport, rule chain, DAO, REST) cho báo cáo.

## E8 – Tài liệu, báo cáo, demo 🟡
- `docs/1PLAN.md` là tài liệu chính cho team (do team viết).
- **Còn:** báo cáo "AI-Augmented SDLC", slide, kịch bản demo (tap → mở cửa, hack → alarm + Telegram, fire → quạt, dark → đèn), mục hạn chế (bảo mật MQTT, Render free ngủ/chậm, UID RFID có thể bị clone).

## E9 – Phần cứng thật (tuỳ chọn) ⬜
- ESP32-S3 DevKitC-1 ×2 và linh kiện theo sơ đồ; nạp `sketch.ino` bằng Arduino IDE hoặc PlatformIO.

## E10 – Bảo mật broker MQTT ⬜
Broker công khai `broker.hivemq.com` không có xác thực: ai biết topic cũng publish được lệnh (mở cửa, bật quạt) hoặc dữ liệu giả; API key không chặn được đường này.
- Phương án: HiveMQ Cloud free (user/pass + TLS) hoặc đổi tiền tố topic khó đoán (che giấu, không phải bảo mật thật).
- Phải sửa đồng bộ: 2 file `sketch.ino`, `server.py`, `mock_nodes.py` (và test lại trên Wokwi).
- Tối thiểu: ghi rõ trong phần hạn chế của báo cáo.

## E11 – Dọn dẹp kỹ thuật ⬜
- Chuyển `mobile_app/SmartOffice_Android.apk` (16 MB) sang GitHub Releases, xoá khỏi git (cần team đồng ý).
- Gộp giao diện web về một nguồn (đang có bản nhúng trong `server.py` và bản trong `web/`).
- `firmware/*/src` + `include/` (PlatformIO) là bản cũ, chưa khớp `sketch.ino`, còn dòng TODO → đồng bộ hoặc xoá.
- Chưa có test tự động và CI.
- Xoá 3 nhánh cục bộ đã merge: `feat/api-key-postgres`, `feat/backend-hardening`, `feat/telegram-alerts`.
