# 🚗 D-SMART-PARK: Hệ Thống Giám Sát Bãi Đỗ Xe Thông Minh (Dual YOLO26n FPV)

Hệ thống AI biên (Edge AI) nhận diện bãi đỗ xe và xe ô tô từ thiết bị bay FPV Drone, chạy đồng thời 2 mô hình YOLO11n Nano tối ưu hóa (Dual-YOLO26n), hỗ trợ chip CanMV K230 Mini và giao diện Web giám sát thời gian thực.

---

## 📂 Sơ Đồ Cấu Trúc Thư Mục Đã Đóng Gói (Functional Package Layout)

Toàn bộ dự án đã được sắp xếp và đóng gói theo từng chức năng riêng biệt cực kỳ gọn gàng:

```text
yolo26n_fpv_parking_trained_package/
│
├── 📂 1_MO_WEB/                       <-- [THƯ MỤC MỞ WEB]
│   ├── 👉_CHAY_WEB_LOCAL.cmd          <-- Mở web trên máy tính (http://127.0.0.1:8000)
│   ├── 🌐_CHAY_WEB_LAN_WIFI.cmd       <-- Mở web cho điện thoại/laptop cùng WiFi
│   ├── 🚀_CHAY_WEB_PUBLIC_INTERNET.cmd<-- Mở web công khai Internet qua Cloudflare
│   ├── d_smart_park_web.html          <-- Giao diện Web HTML5 Canvas + Player
│   ├── d_smart_park_web_server.py     <-- Web Server FastAPI
│   ├── dsmart_park_web.db             <-- Cơ sở dữ liệu SQLite cấu hình
│   └── HUONG_DAN_MO_WEB.txt           <-- Hướng dẫn nhanh cho Web
│
├── 📂 2_MODELS/                       <-- [THƯ MỤC MODELS]
│   ├── weights/                       <-- Trọng số model Xe và Bãi đỗ (.pt, .onnx)
│   │   ├── car-baseline-85cc33d3868c.pt (Model xe gốc SHA256 chuẩn)
│   │   ├── parking_slot_yolo26n_best.pt (Model bãi đỗ đã huấn luyện)
│   │   ├── car_yolo26n_baseline.onnx
│   │   └── parking_slot_yolo26n_best.onnx
│   ├── exported_k230_models/          <-- Model tối ưu nạp cho CanMV K230 Mini
│   ├── exported_slot_model/           <-- Model bãi đỗ trích xuất độc lập
│   ├── parking_slot_yolo26n_trained_export/
│   ├── dual_config.json               <-- File liên kết 2 model
│   └── HUONG_DAN_MODELS.txt           <-- Mô tả chi tiết các model
│
├── 📂 3_CODE_THUAT_TOAN/              <-- [THƯ MỤC CODE MÃ NGUỒN]
│   ├── dual_pipeline.py               <-- Bộ não điều phối chạy song song 2 model
│   ├── vehicle_detector.py            <-- Module phát hiện ô tô
│   ├── slot_adapter.py                <-- Ghép nối 3 vạch primitives thành ô đỗ
│   ├── geometry_validator.py          <-- Thuật toán hình học & chống báo ảo
│   ├── web_integration_service.py     <-- Xử lý đa luồng stream camera & video
│   ├── config_and_types.py            <-- Cấu trúc dữ liệu DataClasses
│   ├── k230_fpv5_carpark_flight.py    <-- Module bay tự động drone FPV 5 inch
│   ├── k230_mini_cam_streamer.py      <-- Stream camera K230 qua RTSP/HTTP
│   └── HUONG_DAN_CODE.txt             <-- Hướng dẫn lập trình và API
│
├── 📂 4_TRAIN_VA_XUAT_MODEL/          <-- [THƯ MỤC HUẤN LUYỆN & XUẤT FILE]
│   ├── 1_TRAIN_MODEL_O_DO.cmd         <-- Huấn luyện tiếp mô hình
│   ├── 2_TRAIN_MOI_100_EPOCHS.cmd     <-- Huấn luyện mới từ đầu 100 epochs
│   ├── 3_XUAT_MODEL_K230_MINI.cmd     <-- Xuất Kmodel cho chip CanMV K230
│   ├── 4_XUAT_MODEL_ONNX.cmd          <-- Xuất ONNX cho máy tính
│   ├── train_parking_slot_model.py    <-- Script huấn luyện YOLO26n
│   ├── export_k230_kmodel.py          <-- Script biên dịch sang Kmodel
│   └── quick_label_fpv.py             <-- Công cụ gán nhãn ảnh/video FPV
│
├── 📂 5_DATASETS/                     <-- [THƯ MỤC DỮ LIỆU FPV]
│   ├── fpv_dataset_builder.py         <-- Tự động cắt frame tạo dataset
│   ├── datasets/                      <-- Thư mục ảnh và nhãn train/val
│   └── runs/                          <-- Nhật ký lịch sử huấn luyện
│
├── 📂 6_KIEM_THU_TESTS/               <-- [THƯ MỤC TEST TỰ ĐỘNG]
│   ├── CHAY_KIEM_THU_TOAN_BO.cmd      <-- Chạy toàn bộ 40 test cases
│   └── tests/                         <-- Unit tests cho pipeline và web
│
├── 📂 DOCS_HUONG_DAN/                 <-- [THƯ MỤC TÀI LIỆU CHI TIẾT]
│   ├── HUONG_DAN_SU_DUNG.md           <-- Sách hướng dẫn toàn diện từ A-Z
│   ├── README_TICH_HOP.md             <-- Tài liệu tích hợp 2 model
│   └── PROMPT_WEB.md                  <-- Thiết kế giao diện và kiến trúc web
│
├── 👉_1_MO_WEB_DSMART_PARK.cmd        <-- 🚀 PHÍM TẮT 1-CLICK: BẬT WEB NGAY
├── 👉_2_KIEM_TRA_HE_THONG.cmd         <-- 🔍 PHÍM TẮT 1-CLICK: TEST HỆ THỐNG
└── HUONG_DAN_NHANH.txt                <-- Tóm tắt cách sử dụng nhanh
```

---

## ⚡ Bắt Đầu Nhanh (Quick Start)

- **Mở giao diện Web**: Double-click vào file **`👉_1_MO_WEB_DSMART_PARK.cmd`**.
  Trình duyệt sẽ mở tại `http://127.0.0.1:8000`.
- **Kiểm tra hệ thống**: Double-click vào file **`👉_2_KIEM_TRA_HE_THONG.cmd`**.
  Tất cả 40/40 test cases sẽ tự động chạy và xác nhận tính toàn vẹn 100%.
