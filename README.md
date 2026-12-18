# D-SMART-PARK-WEB — UAV Smart Parking & CanMV K230 Edge AI

Hệ thống giám sát bãi đỗ xe thông minh bằng UAV/FPV sử dụng Dual YOLO26n (nhận diện ô tô + 3 lớp vạch bãi đỗ), tổng hợp báo cáo tuần tra theo vòng (Patrol Lap), điều khiển/telemetry ArduPilot MAVLink, và truyền dữ liệu từ CanMV K230 Mini qua Wi-Fi/RTSP, Cloud WSS hoặc cầu nối RF LoRa/E01.

---

## Cấu trúc thư mục

- `1_MO_WEB/`: Web server FastAPI (`d_smart_park_web_server.py`), giao diện (`d_smart_park_web.html`, `assets/`), cấu hình `dual_config.json`.
- `2_MODELS/`: Hai bản ONNX cho web (`web/`), trọng số gốc `.pt` (`weights/`) và `.kmodel` (`exported_k230_models/`).
- `3_CODE_THUAT_TOAN/`: Thuật toán Dual-YOLO (`dual_pipeline.py`, `slot_adapter.py`, `geometry_validator.py`), tuần tra theo vòng (`patrol_lap_aggregator.py`), firmware K230 (`k230_mini_cam_streamer.py`), cầu nối ArduPilot (`ardupilot_mavlink_service.py`) và ESP32 E01 (`esp32_e01_ground_rx/`, `esp32_rf_serial_service.py`).
- `4_TRAIN_VA_XUAT_MODEL/`: Script huấn luyện YOLO26n và xuất ONNX/KModel.
- `5_DATASETS/`: `fpv_dataset_builder.py` (được bảo vệ SHA256); thư mục ảnh/nhãn cục bộ `datasets/` được bỏ qua khỏi Git & Docker.
- `6_KIEM_THU_TESTS/`: `verify_preserved.py`, `preservation_manifest.json`, và toàn bộ unit tests (`tests/`).
- `DOCS_HUONG_DAN/`: Tài liệu hướng dẫn chi tiết.

---

## 1. Chạy web cục bộ

