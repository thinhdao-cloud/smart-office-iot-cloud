# backend – Mini-ThingsBoard

- `server.py` – FastAPI + SQLite + MQTT + Rule Engine + REST API, phục vụ luôn giao diện `/` và `/mobile`.
- `mock_nodes.py` – giả lập 2 khu vực qua MQTT, dùng khi không mở Wokwi.

```bash
pip install -r requirements.txt
python server.py        # cổng lấy từ biến PORT, mặc định 8000
python mock_nodes.py
```
API và cách deploy Render: xem `docs/1PLAN.md` mục 4–5. Chạy bằng Docker: xem `infra/README.md`.

## Biến môi trường
| Biến | Mặc định | Tác dụng |
|---|---|---|
| `API_KEY` | trống = tắt | Bảo vệ `/api/rpc`, `/api/alarms/clear` |
| `DATABASE_URL` | trống = SQLite | Lưu dữ liệu vào Postgres |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | trống = tắt | Thông báo alarm |
| `MQTT_BROKER`, `MQTT_PORT` | `broker.hivemq.com`, `1883` | Đổi broker (vd. broker local khi test) |
| `TZ_OFFSET_HOURS` | `7` | Múi giờ lưu và hiển thị (Render chạy giờ UTC) |

Khi khởi động, server in trạng thái từng tính năng (DATABASE / API KEY / TELEGRAM).

## Kiểm tra sức khoẻ server
`GET /api/health` → `status` (`ok`/`degraded`), loại database và có kết nối được không, MQTT đã kết nối chưa, uptime, giờ server. Dùng làm **Health Check Path** trên Render, hoặc cho dịch vụ ping định kỳ (vd. UptimeRobot) để server free đỡ bị ngủ.

## Thời gian
Dữ liệu lưu ngày + giờ (`YYYY-MM-DD HH:MM:SS`, giờ Việt Nam). API giữ trường `time` (chỉ giờ) cho các client hiện có và thêm trường `timestamp` (đầy đủ). File CSV xuất đầy đủ ngày giờ. Dữ liệu cũ chỉ có giờ vẫn hiển thị bình thường.

## API key cho lệnh điều khiển
Khi đặt `API_KEY`, các lệnh điều khiển (`POST /api/rpc`, `POST /api/alarms/clear`) phải gửi header `X-API-Key`. Đọc dữ liệu (`/api/telemetry/latest`, `/api/export/csv`) vẫn mở.

1. Tạo chuỗi ngẫu nhiên dài: `python -c "import secrets; print(secrets.token_urlsafe(24))"`.
2. Render → **Environment** → thêm `API_KEY`. Gửi key cho team qua kênh riêng, không commit.
3. Client:
   - Web `/` và `/mobile`: bấm nút điều khiển → hỏi key một lần, trình duyệt nhớ lại.
   - Mobile: bấm ⚙️ → nhập API key. **Phải build lại `.apk`** (FlutLab) thì app mới có ô nhập này.
   - Desktop: `set SMART_OFFICE_API_KEY=<key>` (cmd) rồi chạy `python desktop/desktop_app.py`.

> Hạn chế: thiết bị vẫn nhận lệnh qua broker công khai `broker.hivemq.com` không có mật khẩu. API key chặn được người gọi REST API, **không** chặn được người publish thẳng vào topic MQTT. Ghi rõ điều này trong báo cáo.

## Lưu dữ liệu bền bằng Postgres
Trên Render free, file SQLite mất mỗi lần server khởi động lại. Đặt `DATABASE_URL` để lưu vào Postgres (bảng tự tạo khi khởi động).

1. Tạo database Postgres miễn phí, vd. **Neon** (neon.tech) hoặc Supabase. Postgres free của Render có thời hạn sử dụng – kiểm tra trước khi chọn.
2. Copy connection string dạng `postgresql://user:pass@host/db?sslmode=require`.
3. Render → **Environment** → thêm `DATABASE_URL` → Save.
4. Kiểm tra: log khởi động in `DATABASE: Postgres (DATABASE_URL)`; quẹt thẻ, deploy lại, lịch sử vẫn còn.

Dữ liệu cũ trong SQLite không tự chuyển sang Postgres.

## Thông báo Telegram khi có alarm
Mỗi lần Rule Engine bật alarm (quá nhiệt, quẹt sai thẻ, xâm nhập) server gửi tin Telegram – tương đương Notification Center của ThingsBoard. Tắt khi thiếu biến môi trường.

1. Telegram → chat với **@BotFather** → `/newbot` → lấy **bot token**.
2. Nhắn 1 tin bất kỳ cho bot (hoặc thêm bot vào nhóm), rồi mở `https://api.telegram.org/bot<TOKEN>/getUpdates` → lấy `chat.id`.
3. Đặt biến môi trường (không commit token):
   - Render: Service → **Environment** → thêm `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` → Save (tự deploy lại).
   - Local: `set TELEGRAM_BOT_TOKEN=...` / `set TELEGRAM_CHAT_ID=...` (cmd) trước khi `python server.py`.
   - Docker: điền vào `infra/.env`.
4. Thử: `python mock_nodes.py` → gõ `hack` → điện thoại nhận tin.

Khi khởi động, server in `🔔 TELEGRAM ALERTS: ON/OFF` để biết đã cấu hình đúng chưa.
