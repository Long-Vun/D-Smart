# Kịch bản Thuyết trình & Hỏi Đáp — Dự án D-SMART-PARK V2

Tài liệu này đi kèm bộ slide tương tác [THUYET_TRINH_D_SMART_PARK.html](THUYET_TRINH_D_SMART_PARK.html) (mở bằng Chrome/Edge, bấm **`F`** để toàn màn hình, **`←/→`** để chuyển trang, **`P`** để xuất file PDF 16:9).

---

## Phần 1: Lời dẫn từng Slide (Thời lượng dự kiến: 10–12 phút)

### Slide 1 — Trang bìa *(~30 giây)*
> "Kính thưa Quý Thầy Cô và Hội đồng, hôm nay em xin trình bày dự án **D-SMART-PARK V2** — Hệ thống UAV giám sát bãi đỗ xe thông minh kết hợp AI biên trên bo CanMV K230 Mini, truyền dẫn RF đường dài ngoài trời và Trạm điều khiển mặt đất trên nền Web Cloud."

### Slide 2 — Bối cảnh, Bài toán & Mục tiêu *(~45 giây)*
> "Với các bãi đỗ xe ngoài trời diện tích lớn, việc đi dây cảm biến âm đất từng ô hoặc lắp nhiều cột camera cố định tốn chi phí triển khai và dễ bị che khuất. Ngược lại, dùng UAV nhưng đẩy toàn bộ video gốc lên server để chạy AI sẽ gây trễ và mất dữ liệu ngay khi UAV bay ra ngoài vùng phủ Wi-Fi. Vì vậy, dự án giải quyết bài toán bằng cách **đưa AI xuống xử lý trực tiếp trên chip K230**, giữ dự phòng kết nối bằng **sóng RF E01-2G4M27SX**, và hợp nhất cả giám sát bãi đỗ lẫn điều khiển bay ArduPilot lên một **Web Cloud duy nhất**."

### Slide 3 — Kiến trúc Tổng thể 3 Tầng *(~1 phút)*
> "Hệ thống gồm 3 tầng liên kết chặt chẽ:
> - **Tầng UAV** gồm mạch điều khiển bay ArduPilot/Pixhawk, bo AI biên CanMV K230 Mini xử lý hình ảnh tại chỗ, và module thu phát RF Ebyte E01 công suất 500 mW.
> - **Tầng truyền dẫn đa kênh**: khi có Wi-Fi/4G, K230 chủ động đẩy luồng video H.264 xuyên NAT lên Cloud qua WebSocket (`WSS`), hoặc RTSP/TCP trong mạng LAN; khi mất Wi-Fi, gói dữ liệu số 18 byte đi qua RF về ESP32 cắm USB; còn mạch FC kết nối lên Web qua SiK Telemetry hoặc cầu Chrome Web Serial.
> - **Tầng Web Cloud FastAPI** đóng vai trò điều phối, đối khớp vòng tuần tra, lưu trữ lịch sử SQLite và phân quyền Admin/Viewer."

### Slide 4 — Phần cứng UAV & Trạm Mặt Đất *(~50 giây)*
> "Về phần cứng, CanMV K230 Mini thu cảm biến CSI 1280×720@30fps và tách thành 2 luồng phần cứng song song: luồng mã hóa VENC H.264 và luồng AI 640×360 nạp vào nhân KPU. Module RF E01-2G4M27SX chạy ở tần số 2508 MHz (kênh 108) để tránh nhiễu Wi-Fi 2.4 GHz, được cấp nguồn 3.3V độc lập từ 1.5A kèm tụ 100µF để tránh sụt áp khi phát công suất 27 dBm."

### Slide 5 — Thị giác Máy tính Dual YOLO26n & KPU *(~1 phút)*
> "Thay vì gộp chung một model dễ mất ổn định khi thay đổi độ cao bay, hệ thống dùng kiến trúc **Dual YOLO26n**: một model chuyên bắt **ô tô**, và một model bắt **3 thành phần vạch sơn** (`corner`, `horizontal_line`, `vertical_line`) để dựng lại đa giác 4 đỉnh của từng ô đỗ. Trên bo K230, hai model được lập lịch chạy xen kẽ trên KPU để nhường tài nguyên cho video 30 FPS. Hệ thống tích hợp thêm **Auto-AI Scene Guard** và kiểm định hình học để chặn nhận nhầm gạch sàn nhà hoặc xe máy."

### Slide 6 — Thuật toán Tổng hợp Vòng Tuần Tra (`PatrolLapManager`) *(~1 phút)*
> "Một điểm quan trọng của hệ thống là khi UAV quét hết một vòng bãi xe và quay về, báo cáo gửi về Web **không phải số xe ở khung hình cuối cùng**, mà là tổng hợp toàn bãi. `PatrolLapManager` thực hiện đối khớp chùm điểm không gian qua các frame liên tiếp để chống đếm trùng xe đứng yên, dùng cập nhật xác suất Bayesian khi UAV quay đầu 180°, và tự động chốt báo cáo ngay khi ArduPilot hoàn thành vòng `AUTO` chuyển về `RTL`."

