# backend – Mini-ThingsBoard

- `server.py` – FastAPI + SQLite + MQTT + Rule Engine + REST API, phục vụ luôn giao diện `/` và `/mobile`.
- `mock_nodes.py` – giả lập 2 khu vực qua MQTT, dùng khi không mở Wokwi.

```bash
pip install -r requirements.txt
python server.py        # cổng lấy từ biến PORT, mặc định 8000
python mock_nodes.py
```
API và cách deploy Render: xem `docs/1PLAN.md` mục 4–5. Chạy bằng Docker: xem `infra/README.md`.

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