Dùng Python 3.12. Tại thư mục chứa README, chạy các lệnh sau trên Windows.

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-web.txt
.venv\Scripts\python.exe 1_MO_WEB/d_smart_park_web_server.py --host 127.0.0.1 --port 8000 --no-tunnel
```

Mở [trang cục bộ](http://127.0.0.1:8000), đăng nhập bằng tài khoản quản trị cục bộ in trên cửa sổ dòng lệnh và chọn **Tải Video**. Không dùng mật khẩu mẫu cho dịch vụ công khai.

## 2. Đưa mã từ GitHub lên Render

Web cần máy chủ FastAPI để chạy model và truy cập SQLite. GitHub Pages chỉ phục vụ trang tĩnh. Bản này dùng Docker và Render Blueprint.

1. Giải nén gói vào thư mục dự án. Nếu đã có repo, tạo nhánh mới và chép đè các tệp cùng tên, giữ nguyên thư mục `.git`, dữ liệu và `.env` riêng. Đặt `Dockerfile`, `render.yaml`, `.dockerignore` và `.github/` ở cấp gốc. Không đưa nguyên ZIP lên repo.
2. Dùng GitHub Desktop xem thay đổi, commit và push. Kiểm tra trên GitHub có hai file `.onnx` trong `2_MODELS/web/` (mỗi file khoảng 10 MB), `1_MO_WEB/parking_inference.py`, `1_MO_WEB/assets/dashboard.css` và `requirements-web.txt`. Không commit thông tin đăng nhập, file `.db` hay video. Tab **Actions → Parking web** kiểm tra mã và chạy thử Docker. Hợp nhất nhánh khi kiểm tra thành công.
3. Tại [Render Dashboard](https://dashboard.render.com/), chọn **New → Blueprint**, kết nối repo và chọn nhánh triển khai. Đặt hai mật khẩu riêng, mỗi mật khẩu tối thiểu 8 ký tự, cho `DSMART_ADMIN_PASSWORD` và `DSMART_VIEWER_PASSWORD`. Blueprint tạo `K230_DEVICE_KEY`. Nếu đã có thiết bị, đặt khóa tương ứng trên Render và thiết bị.
4. Nếu đang dùng dịch vụ Docker có sẵn, cập nhật các biến `DSMART_CLOUD_MODE=1`, `DSMART_NO_PRELOAD=0`, `DSMART_INFER_BACKEND=onnx`, `DSMART_ALLOW_PUBLIC_REGISTER=0`, `DSMART_CORS_ORIGINS=none` và ba giá trị riêng ở trên. Chọn đường dẫn kiểm tra `/readyz` và triển khai lại. Chỉ cần một dịch vụ.
5. Mở đường dẫn `/api/warmup` trên tên miền vừa tạo. Khi chạy được, trường `ready` là `true`, `engine` là `onnx_dual`, `error` rỗng. `/healthz` kiểm tra tiến trình, còn `/readyz` chỉ trả HTTP 200 sau khi cả hai model đã chạy thử. Dùng tài khoản `admin_nitro` và mật khẩu đã đặt để thử video.
6. Bản mẫu dùng gói Free. Máy chủ có thể ngủ sau 15 phút không sử dụng. Lúc đó lần truy cập đầu cần thời gian khởi động lại. SQLite trong hệ thống tệp tạm thời có thể mất khi máy chủ ngủ, khởi động lại hoặc triển khai lại. Nếu cần giữ báo cáo, xuất trước hoặc dùng nơi lưu bền vững.

Xem [Render Blueprint](https://render.com/docs/infrastructure-as-code), [giới hạn gói Free](https://render.com/docs/free) và [GitHub Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/what-is-github-pages).

### Cách kiểm tra đồng bộ video

- Vừa mở video, xem thời gian phát có tăng và kiểm tra số liệu AI trên khung hình. RTT bao gồm mã hóa JPEG, truyền mạng, xử lý và nhận kết quả. FPS của AI được tính từ các lần nhận kết quả thành công.
- Kéo thanh tua về trước rồi quay lại, tạm dừng và đổi file. Khung cũ bị xóa khi đổi mốc phát. Khi tua nhanh hoặc mất mạng, khung có thể tạm biến mất. Trình duyệt dùng bộ xử lý cục bộ khi máy chủ chậm.
- Hai model gốc được xuất lại ở kích thước 640 × 384, gồm 12 pixel đệm trên và dưới ảnh 640 × 360. Khung xe và hình chữ nhật ô đỗ được tính riêng. Góc ô có thể lệch nếu ảnh mờ, xe che vạch hoặc camera xoay nhanh. Chưa huấn luyện lại trọng số.
- Bản Docker mặc định dùng ONNX để phân tích video. Để dùng các chức năng cũ nạp trực tiếp `.pt`, cài `requirements.txt` khi chạy cục bộ hoặc build Docker với `--build-arg INSTALL_TORCH=1`. Đặt `DSMART_INFER_BACKEND=torch` nếu muốn dùng PyTorch cho ảnh/video. Khi thay trọng số gốc, dùng môi trường đầy đủ có `onnx` và chạy `python 4_TRAIN_VA_XUAT_MODEL/export_web_onnx.py` để cập nhật bản web.
- Bộ CSS Tailwind được biên dịch sẵn. Nếu thay đổi lớp giao diện, biên dịch lại bằng Tailwind CSS 3.4.17 từ ba tệp HTML, dsmart_app.js, dsmart_ardupilot.js với các chỉ thị base, components và utilities.

## 3. Deploy tự host bằng Docker Compose (VPS)

```bash
cp .env.example .env
# Sửa mật khẩu và K230_DEVICE_KEY trong .env
docker compose up -d --build
```

Dữ liệu SQLite được lưu bền vững tại `/app/data/dsmart_park_web.db` trong volume `dsmart_data`.

---

## 4. Kết nối CanMV K230 Mini & ESP32 E01-2G4M27SX

- **ESP32-WROOM qua LoRa và USB**. Xem [kiểm tra MAVLink hai chiều, lỗi mất HEARTBEAT và PreArm](DOCS_HUONG_DAN/ESP32_LORA_ARM.md) trước khi dùng mẫu UART.
- **SpeedyBee F405 Mini chạy ArduCopter qua K230 Wi-Fi**. Xem [đấu UART, cấu hình thẻ nhớ và kiểm tra AUTO](DOCS_HUONG_DAN/F405_MINI_K230.md). Cần cập nhật chương trình K230 cùng máy chủ. Đặt thông tin riêng trong `/sdcard/k230_local.py`, dùng mẫu `3_CODE_THUAT_TOAN/k230_local.example.py`. Kiểm tra trước ở chế độ `mavlink_only`, sau đó chọn `stream_and_telemetry` nếu dùng cả camera và KPU.
- **RF ngoài trời (E01-2G4M27SX + ESP32)**: Nạp `3_CODE_THUAT_TOAN/esp32_e01_ground_rx/esp32_e01_ground_rx.ino` vào ESP32 mặt đất, cắm USB vào máy trạm chạy Ground Control để đẩy dữ liệu telemetry/báo cáo vòng lên dashboard qua `esp32_rf_serial_service.py`.

---

## 5. Kiểm tra toàn vẹn & Unit Tests

```bash
python -m pip install -r requirements-web.txt httpx==0.28.1
python -B 6_KIEM_THU_TESTS/verify_preserved.py
python -B -m unittest discover -s 6_KIEM_THU_TESTS/tests -v
```

Gói GitHub không chứa video, ảnh huấn luyện, ảnh kiểm thử thực địa, lịch sử Git hay thư mục kết quả huấn luyện. Hai bài kiểm thử dùng ảnh thực địa tự bỏ qua khi thiếu ảnh.
