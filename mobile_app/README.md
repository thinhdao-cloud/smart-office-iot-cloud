# SmartOffice Mobile App (Flutter – E5)

Ứng dụng Android đồng hành kết nối trực tiếp tới Mini-ThingsBoard REST API (`backend/server.py`).

## Tính năng
- Theo dõi real-time: Nhiệt độ, Độ ẩm, Ánh sáng (LDR), trạng thái phòng họp (PIR), nhân viên quẹt thẻ gần nhất.
- Điều khiển RPC độc lập: Quạt (ON / OFF / AUTO), Đèn (ON / OFF / AUTO), chế độ an ninh ngoài giờ (ARM / DISARM), AUTO ALL.
- Hiển thị cảnh báo hệ thống (Alarm) + nút **CLEAR** và **5 lượt quẹt thẻ RFID gần nhất**.
- Cài đặt **Server URL** & **API Key (`X-API-Key`)** qua biểu tượng ⚙️, tự động lưu trên máy (`shared_preferences`), có nút **Test** kiểm tra `/api/health`.

## Cách build file `.apk`

### Cách 1: Tự động bằng GitHub Actions (Khuyên dùng – không cần cài Flutter)
1. Push code lên GitHub (hoặc vào tab **Actions → Build SmartOffice Android APK → Run workflow**).
2. Chờ workflow chạy xong (~2–3 phút), tải artifact `SmartOffice_Android.apk` về cài lên điện thoại Android.

### Cách 2: Build trên FlutLab (online)
1. Tạo project mới trên [FlutLab.io](https://flutlab.io/).
2. Copy nội dung `mobile_app/pubspec.yaml` và `mobile_app/lib/main.dart` vào project.
3. Nhấn **Build → Build Android APK** và tải file `.apk`.

### Cách 3: Build local (nếu đã cài Flutter SDK)
```bash
cd mobile_app
flutter create --platforms=android --project-name=smart_office_mobile .
flutter pub get
flutter build apk --release
```
File đầu ra: `mobile_app/build/app/outputs/flutter-apk/app-release.apk`.
