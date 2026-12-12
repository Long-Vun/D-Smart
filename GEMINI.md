---
description: Quy tắc kỹ thuật bắt buộc cho dự án D-SMART-PARK-WEB & CanMV K230 Mini
---

# Quy Tắc Bắt Buộc — D-SMART-PARK-WEB & CanMV K230 Mini

## 1. Bảo Toàn Tập Tin & Cấu Trúc Một Nguồn Duy Nhất
- **Không bao giờ sửa** 7 tệp được bảo vệ SHA256 trong `6_KIEM_THU_TESTS/preservation_manifest.json` và `2_MODELS/weights/car-baseline-85cc33d3868c.pt`. Luôn chạy `python 6_KIEM_THU_TESTS\verify_preserved.py` sau khi sửa mã.
- Giữ 100% đồng nhất giữa `workerSrc` và `window._mainThreadFpvPool` trong `1_MO_WEB/d_smart_park_web.html` (không dùng dấu backtick bên trong `workerSrc`).
- Dự án dùng cấu trúc gọn **1 nguồn duy nhất** theo từng module (`1_MO_WEB/`, `2_MODELS/`, `3_CODE_THUAT_TOAN/`, `4_TRAIN_VA_XUAT_MODEL/`, `5_DATASETS/`, `6_KIEM_THU_TESTS/`) — không tạo lại các bản sao trùng lặp.

## 2. Ràng Buộc Phần Cứng & MicroPython CanMV K230 v1.8
- **Tương thích MicroPython**: Không dùng chuỗi nối liền kề (adjacent string literals), không dùng `math.hypot`, không dùng `np.where(cond)` 1 tham số.
- **VENC H.264 RTSP**:
  - **Bắt buộc dùng `H264_PROFILE_MAIN`** (không dùng `H264_PROFILE_BASELINE` vì firmware K230 v1.8 sinh PPS lỗi `68 48 e3 c8`).
  - Giữ độ phân giải gốc cảm biến `1280x720@30fps` với `SetOutBufs(venc_chn, 8, 1280, 720)` (không hạ dưới 8 buffer).
  - **Luôn truyền PTS đơn điệu tăng thực tế** (`stream_data.pts[p_i]` hoặc `time.ticks_ms()`) vào `rtspserver_sendvideodata(..., pts)`, tuyệt đối không truyền hằng số cố định (như `1000`).
  - Không để vòng lặp AI KPU chiếm dụng GIL/GC quá dày: giữ `CAR_AI_INTERVAL_SEC >= 0.35`, nhường `time.sleep_ms()` giữa các bước AI, và gọi `gc.collect()` thưa (`>= 200` frame).

## 3. Ràng Buộc Luồng Video RTSP -> FastAPI -> Trình Duyệt
- **Không dùng `cv2.VideoCapture` / FFmpeg UDP** để kéo RTSP K230 trên Windows (dễ treo 1–2 phút do Windows Firewall Public chặn cổng UDP). Luôn dùng bộ thu RTSP/TCP interleaved thuần Python (RFC 6184).
- **Chống vỡ GOP H.264**:
  - Không bao giờ gửi một Keyframe cũ (`init_kf`) rồi nối tiếp bằng P-frame giữa GOP hiện tại; client WebSocket mới phải đợi Keyframe (IDR) sống tiếp theo hoặc nhận đủ cả chuỗi từ Keyframe đó.
  - Không bao giờ xóa P-frame ở đầu hàng đợi khi đầy; nếu quá tải chỉ bỏ các P-frame còn lại và đợi Keyframe kế tiếp.
  - Khi nhận được `SPS`/`PPS` thực từ luồng, phải đẩy cập nhật `config` codec xuống client và reconfigure `VideoDecoder` nếu codec đổi.
- **Tương thích HTTP LAN (Non-Secure Context)**: `window.VideoDecoder` (WebCodecs) bị trình duyệt tắt trên `http://<LAN_IP>:8000`. Luôn duy trì cơ chế dự phòng JPEG (`/api/k230/stream.mjpg` giải mã từ H.264 khi có client HTTP LAN) hoặc cảnh báo rõ để dùng `http://127.0.0.1:8000` / HTTPS.
- **Hiệu năng UI Web**: Không dùng bóng nền `filter: blur(...)` chạy animation liên tục hay xếp chồng `backdrop-filter: blur(...)` lên dashboard có canvas video; chỉ vẽ canvas 1 lần mỗi `requestAnimationFrame` khi có khung hình mới (`dirty flag`), không vẽ đúp trong callback giải mã.
