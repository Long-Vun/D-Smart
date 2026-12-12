# HƯỚNG DẪN SỬ DỤNG HỆ THỐNG D-SMART-PARK (YOLO26N DUAL PIPELINE)

Hệ thống quản lý bãi đỗ xe thông minh chuyên biệt cho thiết bị bay FPV Drone góc rộng, tích hợp 2 mô hình Edge AI chạy song song (Phát hiện Ô tô + Phát hiện Vạch bãi đỗ) và giao diện Web giám sát thời gian thực.

---

## 1. Cấu Trúc Thư Mục Đã Được Đóng Gói

Dự án đã được phân chia khoa học thành các thư mục chuyên biệt:

- **`1_MO_WEB/`**: Thư mục chỉ dùng để mở và chạy Web:
  - `👉_CHAY_WEB_LOCAL.cmd`: Chạy web nội bộ trên máy tính (`http://127.0.0.1:8000`).
  - `🌐_CHAY_WEB_LAN_WIFI.cmd`: Mở cho điện thoại/laptop trong mạng WiFi cùng truy cập.
  - `🚀_CHAY_WEB_PUBLIC_INTERNET.cmd`: Mở chia sẻ công khai qua Cloudflare Tunnel.
  - Giao diện `d_smart_park_web.html` và backend FastAPI `d_smart_park_web_server.py`.
- **`2_MODELS/`**: Thư mục lưu trữ toàn bộ các mô hình:
  - `weights/`: Chứa file `.pt` và `.onnx` của cả Xe ô tô (`car-baseline...pt`) và Bãi đỗ xe (`parking_slot_yolo26n_best.pt`).
  - `exported_k230_models/`: Trọng số nạp cho chip CanMV K230 Mini (KPU 0.5-1.0 TOPS).
  - `dual_config.json`: File cấu hình định tuyến 2 model.
- **`3_CODE_THUAT_TOAN/`**: Thư mục chứa toàn bộ mã nguồn logic xử lý:
  - `dual_pipeline.py`: Pipeline điều phối 2 model song song.
  - `vehicle_detector.py`: Nhận diện ô tô.
  - `slot_adapter.py`: Ghép nối 3 primitive vạch sơn thành ô đỗ.
  - `geometry_validator.py`: Thuật toán hình học chống báo ảo bãi đỗ.
  - `web_integration_service.py`: Xử lý stream video đa luồng.
  - `k230_fpv5_carpark_flight.py`: Điều khiển drone FPV 5 inch & OSD DisplayPort.
- **`4_TRAIN_VA_XUAT_MODEL/`**: Thư mục công cụ huấn luyện & xuất model:
  - Huấn luyện tiếp hoặc huấn luyện mới 100 epochs.
  - Xuất mô hình sang Kmodel (cho K230) và ONNX.
- **`5_DATASETS/`**: Chứa ảnh, nhãn dữ liệu FPV và logs huấn luyện.
- **`6_KIEM_THU_TESTS/`**: Bộ kiểm thử tự động 40 test cases đảm bảo tính toàn vẹn 100%.

---

## 2. Cách Khởi Động Web Nhanh Nhất (1 Cú Click)

1. Ở ngay ngoài thư mục chính, bạn chỉ cần click đúp vào:
   👉 **`👉_1_MO_WEB_DSMART_PARK.cmd`**
2. Hoặc vào thư mục `1_MO_WEB/` click đúp vào:
   👉 **`👉_CHAY_WEB_LOCAL.cmd`**
3. Mở trình duyệt Web (Chrome, Edge, Firefox) và truy cập:
   `http://127.0.0.1:8000`

---

## 3. Đăng Nhập & Phân Quyền Trên Web

- **Tài khoản Admin (Toàn quyền quản trị)**:
  - Tài khoản: `admin`
  - Mật khẩu: mật khẩu bạn đã tạo hoặc `admin123`
  - Chức năng: Đổi nguồn video, chỉnh sửa ngưỡng confidence, đổi model, kích hoạt telemetry FPV.
- **Tài khoản Viewer (Chỉ xem)**:
  - Tài khoản: `viewer`
  - Mật khẩu: `viewer`
  - Chức năng: Theo dõi ô đỗ và số lượng xe thời gian thực.

---

## 4. Các Nguồn Video Hỗ Trợ

Trên giao diện Web, bạn có thể chuyển đổi linh hoạt:
1. **Video File**: Chọn file `.mp4` hoặc tải video FPV lên để phân tích.
2. **Webcam USB / Live Camera**: Chọn `camera://0` hoặc `camera://1`.
3. **Camera IP / RTSP**: Nhập đường dẫn `rtsp://...` từ camera an ninh hoặc drone phát RTSP.
4. **CanMV K230 Mini**: K230 truyền frame hoặc telemetry qua cổng HTTP `/api/k230/telemetry`.