### Slide 7 — Truyền Video Siêu Mượt & Kênh RF Ngoài Trời *(~1 phút)*
> "Ở tầng video, nhóm xử lý lỗi phần cứng căn chỉnh bộ nhớ VENC trên K230 bằng khung `512×288` (bội số chính xác của 4096 byte) cùng `H264_PROFILE_MAIN`, đảm bảo video không bị sọc nhiễu. Tại trình duyệt, luồng H.264 được giải mã trực tiếp bằng GPU qua `WebCodecs VideoDecoder` (có fallback MJPEG cho mạng LAN HTTP). Khi bay ngoài trời không có Wi-Fi, gói nhị phân **18 byte có mã kiểm lỗi CRC16-CCITT** gửi liên tục qua sóng RF về ESP32 để cập nhật số xe và báo cáo tổng hợp."

### Slide 8 — Trạm Bay UAV GCS trên Web *(~1 phút)*
> "Dự án tích hợp toàn bộ tính năng của phần mềm mặt đất `UAV_GCS` vào ngay một tab trên Web: lập mission chuẩn **QGroundControl WPL 110**, kéo thả trực tiếp marker trên bản đồ Google Maps 4 lớp, nạp và **đọc lại kiểm chứng sai số $\le 0.5\text{ m}$** từ FC, 2 nút chuyển nhanh Mission 1/2, đồng hồ La bàn & Đường chân trời nhân tạo vẽ trên Canvas, nút **Slide-to-Confirm ARM/DISARM**, chế độ **Chỉ giám sát** và cửa sổ **PiP Camera K230**. Nhờ **Chrome Web Serial**, chỉ cần cắm FC hoặc SiK vào laptop là điều khiển bay trực tiếp trên `https://d-smart-1.onrender.com`."

### Slide 9 — Kiến trúc Phần mềm, Bảo mật & Deploy Cloud *(~45 giây)*
> "Mã nguồn tổ chức gọn theo 6 module một nguồn duy nhất, giao diện HTML chỉ 148 KB, đóng gói Docker tối ưu PyTorch CPU chạy ổn định trên Render Cloud. Hệ thống áp dụng phân quyền **Admin / Viewer**, băm mật khẩu `PBKDF2-HMAC-SHA256` 260,000 vòng, không lưu thông tin đăng nhập Admin trên trình duyệt và bảo vệ API thiết bị biên bằng `X-K230-Device-Key`."

### Slide 10 — Kết quả Kiểm thử & Đánh giá *(~45 giây)*
> "Sau khi hoàn thiện toàn bộ tính năng, hệ thống đạt **75/75 unit tests PASS** liên tục, toàn bộ 7 tệp lõi được bảo vệ SHA256 giữ nguyên 100%, Scene Guard chặn 3/3 cảnh giả trong nhà và vượt qua 45/45 khung hình UAV thực tế."

### Slide 11 — Demo Trực tiếp *(~3–4 phút)*
> *(Chuyển sang cửa sổ trình duyệt đang mở `https://d-smart-1.onrender.com` hoặc `http://127.0.0.1:8000`)*
> 1. Cho xem giao diện **Bàn Giám sát Live** đang chạy AI Dual YOLO26n.
> 2. Chuyển sang **Trạm Bay UAV GCS**, kết nối FC (hoặc bấm `🧪 SITL`), bấm **`⚡ Mission 1`**, thử kéo marker, mở **Slide-to-Confirm ARM**, bấm **`▶ Chạy AUTO`**.
> 3. Chỉ kết quả báo cáo tự chốt ở **Lịch sử & Báo cáo** và luồng JSON từ **ESP32 RF E01**.

### Slide 12 — Hạn chế, Hướng phát triển & Cảm ơn *(~30 giây)*
> "Trong tương lai, nhóm dự kiến mở rộng cầu MAVLink 4G qua UART của K230 Mini, bổ sung camera nhiệt cho ca đêm và API chỉ đường ô đỗ trống cho người dùng cuối. Em xin trân trọng cảm ơn Quý Thầy Cô và sẵn sàng trả lời câu hỏi."

---

## Phần 2: Ngân hàng Câu hỏi Phản biện (Q&A) & Gợi ý Trả lời

1. **Hỏi:** *Tại sao không dùng 1 model YOLO duy nhất nhận diện cả xe và ô đỗ (trống/có xe) mà phải tách thành Dual YOLO26n?*
   - **Đáp:** Tách 2 model giúp thay đổi linh hoạt bài toán ô đỗ theo từng loại sân (vẽ vạch góc/ngang/dọc bất kỳ) mà vẫn giữ nguyên model nhận diện xe đã chuẩn hóa (`car-baseline`). Đồng thời trên K230, mô hình ô đỗ chỉ cần chạy mỗi 2–3 giây để cập nhật mặt bằng tĩnh, giảm tải lớn cho KPU so với chạy toàn bộ ở 30 FPS.

