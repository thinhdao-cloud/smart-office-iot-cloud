# Đặc tả SmartOffice

**Bản nháp để nhóm thống nhất phạm vi và cách nghiệm thu · 29/11/2026**

## 1. Mục tiêu dự án

SmartOffice giúp nhân viên vào văn phòng bằng thẻ và giúp người trực biết ai vừa quẹt thẻ, phòng có người hay không, nhiệt độ ra sao và thiết bị nào đang bật. Người trực có thể điều khiển quạt, đèn và xem cảnh báo từ web, điện thoại hoặc máy tính Windows. Hai khu vực được mô phỏng bằng ESP32-S3 trên Wokwi. Phần cứng thật là mục tiêu tùy chọn (E9).

Với môn Thiết kế Hệ thống Nhúng, nhóm cần trình diễn cả đường đi từ cảm biến đến giao diện và đường lệnh quay về thiết bị. “Custom ThingsBoard” là backend nhóm tự viết để nhận dữ liệu, lưu lịch sử, chạy luật và cung cấp API cho các ứng dụng. ThingsBoard CE đóng vai trò tham chiếu khi nhóm giải thích kiến trúc trong báo cáo. [Kế hoạch môn học và bảng đối chiếu](1PLAN.md)

## 2. Mỗi module chịu trách nhiệm gì?

| Module | Đầu vào và trách nhiệm | Đầu ra và bên sử dụng |
|---|---|---|
| Khu 1 · cửa và phòng họp (E1) | Đọc thẻ RFID và cảm biến chuyển động PIR. Firmware xét quyền thẻ, điều khiển servo cửa và phản hồi tại chỗ. | Gửi kết quả quẹt thẻ và trạng thái có người qua MQTT để backend ghi nhận. [Firmware khu 1](../firmware/room1-door/Wokwi/sketch.ino) |
| Khu 2 · phòng làm việc (E2) | Đọc nhiệt độ, độ ẩm và ánh sáng. Firmware chạy tự động riêng cho quạt và đèn, đồng thời nhận lệnh từ backend. | Điều khiển hai đầu ra mô phỏng bằng LED và gửi số đo cùng trạng thái thiết bị về backend. [Firmware khu 2](../firmware/room2-office/Wokwi/sketch.ino) |
| Broker MQTT và bộ giả lập | Broker chuyển bản tin giữa các node và backend. Khi phát triển giao diện, mock có thể đóng vai hai node. | Backend nhận telemetry, node nhận lệnh điều khiển. Mock mặc định dùng chung broker và topic với bản cloud. [Bộ giả lập](../backend/mock_nodes.py) |
| Mini-ThingsBoard (E3) | Nhận telemetry, lưu số đo, nhật ký cửa và cảnh báo vào SQLite hoặc Postgres. Xét luật quá nhiệt, thẻ bị từ chối và chuyển động khi bật an ninh. | Cấp REST API chung cho các client, phát lệnh MQTT tới thiết bị và gửi Telegram khi có cảnh báo nếu đã cấu hình bot. [Server](../backend/server.py) |
| Web và PWA (E4) | Người trực dùng trình duyệt để quan sát, điều khiển và xem cảnh báo. | Dashboard quản trị tại `/` có biểu đồ và xuất CSV chấm công. Giao diện điện thoại tại `/mobile`. Bản Render phục vụ HTML nhúng trong server; thư mục [web](../web/) chứa bản tách riêng. |
| Android (E5) | Ứng dụng Flutter đọc REST API và gửi lệnh tới URL server đã chọn. | Người dùng thao tác trên điện thoại qua APK. Cần kiểm tra bản APK phát hành có hỗ trợ nhập API key. [Mã Flutter](../mobile_app/lib/main.dart) |
| Windows (E6) | Ứng dụng Tkinter đọc trạng thái, gửi lệnh và yêu cầu xuất nhật ký qua cùng REST API. | Người trực theo dõi và điều khiển tại máy bàn. [Ứng dụng desktop](../desktop/desktop_app.py) |
| Triển khai và báo cáo (E3, E7, E8) | Render chạy backend dùng chung. Docker Compose hỗ trợ chạy local và mở ThingsBoard CE tham chiếu. | Team có môi trường demo, bảng đối chiếu kiến trúc và bằng chứng cho báo cáo AI-Augmented SDLC. [Hạ tầng](../infra/README.md) |

## 3. Các module phối hợp thế nào?

