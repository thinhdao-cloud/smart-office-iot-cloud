# Infra – ThingsBoard CE (self-host)

```bash
cd infra
docker compose up -d
```
Lần đầu chạy ThingsBoard cần vài phút khởi tạo DB (xem `docker compose logs -f thingsboard`).

- UI: http://localhost:8080 — tài khoản mặc định `tenant@thingsboard.org` / `tenant` (**đổi mật khẩu ngay**).
- Tạo device `door-01` → copy **Access Token** → dán vào `firmware/include/secrets.h`.
- MQTT: host = IP máy chạy Docker, port 1883, username = access token, password để trống.

Lưu ý Linux: nếu lỗi quyền volume, chạy `sudo chown -R 799:799 data logs`.
