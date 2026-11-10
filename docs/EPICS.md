# SmartOffice – Epics (hướng demo)

Quyết định: **ThingsBoard Cloud (gói Free)** làm server; firmware chạy trên Wokwi; web Next.js gọi API ThingsBoard. Không thuê VPS trong giai đoạn demo.
Gói Free: 5 devices, 5 assets, 2 customers, 5 users → đủ cho 2 phòng (2 device).

Thứ tự thực hiện: E1 → E2/E3 (song song) → E4 → E5 → E7. E6 chỉ làm khi cần.

---

## E1 – Thiết lập ThingsBoard Cloud
- Tạo tài khoản, 2 device: `door-01` (phòng 1), `office-01` (phòng 2); lưu token vào chỗ an toàn (không commit).
- Tạo 2 asset "Room 1", "Room 2", gắn device vào asset.
- Tạo 1 customer + user thử để kiểm tra phân quyền (Free cho 2 customers).
- **Xong khi:** gửi tay 1 bản tin telemetry (MQTT client) và thấy dữ liệu trên device.

## E2 – Firmware Phòng 1: cửa RFID (Wokwi)
- Dán toàn bộ code Wokwi hiện có, đối chiếu với `firmware/room1-door`.
- Gửi telemetry: `pir`, `uid`, `access` (granted/denied), trạng thái cửa.
- RPC `unlock` / `lock` / `buzz` từ dashboard.
- Danh sách UID hợp lệ đọc từ shared attribute (có giá trị mặc định khi mất mạng).
- Cửa vẫn mở được bằng thẻ khi mất kết nối server.
- **Xong khi:** quẹt thẻ đúng/sai trên Wokwi → log hiện trên ThingsBoard; bấm nút trên dashboard mở được cửa.

## E3 – Firmware Phòng 2: phòng làm việc (Wokwi)
- Chạy `firmware/room2-office` trên Wokwi với token thật.
- Chu kỳ gửi 30–60 s để không vượt giới hạn dữ liệu gói Free.
- Ngưỡng nhiệt/sáng chỉnh được qua shared attribute.
- Kiểm tra chiều LDR (`LDR_INVERT`), hysteresis quạt.
- **Xong khi:** đổi nhiệt độ/ánh sáng trong Wokwi → LED đổi theo, dashboard cập nhật; RPC `setLight/setFan/setMode` hoạt động.

## E4 – Dashboard, luật, cảnh báo (ThingsBoard)
- Dashboard Phòng 1: trạng thái cửa, lịch sử quẹt thẻ, nút mở/khoá.
- Dashboard Phòng 2: nhiệt độ, độ ẩm, độ sáng (biểu đồ), công tắc đèn/quạt, chế độ auto/manual.
- Rule chain: quẹt sai thẻ ≥3 lần → alarm + còi; chuyển động ngoài giờ → alarm; nhiệt độ quá cao → alarm.
- Thông báo email/Telegram khi có alarm.
- **Xong khi:** mô phỏng được cả 3 tình huống alarm và nhận thông báo.

## E5 – Web Next.js
- Dựng project `web/` (Next.js + TypeScript), đăng nhập bằng tài khoản ThingsBoard (JWT).
- Trang tổng quan 2 phòng, dữ liệu realtime qua WebSocket.
- Điều khiển: mở cửa, bật/tắt đèn/quạt (RPC).
- Trang lịch sử ra/vào (lọc theo ngày, thẻ).
- Quản lý thẻ hợp lệ (đọc/ghi attribute).
- **Xong khi:** thao tác hoàn toàn từ web, không cần mở giao diện ThingsBoard.

## E6 – FastAPI (tuỳ chọn)
- Chỉ làm khi ThingsBoard không đáp ứng: báo cáo tuỳ biến, ánh xạ UID ↔ tên nhân viên, tích hợp ngoài.
- Giữ token/secret phía server, web gọi qua API này.
- **Quyết định ở cuối E5.**

## E7 – Phần cứng thật (tuỳ chọn)
- Mua ESP32-S3 DevKitC-1 ×2, linh kiện theo sơ đồ.
- Build bằng PlatformIO, nạp và test từng phòng, tinh chỉnh ngưỡng thực tế.

## E8 – Tài liệu & demo
- README chạy nhanh, sơ đồ kiến trúc, sơ đồ nối dây.
- Kịch bản demo (quẹt thẻ, nóng → quạt, tối → đèn, alarm).
- Báo cáo/slide.

## E0 – Nền tảng repo (đã xong)
- Repo, `.gitignore`, quy tắc `CLAUDE.md` (cá nhân, không push), cấu trúc thư mục, kế hoạch.