~~~mermaid
flowchart LR
    Z["ESP32 khu 1, khu 2 hoặc mock"] -->|Telemetry| B["Broker MQTT"]
    B -->|Telemetry| S["Mini-ThingsBoard"]
    S -->|Lệnh điều khiển| B
    B -->|Lệnh điều khiển| Z
    S <--> D["SQLite hoặc Postgres"]
    C["Web · PWA · Android · Windows"] -->|Đọc trạng thái hoặc gửi lệnh REST| S
    S -->|Trạng thái, lịch sử, cảnh báo| C
    S -->|Cảnh báo đã cấu hình| T["Telegram"]
~~~

**Ví dụ bật quạt từ Android.** App gửi `POST /api/rpc` với `{"method":"setFan","params":true}`. Server phát lệnh MQTT. Khu 2 chuyển quạt sang điều khiển tay, bật đầu ra, rồi gửi lại trạng thái. Khi nghiệm thu, đối chiếu LED quạt trên Wokwi và lần đọc telemetry tiếp theo trên web. Phản hồi `sent` của REST chỉ xác nhận server đã xử lý yêu cầu gửi.

**Giao diện chung.** Các client đọc `GET /api/telemetry/latest` để lấy trạng thái hiện tại, lịch sử môi trường, nhật ký cửa và cảnh báo. Dashboard xuất nhật ký cửa qua `GET /api/export/csv`. Khi bật API key, hai thao tác ghi `POST /api/rpc` và `POST /api/alarms/clear` cần header `X-API-Key`. [Hướng dẫn backend](../backend/README.md)

## 4. Khi nào có thể nghiệm thu?

| Tình huống demo | Kết quả team cần quan sát |
|---|---|
| Nhân viên quẹt thẻ hợp lệ rồi thử một thẻ lạ | Lần đầu cửa mở rồi tự khóa. Lần sau cửa giữ khóa. Nhật ký có cả hai lượt với kết quả tương ứng, dashboard có cảnh báo cho thẻ lạ. |
| Bật chế độ an ninh rồi tạo chuyển động ở khu 1 | Backend tạo cảnh báo xâm nhập. Khi tắt an ninh và tạo chuyển động mới, trạng thái có người vẫn cập nhật mà không phát sinh cảnh báo xâm nhập mới. |
| Tăng nhiệt độ khu 2 lên trên 35 °C | Server ghi cảnh báo quá nhiệt và yêu cầu bật chế độ quạt tự động. Quan sát quạt tại node và cảnh báo trên giao diện. Nếu bật Telegram, đối chiếu tin nhận được. |
| Để đèn tự động, làm tối phòng rồi điều khiển quạt bằng tay | Đèn tự bật khi tối. Đổi quạt sang điều khiển tay vẫn giữ chế độ tự động của đèn. Kiểm tra trạng thái từ một client thứ hai. |
| Xuất CSV sau khi quẹt thẻ, rồi khởi động lại bản dùng Postgres | CSV có thời điểm và kết quả quẹt thẻ. Sau khi server chạy lại, lượt quẹt trước đó vẫn xuất hiện trong nhật ký. |

## 5. Team cần làm gì tiếp?

1. **Backend và triển khai.** Chốt E3 bằng bản Render có `/api/health`, xác nhận kết nối MQTT, dữ liệu Postgres còn sau redeploy và Telegram nhận được cảnh báo thật. Ngày 29/11/2026, API telemetry trên Render trả 200 còn health trả 404.
2. **Ứng dụng.** Build và thử APK mới trước khi bật API key trên Render. Sau đó thử thao tác điều khiển có key từ Android, web và desktop. Khi sửa web, kiểm tra đúng giao diện mà server thực tế phục vụ.
3. **Firmware và tích hợp.** Chạy các tình huống ở mục 4 trên hai mô hình Wokwi. Ghi nhận kết quả ở cả thiết bị và client. Dùng thư mục Wokwi làm bản firmware tham chiếu hiện tại.
4. **Báo cáo và demo.** Lưu bằng chứng từ từng tình huống, liên hệ với thành phần tương ứng của ThingsBoard CE và tổng hợp vào báo cáo, slide. Theo dõi bảo mật broker MQTT ở E10 và việc đồng bộ mã, test, CI ở E11.

**Những điểm nhóm cần chốt.** Ai phụ trách nghiệm thu từng module và ai chạy demo tích hợp? Bản nộp yêu cầu Telegram, Postgres và broker có xác thực ở mức nào? Nội dung trên bám kế hoạch và mã hiện có; tiêu chí ở mục 4 là đề xuất để nhóm duyệt. Cập nhật tiến độ thực hiện tại [EPICS.md](EPICS.md).
