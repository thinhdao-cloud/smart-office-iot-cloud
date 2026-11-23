# web

- `index.html` – dashboard admin (Chart.js, RPC, xuất CSV).
- `web_mobile.html` – giao diện PWA cho iPhone (Safari → Add to Home Screen).

Cả hai gọi REST API của `backend/server.py`. Lưu ý: server cũng nhúng sẵn giao diện này ở `/` và `/mobile` – sửa giao diện cần sửa cả hai chỗ (xem `docs/EPICS.md`, E4).
