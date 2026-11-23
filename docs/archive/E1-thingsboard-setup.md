# E1 – Thiết lập ThingsBoard Cloud

> Token là bí mật: không commit, không dán vào chat/ảnh chụp màn hình.

## 1. Tạo tài khoản
1. Vào https://thingsboard.cloud (US) hoặc https://eu.thingsboard.cloud (EU) → **Sign up**, xác nhận email, chọn gói **Free**.
2. **Nhớ region đã chọn** – nó quyết định `MQTT_HOST` trong firmware:
   - US: `thingsboard.cloud`
   - EU: `eu.thingsboard.cloud`

## 2. Tạo 2 device
Menu **Entities → Devices → dấu `+` → Add new device**
| Tên | Device profile |
|---|---|
| `door-01` | default |
| `office-01` | default |

Mở từng device → **Copy access token** (nút "Manage credentials"). Lưu vào trình quản lý mật khẩu hoặc file `firmware/room*/include/secrets.h` (đã gitignore).

## 3. Tạo 2 asset (phòng) và gắn device
1. **Entities → Assets → `+`**: tạo `Room 1` và `Room 2`.
2. Mở asset → tab **Relations** → thêm quan hệ `Contains` tới device tương ứng (`Room 1` → `door-01`, `Room 2` → `office-01`).

## 4. Tạo customer + user thử (kiểm tra phân quyền)
1. **Customers → `+`**: tạo `Demo Office`.
2. Mở customer → **Manage users → `+`**: tạo 1 user (email khác email admin của bạn).
3. Gán device cho customer sau, ở epic E4/E5. Gói Free cho tối đa 2 customers, 5 users.

## 5. Kiểm tra bằng bản tin thử
Chưa cần Wokwi. Gửi telemetry qua HTTP (cùng token như MQTT).

PowerShell:
```powershell
$env:TB_HOST  = "thingsboard.cloud"      # hoặc eu.thingsboard.cloud
$env:TB_TOKEN = "<token cua door-01>"
curl.exe -X POST "https://$env:TB_HOST/api/v1/$env:TB_TOKEN/telemetry" -H "Content-Type: application/json" -d "{\"pir\":1,\"access\":\"test\"}"
```
Làm lại với token `office-01` và body `{\"temperature\":26.5,\"humidity\":60,\"light\":40}`.

**Kiểm tra:** mở device → tab **Latest telemetry** thấy các khoá vừa gửi, và trạng thái device chuyển **Active**.

## 6. Kiểm tra MQTT (tuỳ chọn, giống cách firmware dùng)
Dùng MQTTX hoặc `mosquitto_pub`: host = `MQTT_HOST` ở trên, port 1883, **username = token**, password để trống, topic `v1/devices/me/telemetry`.

## Xong khi
- [ ] 2 device có dữ liệu thử, trạng thái Active
- [ ] 2 asset đã gắn đúng device
- [ ] 1 customer + 1 user thử đã tạo
- [ ] Biết region (US/EU) và đã ghi lại `MQTT_HOST`
