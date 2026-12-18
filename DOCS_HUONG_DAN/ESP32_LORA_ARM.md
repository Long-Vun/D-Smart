# Kiểm tra kết nối ESP32-WROOM và SpeedyBee F405 Mini

**Tháo hết cánh quạt trước khi cấp nguồn thử trên bàn. Giữ DISARM trong toàn bộ quy trình.** Giữ nguyên kiểm tra PreArm và failsafe của ArduCopter. Không dùng lệnh ARM để thử đường truyền.

## 1. Xác định thiết bị

ESP32-WROOM là tên mô-đun vi điều khiển. Hãy đọc mã trên bo radio ở cả hai đầu. Cần một đường MAVLink nhị phân hai chiều từ UART của FC qua cặp radio, qua ESP32 dưới đất, đến USB của máy mở trình duyệt. Khi dùng Render, trình duyệt chuyển tiếp dữ liệu qua WebSocket đến máy chủ. Đứt mạng hoặc máy chủ chậm cũng có thể làm web báo mất tín hiệu.

| Thiết bị dưới đất | Cách sử dụng |
| --- | --- |
| Đã có firmware chuyển tiếp MAVLink hai chiều | Giữ firmware hiện có. Chọn đúng baud USB của nó. |
| Modem UART có TXD/RXD, hỗ trợ truyền trong suốt hai chiều | Có thể dùng chương trình mẫu ở mục 2 sau khi xác minh phần cứng. |
| Module nối SPI qua SCK/MISO/MOSI/NSS hoặc chưa biết mã | Dừng ở bước nhận dạng. Cần driver và giao thức tương thích với đầu trên UAV. Không nạp mẫu UART. |
| ESP32 chạy esp32_e01_ground_rx của dự án | Chương trình này nhận báo cáo bãi xe. Dữ liệu JSON đó không cung cấp đường điều khiển MAVLink. |

Trên UAV, kiểm tra đúng cổng UART theo sơ đồ bản FC đang dùng và cấu hình SERIAL tương ứng trong ArduCopter. Cổng phải truyền MAVLink, baud khớp modem phía UAV. Hai radio phải tương thích và hỗ trợ cả chiều đi lẫn chiều về. Tránh nối chung hai chân phát trên cùng đường RX. Không suy ra số SERIAL từ tên in trên bo.

## 2. Mẫu UART tùy chọn cho trạm mặt đất

Tệp `3_CODE_THUAT_TOAN/esp32_wroom_mavlink_uart/esp32_wroom_mavlink_uart.ino` dành cho DevKit dùng ESP32-WROOM có USB nối UART0 và hai chân GPIO16/17 còn trống. Ngắt nguồn trước khi đấu. Kiểm tra điện áp logic tương thích 3,3 V, nguồn và dòng điện theo tài liệu của modem. Bảng chỉ mô tả tín hiệu.

| ESP32 | Modem mặt đất |
| --- | --- |
| GPIO16, RX UART2 | TXD |
| GPIO17, TX UART2 | RXD |
| GND | GND |

Giữ bản sao firmware cũ. Chỉ sau khi xác nhận đúng phần cứng mới mở mẫu trong Arduino IDE, chọn đúng bo ESP32 và đặt `RADIO_BAUD` bằng baud UART thực của modem mặt đất. **9600 chỉ là giá trị ví dụ**. Mẫu dùng 8N1, cổng USB của mẫu dùng 115200. Baud USB, baud UART modem và tốc độ truyền qua sóng là các thông số riêng. Chương trình chỉ chuyển byte, không cấu hình kênh radio, chân chọn chế độ, kiểm soát luồng AUX hay bộ đệm của modem. Không trộn log hoặc JSON trên cùng cổng.

## 3. Kiểm tra trên web khi DISARM

1. Cập nhật cả giao diện và máy chủ từ cùng bản mã. Tải lại trang bằng Ctrl+F5. Dùng Chrome hoặc Edge trên máy tính qua HTTPS hoặc localhost. Đăng nhập quản trị.
2. Đóng Serial Monitor, Mission Planner và chương trình khác đang giữ COM. Ngắt mô phỏng hoặc kết nối FC khác trước khi chọn USB. Nếu K230 đang chuyển tiếp MAVLink qua Wi-Fi, kiểm tra để tránh hai phiên cùng điều khiển FC.
3. Mở **Trạm Bay UAV GCS**, chọn baud USB đang dùng, chọn **LoRa / ESP32 qua USB** rồi chọn COM của ESP32. Với mẫu ở trên chọn 115200. Khi ở Render, cổng COM nằm trên máy của người dùng.
4. Chờ tối đa 12 giây cho HEARTBEAT đầu tiên. Quan sát số byte RX/TX, thời gian từ HEARTBEAT gần nhất và trạng thái FC. Chế độ LoRa bỏ yêu cầu tăng tần suất các luồng dữ liệu. Lưu lượng sẵn có từ FC vẫn có thể vượt khả năng của radio.
5. Khi HEARTBEAT ổn định, FC đang DISARM và không ở chế độ chỉ giám sát, chọn **Kiểm tra PreArm** một lần. Nút này gửi lệnh 401. Phản hồi ACK 401 cho biết FC đã trả lời yêu cầu kiểm tra. Ngay cả ACCEPTED cũng chưa kết luận đạt PreArm. Xem SYS_STATUS nếu có và các thông báo từ FC trong 30 giây gần nhất.

