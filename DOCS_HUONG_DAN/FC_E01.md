# Giám sát SpeedyBee qua K230 và E01

## Lắp và kiểm tra trên bàn

- Tháo cánh quạt, ngắt USB và các nguồn trước khi đấu. Giữ UART3 ở nguyên trạng vì đang có thiết bị nối ra anten. Xác nhận T2/R2 và SBUS trên FC không được dùng và SERIAL2 không phải kênh nhận tay cầm. Không chuyển đổi UART đang dùng cho RC.
- Nếu dùng UART2 trống của SpeedyBee F405 Mini, nối T2 của FC tới 12/RX2 tại giắc trắng 4 chân K230 Mini. Nối GND hai bo nếu hai nguồn cho phép chung mass và kiểm tra logic 3,3 V. Để hở 11/TX2 và 3V3. Không nối thêm nguồn từ FC vào K230. Chỉ nhận một chiều, không gửi heartbeat GCS, không ARM hoặc thay đổi Mission.
- Sao lưu tham số ArduCopter. Nếu đúng UART2 trống, chọn SERIAL2_PROTOCOL = 2 và SERIAL2_BAUD = 57 cho 57600 baud. Kiểm tra UART không đảo mức, không dùng half duplex. Khởi động lại FC và kiểm tra lại receiver. Kiểm tra các bản tin được phát trên cổng. K230 không chủ động yêu cầu luồng. Nếu chưa có GPS_RAW_INT, GLOBAL_POSITION_INT, SYS_STATUS hoặc HOME_POSITION thì ô tương ứng có thể trống dù đã có HEARTBEAT. Không chỉnh các cổng khác để thử.
- Dùng K230_Check_FC_UART2.py trong CanMV IDE khi dừng main.py để kiểm tra trước. FC_HEARTBEAT_OK xác nhận đường nhận. Không ghi đè main.py bằng file thử. Xác nhận FC_SYSID khớp SYSID_THISMAV của FC và FC_BAUD khớp cổng phát.
- K230 chạy main.py mới và hai kmodel. Trong k230_local.py giữ cấu hình mạng và chân E01 đã kiểm tra. Thêm FC_RX_ENABLED = True, FC_SYSID = 1 và FC_BAUD = 57600 trên các dòng riêng nếu dùng giá trị mẫu. Nếu sử dụng file mới, mục RF_E01_ENABLED vẫn tắt cho tới khi xác minh 5 dây SPI. Chỉ thay cấu hình khi đã ngắt nguồn động cơ.
- Nạp lại esp32_e01_ground_rx.ino cho ESP32-WROOM. Dùng cùng kênh 108 trên hai đầu. Bản ESP32 cũ bỏ qua loại bản tin 4. Mở D-Smart đã cập nhật, đăng nhập và chọn Trạm Bay UAV GCS → FC qua K230 · Chỉ giám sát → Mở ESP32 E01 (USB). Dùng Chrome hoặc Edge, chọn cổng của ESP32. Không mở đồng thời Serial Monitor. Kiểm tra số xe, pin, chế độ và tọa độ so với Mission Planner. GCS báo DISCONNECTED khi không có đường điều khiển hai chiều là bình thường.

## Đường truyền

Mỗi chu kỳ khoảng một giây, E01 truyền bản tin bãi xe và một bản tin FC riêng. Tùy tốc độ AI hoặc nhiễu sóng, thời gian giữa các lần nhận có thể lâu hơn. Nếu KPU, camera hoặc chương trình K230 dừng, cả hai gói có thể dừng. Không dùng kênh này làm nguồn duy nhất để điều khiển hoặc bảo đảm an toàn bay. CRC kiểm tra lỗi đường truyền, không xác thực nguồn. Không dùng số liệu giả lập để hiệu chỉnh cảm biến.

Khi dùng parking_dual và bật số liệu IP, K230 gửi kèm FC qua mạng tới máy chủ. Web ưu tiên gói E01 mới trên máy trạm. Chế độ Chỉ E01 dừng gửi hình và số liệu IP, vẫn thăm dò lệnh qua mạng. Với parking_rf, K230 không dùng IP. Gói FC từ ESP32 qua Web Serial hiển thị tại trình duyệt gắn USB, không tự chuyển tiếp tới các máy khác. Khi máy trạm cũng mất mạng, cần chuẩn bị D-Smart local từ trước.

Gói FC 18 byte theo thứ tự little endian gồm AA 55, loại 04, cờ heartbeat/armed/GPS, vĩ độ và kinh độ int32 nhân 10^7, REL int16 đơn vị 0,1 m, pin uint8 đơn vị 0,1 V, mã mode uint8 và CRC16. REL chỉ hiện nếu có vị trí 3D mới và đã nhận HOME_POSITION trong 120 giây. Giá trị này so với HOME, không phải khoảng cách đến mặt đất. Hết 3 giây không có GPS mới hoặc 4 giây không có heartbeat, K230 bỏ trường hết hạn trong gói kế tiếp. Trình duyệt ẩn gói quá 5 giây. Pin dùng SYS_STATUS, chỉ hỗ trợ hiển thị 1,0 đến 25,4 V, chưa kiểm tra độ chính xác trên pin LiPo thật.
