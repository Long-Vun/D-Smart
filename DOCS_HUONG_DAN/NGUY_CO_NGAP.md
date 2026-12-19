# Theo dõi nguy cơ ngập do mưa

## Sử dụng

1. Đăng nhập và mở **Nguy cơ ngập**. Điểm mặc định 21.03, 105.85 chỉ dùng để thử tại Hà Nội. Chọn vị trí bãi đỗ trên bản đồ hoặc nhập vĩ độ, kinh độ. **Lấy GPS từ UAV** lấy một lần vị trí hiện tại khi trạm có dữ liệu định vị thật và mới. Điểm theo dõi không di chuyển theo UAV.
2. Đặt ngưỡng tổng lượng mưa dự báo cho 3 giờ. Giá trị khởi tạo 30 mm là ví dụ thử tính năng. Cần hiệu chỉnh bằng thông tin thoát nước và các sự kiện ngập tại chỗ trước khi vận hành.
3. Bấm **Xem dự báo**. Vòng tròn và khung màu cam xuất hiện nếu tổng lượng mưa trong giờ hiện tại và hai giờ kế tiếp đạt hoặc vượt ngưỡng. Màu xanh lam chỉ biểu thị dưới ngưỡng. Màu xám biểu thị chưa có đánh giá. Thay đổi vị trí hoặc ngưỡng sẽ xóa đánh giá cũ cho tới khi bấm lại.
4. Xem biểu đồ 24 giờ theo múi giờ Việt Nam, tính từ đầu giờ hiện tại. Giờ 14h biểu diễn lượng mưa từ 14h tới 15h. Di chuột lên từng cột để đọc chi tiết.
5. **Xuất CSV** tải lịch sử để mở trong Excel. **In / PDF** mở hộp thoại in của trình duyệt. Lịch sử giữ tối đa 100 bản ghi gần nhất theo tên đăng nhập trong bộ nhớ trình duyệt. Dữ liệu không đồng bộ giữa các thiết bị. Xóa dữ liệu trang web sẽ xóa cả lịch sử.

## Giới hạn và quyền riêng tư