2. **Hỏi:** *Nếu UAV bay qua 1 dãy xe rồi bay qua dãy khác, làm sao hệ thống không đếm gấp đôi hoặc chỉ báo cáo dãy cuối?*
   - **Đáp:** Lớp `PatrolLapManager` không cộng dồn thẳng mỗi khung hình. Nó dùng thuật toán đối khớp chùm điểm không gian giữa các khung liên tiếp (có xử lý trường hợp UAV bay vòng ngược 180°), kết hợp cập nhật xác suất Bayesian để chỉ chốt trạng thái từng ô khi có đủ bằng chứng ổn định, sau đó mới xuất báo cáo tổng hợp khi FC chuyển trạng thái kết thúc vòng (`AUTO → RTL`).

3. **Hỏi:** *Vì sao chọn WebSocket H.264 + WebCodecs thay vì chỉ dùng MJPEG hay RTSP thông thường?*
   - **Đáp:** MJPEG ngốn băng thông gấp nhiều lần và dễ nghẽn trên đường truyền 4G/Cloud; RTSP UDP lại thường bị Firewall Windows hoặc NAT router chặn. Đẩy H.264 Annex-B outbound qua WSS vừa xuyên NAT tốt, vừa được giải mã phần cứng trực tiếp trên GPU trình duyệt thông qua `WebCodecs VideoDecoder`, giúp giảm tải CPU trình duyệt và độ trễ.

4. **Hỏi:** *Trên web Cloud (`Render`), làm sao laptop cắm dây USB vào ArduPilot/SiK mà server trên mạng điều khiển được?*
   - **Đáp:** Nhờ **Chrome Web Serial API**: trình duyệt đọc luồng byte MAVLink trực tiếp từ cổng COM trên laptop và chuyển tiếp 2 chiều qua WebSocket (`/ws/ardupilot/webserial`) tới socket TCP loopback gắn vào `pymavlink` trên server Render. Toàn bộ giao thức MAVLink chuẩn (`HEARTBEAT`, `MISSION_ITEM_INT`, readback kiểm chứng) vẫn giữ nguyên.

5. **Hỏi:** *Nếu UAV mất hoàn toàn Wi-Fi và 4G ngoài trời thì web nhận được gì?*
   - **Đáp:** Khi không có Wi-Fi/4G, video HD không truyền về trực tiếp được, nhưng bo K230 vẫn chạy AI tại biên và phát gói **18 byte Binary + CRC16** qua module **E01-2G4M27SX (500 mW)** về mạch **ESP32** cắm cổng USB mặt đất. Web sẽ nhận đầy đủ tổng số xe, số ô có xe, số ô trống và báo cáo tổng hợp vòng bay ngay cả khi offline hoàn toàn.

6. **Hỏi:** *Thay vì dùng phần mềm desktop như Mission Planner hay `UAV_GCS` gốc (PyQt6), việc đưa lên Web có bị mất tính năng hay mất an toàn không?*
   - **Đáp:** Hệ thống đã giữ lại các tính năng cốt lõi của `UAV_GCS`: chuẩn file QGC WPL 110 12 cột, kiểm chứng đọc lại mission $\le 0.5\text{ m}$, đồng hồ La bàn/Đường chân trời, 2 slot Mission nhanh, chế độ `Observer-only` và xác nhận `Slide-to-Confirm ARM/DISARM`. Hơn thế, bản Web có thêm phân quyền `Admin/Viewer`, truy cập đa thiết bị và gắn liền dữ liệu đỗ xe AI.

7. **Hỏi:** *Khi test thực tế gặp lỗi sọc cầu vồng ở video K230 hoặc lỗi `Can not found sensor`, hướng xử lý là gì?*
   - **Đáp:** Lỗi sọc cầu vồng đáy khung hình xuất phát từ bộ mã hóa VENC K230 yêu cầu kích thước NV12 chia hết cho 4096 byte (`alignment=12`), đã xử lý bằng độ phân giải `512×288` và `H264_PROFILE_MAIN`. Còn lỗi `Can not found sensor` là dấu hiệu mất tiếp xúc cáp FPC cảm biến CSI hoặc sụt áp 3.3V, có file `k230_boot.log` trên thẻ nhớ để chẩn đoán chính xác ngay khi cắm vào máy tính.

8. **Hỏi:** *Bảo mật hệ thống khi mở ra Internet công khai được xử lý thế nào?*
   - **Đáp:** Toàn bộ lệnh điều khiển UAV, cấu hình model và thay đổi luồng bắt buộc đăng nhập Admin với mật khẩu băm `PBKDF2-HMAC-SHA256` 260k vòng, trình duyệt không tự lưu mật khẩu Admin, thiết bị K230 xác thực riêng bằng `X-K230-Device-Key`, các endpoint có rate-limit, kiểm tra whitelist đường dẫn và thoát công thức CSV khi xuất báo cáo.
