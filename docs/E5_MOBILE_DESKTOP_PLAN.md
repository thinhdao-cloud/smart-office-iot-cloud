# Kế hoạch triển khai E5 (Mobile App) & Nâng cấp E6 (Desktop App)

## 1. Hiện trạng trước khi nâng cấp
- **Backend (`backend/server.py`)**: Đã có đầy đủ REST API (`/api/telemetry/latest`, `/api/rpc`, `/api/alarms/clear`, `/api/health`, `/api/export/csv`) và xác thực `X-API-Key`.
- **Mobile (`mobile_app/`)**: Đã có khung Flutter (`lib/main.dart`, `pubspec.yaml`), nhưng:
  - Chưa lưu bền vững `serverUrl` / `apiKey` (mất khi tắt app).
  - Thiếu kiểm tra `mounted` & null-safety khi parse JSON, chưa xử lý dấu `/` cuối URL.
  - Chưa hiển thị **lịch sử quẹt thẻ RFID** (có trên Web & Desktop).
  - Chưa có nút kiểm tra kết nối `/api/health` trong hộp thoại ⚙️.
  - Máy local chưa cài Flutter SDK → cần thêm **GitHub Actions** để tự động build `.apk` (song song với hướng dẫn FlutLab).
- **Desktop (`desktop/desktop_app.py`)**: Đã chạy Tkinter, nhưng:
  - `API_BASE` đang hardcode, `API_KEY` chỉ đọc từ biến môi trường `SMART_OFFICE_API_KEY`.
  - Chưa có giao diện **⚙️ Cài đặt** (đổi Server URL, API Key ngay trong app và lưu file cấu hình).
  - Chưa báo lỗi **401 Unauthorized** lên UI khi gửi RPC / Clear Alarm sai hoặc thiếu API key.
  - Chưa có test tự động với server bật `API_KEY`.

## 2. Phạm vi thực hiện & Trạng thái

### Phần A – Desktop App (`desktop/desktop_app.py`) ✅
1. Thêm hộp thoại **⚙️ Settings** cho phép cấu hình `Server URL` và `API Key` ngay trong app, lưu vào `~/.smartoffice_desktop.json` (vẫn hỗ trợ `SMART_OFFICE_API_KEY` làm fallback).
2. Thêm nút **Test `/api/health`** trong Settings.
3. Chuẩn hóa URL (bỏ `/` cuối), xử lý và hiển thị rõ lỗi `401 Unauthorized` / lỗi mạng trên thanh trạng thái khi gọi `/api/rpc` hoặc `/api/alarms/clear`.
4. Bọc `winsound` trong `try/except` để an toàn đa nền tảng và chuẩn hóa format code PEP 8.
5. Viết bộ test tự động `desktop/test_desktop_app.py` (dựng mock HTTP server có kiểm tra `X-API-Key`) và chạy kiểm chứng bằng Python 3.11 (**5/5 pass**).

### Phần B – Mobile App (`mobile_app/`) ✅ (chờ build `.apk` trên CI/FlutLab)
1. Thêm `shared_preferences` vào `mobile_app/pubspec.yaml` để lưu `serverUrl` và `apiKey` trên điện thoại.
2. Nâng cấp `mobile_app/lib/main.dart`:
   - Sửa null-safety khi parse JSON và thêm kiểm tra `mounted` trước `setState`.
   - Chuẩn hóa URL (bỏ `/` cuối) và thêm nút **Test** (`/api/health`) trong hộp thoại ⚙️.
   - Bổ sung thẻ **Recent RFID Access Logs** (hiển thị 5 lượt quẹt thẻ gần nhất).
   - Hiển thị SnackBar rõ ràng khi lỗi mạng hoặc sai API key (`401`).
3. Thêm workflow `.github/workflows/build-mobile-apk.yml` để tự động build `SmartOffice_Android.apk` trên GitHub Actions khi push code `mobile_app/**` (hoặc chạy thủ công), kèm hướng dẫn chi tiết trong `mobile_app/README.md`.

### Phần C – Cập nhật tài liệu ✅
- Cập nhật trạng thái E5 & E6 trong `docs/EPICS.md`.
- Lưu kế hoạch triển khai này tại `docs/E5_MOBILE_DESKTOP_PLAN.md`.