- Cảnh báo chỉ xuất hiện khi đang mở mục này, có mạng và đã yêu cầu dự báo. Trình duyệt có thể tạm dừng bộ hẹn giờ khi ở nền. Dự báo tự làm mới sau tối đa 15 phút hoặc khi sang giờ mới. Nếu API không trả đủ dự báo hợp lệ, web chuyển về trạng thái chưa xác định.
- Dữ liệu mưa từ mô hình thời tiết không xác nhận bãi đỗ có ngập hay không. Độ sâu nước, diện tích ngập, trạng thái đường và số xe bị ảnh hưởng chưa được đo. Đối chiếu bản tin cơ quan khí tượng, cảm biến và quan sát tại chỗ. Không tự động thay đổi nhiệm vụ hoặc điều khiển UAV.
- Bản đồ sử dụng Leaflet và [OpenStreetMap](https://www.openstreetmap.org/copyright). Dịch vụ bản đồ nhận yêu cầu ô bản đồ và tên miền của trang khi xem. Nếu nền bản đồ bị thiếu, bấm Thử tải lại bản đồ. Vẫn có thể nhập tọa độ và yêu cầu dự báo khi không tải được bản đồ. Dự báo gửi tọa độ làm tròn đến 0,01 độ qua máy chủ ứng dụng tới Open-Meteo. Tọa độ làm tròn có thể có trong nhật ký HTTP và lịch sử trên thiết bị.
- Dữ liệu thời tiết [Open-Meteo](https://open-meteo.com/en/docs), CC BY 4.0, đã tổng hợp lại theo giờ. API miễn phí chỉ cho mục đích phi thương mại theo [điều khoản](https://open-meteo.com/en/terms). Cần dùng gói phù hợp và cấu hình lại nguồn nếu thương mại hóa.

## Cập nhật

Giải nén gói cập nhật ở thư mục gốc của dự án M100-GCS. Gói chứa cả bản sửa lưu S1/S2. Sao lưu nhiệm vụ bằng Lưu File trước khi triển khai lại Render Free. Cập nhật cùng lúc máy chủ, HTML, CSS và JavaScript. Không cần train model, thay đổi firmware hay thêm thư viện Python. Máy chủ cần kết nối HTTPS tới api.open-meteo.com. Sau khi khởi động lại, tải lại trang bằng Ctrl+F5.

API GET /api/flood/forecast dùng quyền xem đã đăng nhập. Đặt hai tham số lat và lon. Máy chủ giữ bộ nhớ đệm riêng tối đa 15 phút theo tọa độ và không dùng lại kết quả của giờ trước. Giới hạn 40 lượt gọi nguồn mỗi phút, 360 mỗi giờ trên mỗi tiến trình.

## Thử cảnh báo tại Triều Khúc

Mở **Nguy cơ ngập → Mô phỏng mưa ngập**. Bản đồ chuyển tới điểm tham chiếu [Triều Khúc, Hà Nội](https://www.geonames.org/1563875/trieu-khuc.html) theo GeoNames. Điểm này chỉ dùng minh họa. Không suy ra hiện trạng ngập của tuyến đường từ vị trí đánh dấu.

Chọn thủ công từng kịch bản hoặc nhấn **Chạy 4 bước**. Bước đầu hiển thị ngay, sau đó mỗi 5 giây chuyển sang bước kế tiếp. Kết thúc ở bước 4 để bạn xem kết quả. Bấm **Tạm dừng** để dừng ở bước đang xem.

| Kịch bản | Tổng mưa 3 giờ | Độ sâu nước đặt sẵn | Kết quả với ngưỡng 30 mm |
| --- | ---: | ---: | --- |
| Mưa nhẹ | 6 mm | 0 cm | Dưới ngưỡng |
| Mưa tăng | 30 mm | 0 cm | Chạm ngưỡng, cảnh báo mưa |
| Ngập giả lập | 75 mm | 25 cm | Cảnh báo mưa và nước trên đường |
| Nước rút | 6 mm | 5 cm | Dưới ngưỡng mưa, vẫn có nước |

Các bước là tình huống giả định độc lập, không phải mô hình thủy văn. Không có dự báo hay số liệu ngập thật trong chế độ thử. Bạn có thể thay đổi ngưỡng thử mà không ảnh hưởng ngưỡng dự báo thật. Mô phỏng không cần kết nối FC, không gửi lệnh bay và không ghi lịch sử dự báo. Bản đồ nền vẫn cần mạng. Nhấn **Thoát mô phỏng** để trở về tọa độ cũ. Nếu đã bật dự báo trước đó, trang sẽ lấy lại dự báo khi quay về.

## Khi không tải được dự báo

Để lấy dự báo thật tại Triều Khúc, thoát mô phỏng, bấm **Chọn Triều Khúc** rồi bấm **Xem dự báo**. Nếu máy chủ không kết nối được hoặc hết thời gian chờ, tích **Lấy trực tiếp từ Open-Meteo bằng trình duyệt** và bấm lại **Xem dự báo**. Trình duyệt sẽ gọi Open-Meteo trực tiếp, tiết lộ địa chỉ IP và tọa độ làm tròn cho dịch vụ. Mã phiên D-Smart không được gửi tới dịch vụ. Bỏ tích và bấm lại để dùng máy chủ.

Nếu gặp HTTP 429, hãy chờ trước khi thử lại. Nếu thiếu dữ liệu giờ hiện tại, kiểm tra đồng hồ hệ thống. Nếu vẫn thiếu dự báo, giữ trạng thái chưa xác định. Cả hai lựa chọn đều dùng Open-Meteo và cần kết nối Internet. Chế độ mô phỏng dùng dữ liệu riêng.

## So sánh lượng mưa trong Hà Nội

Khi mở tab **Nguy cơ ngập**, bảng Hà Nội tự lấy dự báo cho 31 điểm đại diện qua một truy vấn Open-Meteo. Điểm được đặt gần khu vực có tên tương ứng, không đại diện cho toàn bộ diện tích địa giới hành chính. Các điểm gần nhau có thể có cùng dự báo. Mưa theo mô hình không xác nhận độ sâu hay phạm vi ngập.

- Các cột là tổng lượng mưa dự kiến trong 1, 3 và 24 giờ, tính từ đầu giờ hiện tại theo giờ Việt Nam. Chọn khoảng thời gian để xếp theo tổng mưa giảm dần hoặc chọn tên A–Z. Tìm kiếm chấp nhận chữ không dấu.
- Chọn tên hoặc dấu tròn trên bản đồ để mở biểu đồ 24 giờ tại điểm đó. Có thể nhập tọa độ khác nếu cần xem một điểm ngoài danh sách.
- Màu cam ứng với tổng 3 giờ bằng hoặc cao hơn ngưỡng trong ô bên dưới. Dấu gạch ngang biểu thị thiếu dữ liệu. Tổng số điểm vượt hoặc chạm ngưỡng tính trên cả danh sách có dữ liệu kể cả khi đang lọc.
- Dữ liệu làm mới sau tối đa 15 phút khi mở tab hoặc lúc sang giờ mới. Bấm Cập nhật Hà Nội để lấy kết quả hiện có. Máy chủ dùng chung bộ nhớ đệm. Khi bật lấy trực tiếp, trình duyệt gửi danh sách tọa độ chuẩn tới Open-Meteo. Tùy chọn này cần kết nối máy chủ để lấy danh sách điểm.
- Chế độ thử Triều Khúc tạm ẩn bảng Hà Nội. Khi thoát mô phỏng, bảng được cập nhật lại. Lịch sử và CSV vẫn dành cho các dự báo chi tiết đã chọn.
