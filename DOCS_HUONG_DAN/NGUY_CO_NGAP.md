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

Giải nén gói cập nhật ở thư mục gốc của dự án M100-GCS. Gói chứa cả bản sửa lưu S1/S2. Sao lưu nhiệm vụ bằng Lưu File trước khi triển khai lại Render Free. Cập nhật cùng lúc máy chủ, HTML, CSS và JavaScript. Không cần train model, thay đổi firmware hay thêm thư viện Python. Máy chủ cần kết nối HTTPS tới api.open-meteo.com và api.met.no. Sau khi khởi động lại, tải lại trang bằng Ctrl+F5.

API GET /api/flood/forecast dùng quyền xem đã đăng nhập. Đặt hai tham số lat và lon. Máy chủ giữ bộ nhớ đệm riêng tối đa 15 phút theo tọa độ và không dùng lại kết quả của giờ trước. Giới hạn 40 lượt gọi nguồn mỗi phút, 360 mỗi giờ trên mỗi tiến trình.

## Thử mưa và thoát nước

Chọn Mô phỏng mưa ngập, chọn khu vực, mức thoát nước và một trong bốn kịch bản. Bấm Phát diễn biến hoặc chọn một cột để xem từng mốc 15 phút trong 3 giờ. Mỗi kịch bản giả định mưa đều trong từng giờ. Mỗi phút, độ sâu thay đổi theo công thức 5 × (0,8 × cường độ mưa − khả năng thoát) / 600 cm, giới hạn dưới bằng 0. Hai tốc độ nhập theo mm/giờ. Hệ số 5 giả định diện tích đọng nước bằng 1/5 lưu vực.

Ví dụ với mưa dồn dập và thoát 12 mm/giờ, độ sâu giả lập lần lượt là 12, 32 và 36 cm sau 1, 2 và 3 giờ. Các hệ số chung cho 31 vị trí chỉ dùng thử giao diện. Chọn địa danh thay ghim bản đồ. Chưa có địa hình hoặc số đo mực nước thực địa. Mô phỏng không ghi vào lịch sử dự báo.

## Khi không tải được dự báo

Bảng Hà Nội vẫn hiển thị danh sách điểm. Dấu gạch ngang biểu thị chưa có dữ liệu. Khi máy chủ không đọc được dự báo tổng hợp Open-Meteo, web gọi /api/flood/backup và lấy dần dữ liệu của 31 điểm cố định từ [MET Norway](https://api.met.no/) theo CC BY 4.0. Máy chủ dùng lại bản tin trong 3 giờ và tính lại cửa sổ 24 giờ khi sang giờ mới. Bản tin quá 12 giờ sẽ bị bỏ. Khi đổi địa chỉ triển khai, cập nhật User-Agent trong flood_weather.py với địa chỉ liên hệ của dự án.

Với vị trí ngoài danh sách, web vẫn dùng Open-Meteo. Khi bật lấy trực tiếp, trình duyệt gửi IP và tọa độ làm tròn cho Open-Meteo, không gửi mã phiên. Bỏ tích để dùng máy chủ và nguồn dự phòng cho bảng Hà Nội.

## Ảnh thời tiết

Bật Ảnh radar mưa để tải lớp [RainViewer](https://www.rainviewer.com/api/weather-maps-api.html) khi có vùng phủ. Trình duyệt gửi yêu cầu ô bản đồ đến dịch vụ này. Lớp ảnh khu vực giới hạn ở zoom gốc 7. Giờ hiển thị là lúc tạo khung ảnh. Khung quá 30 phút được bỏ qua khi tải. Bấm Mở ảnh vệ tinh Himawari để xem trên trang của JMA. Không suy ra đường khô từ ảnh trống. Chưa kết nối camera quan sát mặt đường.

## So sánh lượng mưa trong Hà Nội

Khi mở tab **Nguy cơ ngập**, bảng Hà Nội tự lấy dự báo cho 31 điểm đại diện qua một truy vấn Open-Meteo. Điểm được đặt gần khu vực có tên tương ứng, không đại diện cho toàn bộ diện tích địa giới hành chính. Các điểm gần nhau có thể có cùng dự báo. Mưa theo mô hình không xác nhận độ sâu hay phạm vi ngập.

- Các cột là tổng lượng mưa dự kiến trong 1, 3 và 24 giờ, tính từ đầu giờ hiện tại theo giờ Việt Nam. Chọn khoảng thời gian để xếp theo tổng mưa giảm dần hoặc chọn tên A–Z. Tìm kiếm chấp nhận chữ không dấu.
- Chọn tên hoặc dấu tròn trên bản đồ để mở biểu đồ 24 giờ tại điểm đó. Có thể nhập tọa độ khác nếu cần xem một điểm ngoài danh sách.
- Màu cam ứng với tổng 3 giờ bằng hoặc cao hơn ngưỡng trong ô bên dưới. Dấu gạch ngang biểu thị thiếu dữ liệu. Tổng số điểm vượt hoặc chạm ngưỡng tính trên cả danh sách có dữ liệu kể cả khi đang lọc.
- Dữ liệu làm mới sau tối đa 15 phút khi mở tab hoặc lúc sang giờ mới. Bấm Cập nhật Hà Nội để lấy kết quả hiện có. Máy chủ dùng chung bộ nhớ đệm. Khi bật lấy trực tiếp, trình duyệt gửi danh sách tọa độ chuẩn tới Open-Meteo. Tùy chọn này cần kết nối máy chủ để lấy danh sách điểm.
- Chế độ mô phỏng tạm ẩn bảng Hà Nội. Khi thoát mô phỏng, bảng được cập nhật lại. Lịch sử và CSV vẫn dành cho các dự báo chi tiết đã chọn.
