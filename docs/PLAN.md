# SmartOffice – Kế hoạch định hướng đề tài

## 1. Mục tiêu
Hệ thống văn phòng thông minh: kiểm soát cửa bằng thẻ RFID, phát hiện hiện diện (PIR), còi cảnh báo, giám sát/điều khiển từ xa qua web.
Hiện trạng: firmware ESP32-C3 đã chạy trên Wokwi, dùng MQTT public (`broker.hivemq.com`). Mục tiêu: **tự host nền tảng IoT (ThingsBoard CE)** để làm nền cho web/phần mềm sau này.

## 2. Phần cứng (theo sơ đồ Wokwi) – board: ESP32-S3 DevKitC-1 (mỗi phòng 1 board)
**Phòng 1 – Cửa xác thực RFID** (`firmware/room1-door`, device `door-01`)
| Thiết bị | Pin | Chức năng |
|---|---|---|
| MFRC522 (SPI) | SCK4 MISO5 MOSI6 SS7 RST8 | Đọc thẻ, so UID hợp lệ |
| PIR | 1 | Phát hiện chuyển động |
| Buzzer | 2 | Cảnh báo |
| Servo | 18 | Khoá/mở cửa |

**Phòng 2 – Phòng làm việc** (`firmware/room2-office`, device `office-01`)
| Thiết bị | Pin | Chức năng |
|---|---|---|
| DHT22 | 4 | Nhiệt độ / độ ẩm |
| Module LDR (AO) | 1 | Cường độ sáng |
| LED vàng | 6 | Đèn phòng (tự bật khi tối) |
| LED xanh | 7 | Quạt/điều hoà (tự bật khi nóng) |

Board thật: ESP32-S3 DevKitC-1 (đúng loại đang dùng trong Wokwi). Trên S3 GPIO19/20 là USB, GPIO18 dùng được bình thường.

## 3. Kiến trúc
```
ESP32-C3 ──MQTT(1883, access token)──► ThingsBoard CE (Docker, Postgres)
                                           │  REST / WebSocket / RPC
                                           ▼
                              Backend (tuỳ chọn) ──► Web app
```
- **Telemetry** (thiết bị → TB): `v1/devices/me/telemetry` – `{pir, door, uid, ts}`.
- **Attributes**: `v1/devices/me/attributes` – trạng thái cửa, firmware version.
- **RPC** (TB → thiết bị): `v1/devices/me/rpc/request/+` – lệnh `unlock`/`lock`/`buzz` từ web.
- Xác thực: **access token** làm MQTT username (password để trống). Bỏ tiền tố `finn_smart_office/` khỏi topic – ThingsBoard yêu cầu đúng topic chuẩn.
- Danh sách UID hợp lệ: chuyển từ hằng số trong code sang **Shared attribute** trên TB (sửa được từ web, không cần nạp lại firmware).

## 4. Lộ trình
**Phase 0 – Nền tảng (tuần 1)**
- Dựng ThingsBoard CE bằng `infra/docker-compose.yml`, tạo device, lấy token.
- Port firmware sang PlatformIO, kết nối MQTT tới TB, gửi telemetry PIR/RFID.

**Phase 1 – Chức năng lõi (tuần 2–3)**
- RPC mở/khoá cửa từ dashboard; log sự kiện quẹt thẻ (hợp lệ/không hợp lệ).
- Dashboard TB: trạng thái cửa, lịch sử ra/vào, biểu đồ hiện diện.
- Alarm rule: quẹt sai thẻ N lần / chuyển động ngoài giờ → còi + thông báo.

**Phase 2 – Web/phần mềm riêng (tuần 4+)**
- Web app (`web/`) gọi ThingsBoard REST/WebSocket (hoặc qua `backend/`): quản lý thẻ, người dùng, báo cáo ra/vào.
- Phân quyền, đăng nhập, quản lý nhiều phòng/thiết bị.

**Phase 3 – Hoàn thiện**
- MQTT TLS, OTA, deploy server (VPS/mini-PC), backup DB, tài liệu + demo.

## 5. Công nghệ đề xuất
- Firmware: PlatformIO/Wokwi + Arduino (ESP32-S3), `PubSubClient`, `ArduinoJson`, `MFRC522`, `DHT sensor library`.
- Nền tảng: ThingsBoard CE (Docker) trên VPS.
- Web: Next.js + FastAPI.

## 6. Rủi ro
- Token/UID/Wi-Fi bị lộ → dùng `secrets.h`, `.env` (không commit).
- Public broker không bảo mật → chỉ dùng cho demo Wokwi.
- UID RFID có thể clone → ghi rõ giới hạn trong báo cáo.

## 7. Đã chốt
- Board: ESP32-S3 DevKitC-1.
- Web: **Next.js** (frontend) + **FastAPI** (backend).
- Server: **ThingsBoard Cloud, gói Free** (5 devices, 5 assets, 2 customers, 5 users – đủ cho 2 phòng). Không thuê VPS ở giai đoạn demo; nếu cần chạy lâu dài mới chuyển sang ThingsBoard CE trên VPS (chỉ đổi `MQTT_HOST` + token). Dev local bằng Docker (`infra/`) khi cần.
- Chia công việc theo epic: xem `docs/EPICS.md`.
- 2 phòng, mỗi phòng một device ThingsBoard riêng (`door-01`, `office-01`), mỗi device một access token.

## 8. Nguyên tắc: tận dụng ThingsBoard tối đa
- ThingsBoard lo: lưu dữ liệu, dashboard, rule/alarm, thông báo, phân quyền, RPC, REST/WebSocket API.
- Firmware tự quyết định mở cửa tại chỗ (chạy được khi mất mạng).
- Next.js gọi thẳng API ThingsBoard; FastAPI chỉ thêm khi thật sự cần (epic E6).
- Giới hạn dữ liệu của gói Free chưa xác nhận → gửi telemetry thưa (30–60 s) và chỉ gửi ngay khi trạng thái đổi.
