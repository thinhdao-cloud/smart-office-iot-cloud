# Kế hoạch triển khai E10 – Bảo mật Broker MQTT

## 1. Vấn đề hiện tại
- Broker công khai `broker.hivemq.com:1883` không yêu cầu xác thực và truyền bản rõ (plaintext).
- Bất kỳ ai biết topic `finn_smart_office/v1/devices/me/...` đều có thể publish lệnh RPC giả (bật/tắt quạt, đèn) hoặc telemetry giả mạo. `API_KEY` ở tầng REST không chặn được hướng tấn công trực tiếp qua MQTT.

## 2. Phương án triển khai (Tương thích ngược)
Hỗ trợ đồng bộ **TLS (port 8883) + Username/Password** (dùng cho **HiveMQ Cloud Free** hoặc Mosquitto có auth) và **Topic Prefix tùy biến**, đồng thời giữ mặc định `broker.hivemq.com:1883` khi chưa cấu hình biến môi trường để không làm gián đoạn bản demo hiện tại.

### Biến môi trường thống nhất (Backend & Mock)
| Biến | Mặc định | Mô tả |
|---|---|---|
| `MQTT_BROKER` | `broker.hivemq.com` | Hostname broker (vd: `xxxx.s1.eu.hivemq.cloud`) |
| `MQTT_PORT` | `8883` (nếu TLS) / `1883` | Cổng MQTT |
| `MQTT_USE_TLS` | `false` | `true` / `1` để bật mã hóa TLS |
| `MQTT_USERNAME` | *(trống)* | Tài khoản broker MQTT |
| `MQTT_PASSWORD` | *(trống)* | Mật khẩu broker MQTT |
| `MQTT_TOPIC_PREFIX` | `finn_smart_office` | Tiền tố topic (có thể đổi sang chuỗi khó đoán) |

## 3. Các file cần sửa đồng bộ
1. **`backend/server.py`**:
   - Thêm helper cấu hình MQTT (`configure_mqtt_client`) đọc các biến môi trường trên, bật `tls_set()` khi `MQTT_USE_TLS=true` và `username_pw_set()` khi có `MQTT_USERNAME`.
   - Bổ sung `mqtt_tls` và `mqtt_auth` (boolean, không lộ mật khẩu) vào `GET /api/health`.
2. **`backend/mock_nodes.py`**:
   - Đọc cùng bộ biến môi trường `MQTT_*` để giả lập thiết bị chạy được với HiveMQ Cloud / broker có auth.
3. **`firmware/room1-door/Wokwi/sketch.ino` & `firmware/room2-office/Wokwi/sketch.ino`**:
   - Thêm cờ `#define MQTT_USE_TLS 0` (đổi sang `1` khi dùng HiveMQ Cloud port `8883` với `WiFiClientSecure`).
   - Thêm `mqtt_port`, `mqtt_user`, `mqtt_pass` và `#define MQTT_TOPIC_PREFIX`.
   - Tự động gọi `client.connect(id, mqtt_user, mqtt_pass)` khi có username.
4. **Kiểm thử & Tài liệu**:
   - Tạo `backend/test_mqtt_security.py` kiểm tra logic cấu hình TLS/Auth/Topic prefix.
   - Cập nhật `docs/EPICS.md`.

## 4. Hướng dẫn chuyển sang HiveMQ Cloud Free (khi bật thật)
1. Tạo cluster miễn phí tại [HiveMQ Cloud](https://console.hivemq.cloud/) → tạo Access Credential (`username` / `password`).
2. Trên **Render** (Backend): đặt `MQTT_BROKER`, `MQTT_PORT=8883`, `MQTT_USE_TLS=true`, `MQTT_USERNAME`, `MQTT_PASSWORD` (và tùy chọn `MQTT_TOPIC_PREFIX`).
3. Trên **Wokwi** (2 file `sketch.ino`): đặt `#define MQTT_USE_TLS 1`, điền `mqtt_server`, `mqtt_port = 8883`, `mqtt_user`, `mqtt_pass` khớp với Render.
4. Kiểm tra `GET /api/health` thấy `"mqtt_connected": true, "mqtt_tls": true, "mqtt_auth": true`.
