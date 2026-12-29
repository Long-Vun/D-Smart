# D-Smart • Camera và trạm E01

## Chọn cách vận hành

- parking_dual cho phép chuyển bằng web. Bình thường K230 gửi ảnh JPEG 224×224 (tối đa 10 khung/giây), số liệu nhận diện IP và gói E01 mỗi giây nếu đã bật RF. Mạng 4G cần bộ phát Wi-Fi tương thích. Khi mất mạng, AI và E01 tiếp tục chạy tại bo. K230 thử kết nối lại, chỉ giữ ảnh và số liệu mới nhất.
- Bấm **Quét bãi · Chỉ E01** khi đang nhận gói mới qua USB. Chờ chữ **Chỉ RF** trong trạng thái trạm. Khi đó K230 vẫn chụp cho AI nhưng ngừng gửi video và số liệu bãi xe qua IP. K230 vẫn kiểm tra lệnh web khoảng 2,5 giây/lần khi có mạng. Bấm **Video + số liệu** để mở lại. Một gói đang truyền có thể hoàn tất trước khi chuyển. Nếu không có kết nối IP, thay đổi trên web chỉ tới bo khi nối lại. Hai công tắc IP cũ vẫn có thể thay đổi lựa chọn. Máy chủ lưu lựa chọn trong RAM.
- parking_rf dùng cho chuyến quét cần tắt hoàn toàn kết nối IP trên K230. Chọn trong k230_local.py trước khi bật bo. Không thể bật lại video từ web trong chế độ này. Đổi về parking_dual và khởi động lại trên mặt đất.
- Hai chế độ này chỉ phục vụ camera và số liệu. Không khởi động MAVLink, không thay đổi RC, không điều khiển động cơ, không theo dõi chế độ bay và không tự nhận biết lúc bắt đầu quét. Không dùng nếu FC đang phụ thuộc heartbeat GCS từ K230. Không dùng để thay bộ thu ELRS.

## K230 Mini 01Studio

1. Tháo cánh quạt và sao lưu thẻ. Giữ file cũ chứa thông tin riêng ngoài Git. Trong gói thiết bị, mở thư mục chứa tao_cau_hinh.py trên máy tính, chạy lệnh sau, thay đường dẫn bằng file gốc của bạn.

    python tao_cau_hinh.py "D:\backup\k230_mini_cam_streamer.py"

2. Công cụ chỉ lấy các giá trị cấu hình dạng hằng, không chạy file cũ và không ghi đè. Có thể tự sao chép parking_local.example.py thành k230_local.py rồi điền thủ công. Kiểm tra WEB_SERVER_URL theo đúng nơi mở web, ví dụ https://d-smart-1.onrender.com nếu dùng Render. DEVICE_KEY phải khớp K230_DEVICE_KEY trên máy chủ. Giữ kín khóa, mật khẩu và file k230_local.py. Nếu đã công khai, hãy đổi khóa và mật khẩu.
3. Ngắt mọi nguồn. Dò dây theo nhãn chân của module E01 hoặc đo thông mạch. Ghi lại đúng thứ tự CE, CSN, SCK, MOSI, MISO vào RF_E01_PINS, dạng bộ 5 số GPIO khác nhau trong nhóm 3, 4, 41, 42, 43, 46, 47 của header 10 chân. Không dùng số thứ tự của giắc hoặc dựa vào màu dây. Kiểm tra chân khác đang sử dụng, nguồn phù hợp và anten. Chỉ đặt RF_E01_ENABLED = True sau khi xác minh. Bản mẫu để False. Nếu thiếu cấu hình, parking_dual chỉ chạy IP và parking_rf từ chối chạy.
4. Chép main.py và k230_local.py vào gốc /sdcard, chép thư mục k230_models cùng hai file kmodel vào /sdcard/k230_models. Gói đầy đủ dùng 3_CODE_THUAT_TOAN/k230_mini_cam_streamer.py làm main.py và hai model từ 2_MODELS/exported_k230_models. Không dùng k230_local.example.py của đường MAVLink cho chế độ này.
5. Kiểm tra CanMV IDE có E01 READY và ACK=True. READY chỉ xác nhận truy cập SPI. ACK xác nhận radio đầu nhận đã phản hồi. Máy thu và web cần kiểm tra tiếp. Nếu không có ACK, kiểm tra anten, nguồn, dây, cùng kênh 118, tốc độ 250 kbps và địa chỉ DSP01 ở hai đầu.

## ESP32-WROOM và trình duyệt

1. E01-2G4M27SX dùng SPI nRF24L01P. Cần một module tương thích ở mỗi đầu. Không nối trực tiếp E01 với UART của FC. Thông số hãng tại https://www.ebyte.com/product/1000.html
2. Trên ESP32-WROOM, CE GPIO22, CSN GPIO21, SCK GPIO18, MISO GPIO19, MOSI GPIO23. Nguồn 3,3 V ổn định đủ dòng theo tài liệu module, GND chung, không cấp 5 V vào module. Gắn anten trước khi cấp điện. Kiểm tra nhiễu với ELRS và Wi-Fi 2,4 GHz khi thử trên bàn. Không suy ra tầm hoạt động từ thử nghiệm phần mềm.
3. Cài RF24 của TMRh20 trong Arduino IDE. Nạp esp32_e01_ground_rx/esp32_e01_ground_rx.ino. Đóng Serial Monitor. Cắm USB máy tính, mở Chrome hoặc Edge trên HTTPS hoặc localhost, đăng nhập quản trị và chọn ESP32 E01 (USB). Không chọn cổng LoRa/MAVLink ở GCS. Dữ liệu đến web qua ESP32 ở 115200 baud. Muốn đồng bộ Render thì máy tính dưới đất cần mạng. Nếu trạm không có Internet, dùng phiên bản D-Smart chạy local và kiểm tra trước.
4. Gói RF 18 byte gồm mã loại, số vòng, số khung hình, số xe, tổng ô, ô có xe, ô trống, lần quét cuối, thời lượng, số thứ tự, đồng bộ và CRC16. Giới hạn từng bộ đếm xe và ô là 255. Đây là tổng hợp của bộ đếm trên K230. Đổi chế độ truyền không tự tạo hay kết thúc vòng đếm. Bản tin loại 3 báo chỉ RF. Không cộng số xe nhận qua hai đường. Sau 5 giây thiếu gói web báo cũ. Không coi số cũ là trạng thái hiện tại.
5. Thử trên bàn, xác nhận số thứ tự gói tăng, chuyển chỉ RF, tắt hotspot của K230 và quan sát gói vẫn tăng. Bật lại mạng rồi bấm Video + số liệu. Không ARM khi thử.

## Web

Bản đầy đủ đã gộp mã web, K230, ESP32 và tài liệu. Cập nhật máy chủ từ mã mới rồi tải lại trang bằng Ctrl+F5. Bản thiết bị riêng chỉ chứa phần cứng và hướng dẫn, không cập nhật giao diện. Không đưa thư mục chứa cấu hình thật lên GitHub.