| Dấu hiệu | Kiểm tra tiếp |
| --- | --- |
| Không mở được COM | Quyền truy cập trình duyệt, cáp USB dữ liệu, driver và ứng dụng đang giữ cổng. |
| USB RX bằng 0 | Nguồn, COM, firmware và đường dữ liệu từ modem vào ESP32. |
| RX tăng nhưng thiếu HEARTBEAT | Phân biệt dữ liệu JSON, log khởi động và MAVLink. Đối chiếu baud, loại radio và cổng UART của FC. |
| Có HEARTBEAT nhưng không có ACK 401 | Kiểm tra đường ngược từ USB tới RX của FC, khả năng hỗ trợ lệnh, băng thông và độ trễ. TX chỉ đếm byte trình duyệt ghi vào USB. |
| WARN hoặc mất tín hiệu | Web khóa ARM khi thiếu HEARTBEAT quá 4 giây hoặc khi luồng cập nhật web bị gián đoạn. Không tăng timeout để che lỗi. |
| Có ACK kèm PreArm hoặc ARM bị từ chối | Đọc nguyên văn lỗi của FC. Xử lý nguyên nhân trước khi vận hành. Bản web này cũng khóa ARM khi FC thật đang ở AUTO. |
| Kéo hết thanh nhưng chưa xác nhận được | Kiểm tra trực tiếp trạng thái FC và tay điều khiển. Mất ACK không bảo đảm lệnh chưa tới FC. Không gửi lặp lại. |

Có thể đối chiếu với Mission Planner khi kết nối trực tiếp FC qua USB trên bàn, vẫn giữ DISARM và tháo cánh. Nếu FC báo trạng thái tốt trực tiếp nhưng mất HEARTBEAT qua radio, ưu tiên kiểm tra đường radio và phần chuyển tiếp. Khi cần hỗ trợ, gửi ảnh rõ mã hai radio, dây phía FC cùng ảnh RX/TX và cảnh báo. Che khóa, mật khẩu và mã phiên.

## Phạm vi kiểm thử

Đã kiểm tra trên máy tính bằng Web Serial giả lập, bản tin MAVLink mô phỏng và kiểm thử tự động. Mẫu UART được kiểm tra chuyển byte với cổng nối tiếp giả lập. Chưa biên dịch bằng bộ công cụ ESP32 hay thử trên bo và radio thật. Kết quả trên bàn không xác nhận khả năng bay.

- [ArduPilot hướng dẫn kiểm tra động cơ khi đã tháo cánh](https://ardupilot.org/copter/docs/connect-escs-and-motors.html)
- [ArduPilot giải thích các lỗi PreArm](https://ardupilot.org/copter/docs/common-prearm-safety-checks.html)
- [MAVLink mô tả lệnh 401](https://mavlink.io/en/messages/common.html#MAV_CMD_RUN_PREARM_CHECKS)
- [Espressif mô tả chân ESP32-DevKitC V4](https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32/esp32-devkitc/user_guide.html)

## Bảng chẩn đoán HGLRC M100 và LiPo 4S

Trong Trạm Bay UAV GCS, xem **Chẩn đoán trước chuyến bay** ngay trên phần Động cơ & Cất cánh. Tên M100 và 4S mô tả cấu hình dự kiến. MAVLink không xác minh mẫu phần cứng hay số cell từ các bản tin này.

- GPS 1 đọc GPS_RAW_INT trong 3 giây gần nhất. Nếu không biết số vệ tinh hoặc HDOP, web bỏ trống thông số đó. GPS2 không thay thế GPS 1 trong bảng này. Home chỉ ghi nhận khi FC đã gửi HOME_POSITION hợp lệ trong phiên. Kiểm tra lại vị trí thực trước khi sử dụng Home.
- La bàn, bộ thu RC, điện áp cả bộ pin và PreArm dựa vào SYS_STATUS trong 4 giây gần nhất. Nếu FC không công bố trạng thái cảm biến hoặc không bật bit tương ứng, bảng hiện Chưa rõ. Với M100 loại 6 chân, đối chiếu ký hiệu trên module trước khi kiểm tra SDA và SCL. Ngắt nguồn trước khi kiểm tra dây.
- Cảnh báo gần đây lấy từ nhật ký FC trong 30 giây. Sau khi xử lý một lỗi, thông báo cũ có thể còn hiển thị trong khoảng này. Khi mất liên lạc, bảng ẩn các chỉ số. Gói tin đến trễ qua mạng có thể làm số đo trễ so với thực tế.
- Khi DISARM, nút Kiểm tra PreArm có thể xác minh phản hồi hai chiều. ACK 401 gần nhất hiển thị trong 10 giây ngay cả khi FC từ chối kiểm tra. Không dùng chỉ báo này để kết luận có thể cất cánh.
- Để xem cấu hình đã lưu, xuất file từ Mission Planner qua Full Parameter List, chọn Save to file. Trong bảng chọn Đọc file .param từ Mission Planner. Hỗ trợ .param và .parm dạng tên,giá trị hoặc tên cách giá trị bằng khoảng trắng, tối đa 1 MB. Chỉ các trường liên quan tới GCS, RC, pin, GPS và la bàn được hiển thị. File được đọc cục bộ, không ghi thông số vào FC. Khi đổi UAV hãy chọn lại file của UAV đó. Kiểm tra bảo vệ khi mất kết nối GCS trên FC trước khi sử dụng hệ thống chỉ điều khiển bằng web.

Cập nhật máy chủ và giao diện cùng phiên bản, sau đó tải lại trang. Không cần cài Mission Planner trên máy chủ. Không đưa file thông số cá nhân hay bộ cài Mission Planner lên GitHub.
