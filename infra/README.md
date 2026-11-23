# Infra – Docker Compose

| Service | Mô tả | Cổng |
|---|---|---|
| `mini-thingsboard` | Server tự xây (`backend/server.py`) | 8000 |
| `thingsboard-reference` | ThingsBoard CE thật, chỉ để đối chiếu kiến trúc (profile `reference`) | 8080 (UI), 1883 (MQTT) |

```bash
cd infra
docker compose up -d                       # chỉ Mini-ThingsBoard
docker compose --profile reference up -d   # thêm ThingsBoard CE tham chiếu
```

Bật thông báo Telegram: `cp .env.example .env` rồi điền token/chat ID (xem `backend/README.md`). Để trống thì tắt.

Nếu cổng 8000 đã bị chương trình khác dùng, đổi dòng `"8000:8000"` thành vd. `"8001:8000"`.

ThingsBoard CE tham chiếu: lần đầu cần vài phút khởi tạo DB; đăng nhập `tenant@thingsboard.org` / `tenant`.
