# D-SMART-PARK-WEB — UAV Smart Parking & CanMV K230 Edge AI

Hệ thống giám sát bãi đỗ xe thông minh bằng UAV/FPV sử dụng Dual YOLO26n (nhận diện ô tô + 3 lớp vạch bãi đỗ), tổng hợp báo cáo tuần tra theo vòng (Patrol Lap), điều khiển/telemetry ArduPilot MAVLink, và truyền dữ liệu từ CanMV K230 Mini qua Wi-Fi/RTSP, Cloud WSS hoặc cầu nối RF LoRa/E01.

---

## Cấu trúc thư mục

- `1_MO_WEB/`: Web server FastAPI (`d_smart_park_web_server.py`), giao diện (`d_smart_park_web.html`, `assets/`), cấu hình `dual_config.json`.
- `2_MODELS/`: Trọng số `.pt` (`weights/`) và `.kmodel` (`exported_k230_models/`).
- `3_CODE_THUAT_TOAN/`: Thuật toán Dual-YOLO (`dual_pipeline.py`, `slot_adapter.py`, `geometry_validator.py`), tuần tra theo vòng (`patrol_lap_aggregator.py`), firmware K230 (`k230_mini_cam_streamer.py`), cầu nối ArduPilot (`ardupilot_mavlink_service.py`) và ESP32 E01 (`esp32_e01_ground_rx/`, `esp32_rf_serial_service.py`).
- `4_TRAIN_VA_XUAT_MODEL/`: Script huấn luyện YOLO26n và xuất ONNX/KModel.
- `5_DATASETS/`: `fpv_dataset_builder.py` (được bảo vệ SHA256); thư mục ảnh/nhãn cục bộ `datasets/` được bỏ qua khỏi Git & Docker.
- `6_KIEM_THU_TESTS/`: `verify_preserved.py`, `preservation_manifest.json`, và toàn bộ unit tests (`tests/`).
- `DOCS_HUONG_DAN/`: Tài liệu hướng dẫn chi tiết.

---

## 1. Chạy cục bộ (Local / LAN Wi-Fi)

```bash
pip install -r requirements.txt
python 1_MO_WEB/d_smart_park_web_server.py --host 0.0.0.0 --port 8000 --no-tunnel
```

Mở trình duyệt tại `http://127.0.0.1:8000` (nên dùng `127.0.0.1` hoặc HTTPS để bật `VideoDecoder` WebCodecs phần cứng).

---

## 2. Deploy lên Cloud (Render / Railway / Fly.io)

Repo đã tối ưu `Dockerfile` với PyTorch CPU (`--index-url https://download.pytorch.org/whl/cpu`) và `.dockerignore` gọn nhẹ:

1. Push repo lên GitHub.
2. Trên **Render**: chọn **New + -> Blueprint** (dùng sẵn `render.yaml`) hoặc **Web Service (Docker)**.
3. Nhập các biến môi trường bí mật bắt buộc (xem mẫu trong `.env.example`):
   - `DSMART_CLOUD_MODE=1`
   - `DSMART_NO_PRELOAD=1`
   - `DSMART_ALLOW_PUBLIC_REGISTER=0`
   - `DSMART_ADMIN_USER=admin_nitro`
   - `DSMART_ADMIN_PASSWORD=<mật khẩu mạnh >= 8 ký tự>`
   - `DSMART_VIEWER_USER=operator1`
   - `DSMART_VIEWER_PASSWORD=<mật khẩu viewer>`
   - `K230_DEVICE_KEY=<khóa bí mật K230>` (khớp với firmware K230 khi đẩy stream/telemetry lên Cloud)
   - `DSMART_CORS_ORIGINS=none` (hoặc domain thực `https://...`)
4. Healthcheck endpoint: `GET /healthz`.

---

## 3. Deploy tự host bằng Docker Compose (VPS)

```bash
cp .env.example .env
# Sửa mật khẩu và K230_DEVICE_KEY trong .env
docker compose up -d --build
```

Dữ liệu SQLite được lưu bền vững tại `/app/data/dsmart_park_web.db` trong volume `dsmart_data`.

---

## 4. Kết nối CanMV K230 Mini & ESP32 E01-2G4M27SX

- **Wi-Fi / LAN / Cloud WSS**: Cấu hình `3_CODE_THUAT_TOAN/k230_mini_cam_streamer.py` trỏ tới URL server (`/ws/k230/ingest_h264` hoặc `/api/k230/push_h264`) kèm `DEVICE_KEY = K230_DEVICE_KEY`.
- **RF ngoài trời (E01-2G4M27SX + ESP32)**: Nạp `3_CODE_THUAT_TOAN/esp32_e01_ground_rx/esp32_e01_ground_rx.ino` vào ESP32 mặt đất, cắm USB vào máy trạm chạy Ground Control để đẩy dữ liệu telemetry/báo cáo vòng lên dashboard qua `esp32_rf_serial_service.py`.

---

## 5. Kiểm tra toàn vẹn & Unit Tests

```bash
python -B 6_KIEM_THU_TESTS/verify_preserved.py
python -B -m unittest discover -s 6_KIEM_THU_TESTS/tests -v
```
