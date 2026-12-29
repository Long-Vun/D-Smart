# D-Smart • Quét bãi và theo dõi mưa

## Bắt đầu

Bản này thay thế bãi xe và mưa dựng sẵn. Mở Nguy cơ ngập trên D-Smart, chọn đúng tâm bãi trên ảnh vệ tinh hoặc nhập vĩ độ và kinh độ, sau đó bấm Theo dõi điểm này. Các điểm quận, huyện chỉ dùng để tìm khu vực. Hãy chạm lại tâm bãi chính xác. Lớp Đường phố có thể thay lớp vệ tinh. Cả hai cần mạng. Ảnh nền là ảnh lưu trữ, không dùng để đếm xe.

- Bản đầy đủ nhận /api/k230/telemetry/latest qua phiên đăng nhập có quyền xem luồng. Nếu dùng IP, bật truyền số liệu trên K230. Bản HTML mở trực tiếp chỉ nhận ESP32 qua USB, không kết nối máy chủ D-Smart.
- Khi quét chỉ bằng E01, chọn ESP32 E01 · USB trong Chrome hoặc Edge. Dùng HTTPS, localhost hoặc tệp HTML trên máy. Đóng Serial Monitor trước khi mở cổng. Bản Web Serial nhận các gói vị trí ngay ở trình duyệt. Không chọn đường MAVLink. Không đưa khóa hoặc mật khẩu vào URL.
- Nếu không có GPS mới trong bản tin, UAV xa tâm bãi quá 50 m, không thấy xe hoặc dữ liệu hết hạn 5 giây thì không dựng xe. Phải có vị trí trong cùng bản tin, không lấy theo vị trí UAV lần trước. Đổi địa điểm sẽ bỏ dữ liệu xe và cấu hình trạm mưa của điểm cũ.
- Khung 3D thể hiện xe đang được nhận diện trong khung hình mới nhất. Đó có thể là xe chạy qua. Không kết luận bãi trống từ một khung ảnh và không cộng dồn toàn bãi. Số thứ tự chỉ gắn với khung ảnh hiện tại. X và Y biểu thị phần trăm chiều rộng và chiều cao tính từ góc trên trái ảnh. Màu và hình dáng là ký hiệu. Với IP, các đường vàng là đa giác ô đỗ nếu K230 gửi kèm.
- Trước khi cập nhật thiết bị hãy tháo cánh quạt và sao lưu thẻ. Giữ k230_local.py riêng đã cấu hình. Chép k230_mini_cam_streamer.py thành /sdcard/main.py, giữ hai model trong /sdcard/k230_models. Cần FC_RX_ENABLED = True với UART đọc FC đang hoạt động. Xem FC_E01.md. Khi sử dụng E01, giữ nguyên các chân đã xác minh và nạp esp32_e01_ground_rx.ino mới với thư viện RF24. Gói thiết bị có sẵn main.py, hai model và mẫu cấu hình. Không chép đè cấu hình riêng bằng file mẫu.
- E01 cũ chỉ có số đếm và GPS UAV. Phiên bản mới bổ sung loại 5 (đầu khung kèm GPS) và 6 (tối đa hai xe mỗi gói) với CRC16, cùng số thứ tự. Tối đa 64 xe mỗi khung, camera AI 640 × 360. Các cạnh hộp được lượng tử hóa 8 bit. Trạm không xuất khung thiếu mảnh. Tải truyền tăng theo số xe. Đặt RF_SCAN_ENABLED = False nếu cần tắt riêng phần vị trí. Cần kiểm tra tốc độ, mất gói và nhiễu thực tế trên bàn. CRC không xác thực người gửi. Không dùng liên kết này điều khiển bay.

## Ghim từng xe trên ảnh vệ tinh

GPS FC chỉ xác định vị trí UAV. Mặc định web chỉ vẽ vị trí xe trong ảnh. Ghim từng xe lên bản đồ cần hiệu chuẩn riêng. Không bật khi độ cao REL bị trôi, không có HOME đáng tin cậy hoặc camera không hướng thẳng xuống. Trong k230_local.py, SCAN_HFOV_DEG là góc nhìn ngang đo ở ảnh AI sau cắt, SCAN_TOP_DEG là góc theo chiều kim đồng hồ từ mũi UAV tới mép trên ảnh. Chỉ khi đã xác minh camera thẳng đứng, mặt bãi phẳng ngang mức HOME và hai tham số trên, mới bật SCAN_FLAT_NADIR. K230 đọc thụ động ATTITUDE và GLOBAL_POSITION_INT. Cần có GPS 3D, HOME, trạng thái đang bay có ARM, góc nghiêng nhỏ hơn 3 độ và REL trong miền cấu hình 3 đến 150 m. Không thay đổi chế độ bay để thử hiển thị. Khung và ghim chỉ là ước tính, còn sai số do GPS, thời gian đồng bộ, hướng, méo ống kính và chiều cao xe.

## Mưa

Đã bỏ các nút chọn lượng mưa, nút phát kịch bản và số đo ngập giả định. Nguồn mặc định là Open-Meteo current.rain + current.showers cho khoảng 15 phút, kiểm tra mỗi phút khi tab được xem. Dữ liệu cũ từ 20 phút, lỗi hoặc thiếu sẽ hiển thị chưa xác định. Dự báo 3 giờ, radar, ảnh mây và ngưỡng tham khảo 30 mm/3 giờ không kích hoạt hiệu ứng mưa. Chỉ hiển thị hạt mưa trên khung 3D đang có xe nếu nguồn hiện tại báo mưa. Không dùng dự báo để xác nhận ngập hoặc kết luận đường an toàn.

Để có số đo gần thời gian thực, kết nối trạm mưa tại bãi. Trong mục Kết nối trạm đo mưa, nhập URL HTTPS đọc dữ liệu của trạm. Dịch vụ phải trả một đối tượng JSON với bốn số lat, lon, time (Unix giây UTC), rain_mm_h (mm/giờ không âm). Trạm cần hỗ trợ CORS cho trang của bạn. Khi triển khai máy chủ, dùng cùng origin hoặc đặt biến môi trường DSMART_RAIN_ORIGIN bằng https://tên-miền-trạm không kèm đường dẫn và khởi động lại. Không dùng khóa bí mật trong trình duyệt. Kiểm tra mỗi 15 giây, chỉ chấp nhận bản tin không quá 90 giây trong bán kính 100 m. Khi trạm lỗi không tự thay bằng dự báo. Không có trạm thì không có số đo tại chỗ.

## Triển khai

Bản cập nhật dành cho D-Smart FC E01 hoặc bản Bãi Xe Video. Sao lưu thay đổi cục bộ, chép các thư mục tương ứng, cập nhật cả máy chủ và assets, sau đó mở lại web bằng Ctrl+F5. Giữ nguyên cấu hình riêng, không đưa k230_local.py, file .env hoặc cơ sở dữ liệu lên GitHub. Thư viện Leaflet và Three.js được đóng gói cùng giấy phép. Không có dịch vụ cảnh báo nền khi tắt trình duyệt.
