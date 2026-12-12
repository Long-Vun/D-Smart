---
name: k230-rtsp-streaming
description: >-
  Chẩn đoán và sửa lỗi luồng video trực tiếp từ bo mạch CanMV K230 Mini
  (RTSP H.264 / MJPEG) về FastAPI server và trình duyệt Web (WebCodecs / Canvas).
  Dùng khi người dùng báo không đẩy được stream lên web, mất kết nối khi đổi Wi-Fi,
  hoặc video truyền về bị chậm, delay, khựng, giật.
---

# Quy Trình Chẩn Đoán & Sửa Lỗi Luồng CanMV K230 -> Web

Thực hiện kiểm tra lần lượt theo 4 tầng (từ bo mạch đến trình duyệt) trước khi sửa mã:

## Bước 1: Kiểm Tra Mạng LAN & Khả Năng Tiếp Cận Server
1. Kiểm tra IP LAN hiện tại của PC (`ipconfig`) và kiểm tra cổng `:8000` (`netstat -ano | Select-String ":8000"`).
2. Xác nhận `WEB_SERVER_URL` trong `3_CODE_THUAT_TOAN/k230_mini_cam_streamer.py` có cùng subnet với PC không (lưu ý: Wi-Fi trường học/công ty như `10.50.x.x` có thể dùng subnet mask rộng hơn `/24` hoặc chặn UDP broadcast / Client Isolation).
3. Kiểm tra server có đang lắng nghe `0.0.0.0:8000` (không phải `127.0.0.1:8000`) và cổng TCP 8000 đã mở qua Windows Firewall chưa.

## Bước 2: Kiểm Tra Bộ Phát RTSP Trên CanMV K230 Mini
1. Xác nhận `H264_PROFILE_MAIN`, `1280x720@30fps`, `SetOutBufs(..., 8, ...)`.
2. Xác nhận tham số timestamp của `rtspserver_sendvideodata` là **PTS đơn điệu tăng** (`stream_data.pts[p_i]` hoặc `time.ticks_ms()`), không phải hằng số.
3. Kiểm tra tải GIL của vòng AI (`CAR_AI_INTERVAL_SEC`, `gc.collect()`). Nếu cần cô lập lỗi, thử đặt `TELEMETRY_ENABLED = False` để xác nhận RTSP thuần đạt 30 FPS ổn định.

## Bước 3: Kiểm Tra Bộ Thu RTSP/TCP & WebSocket Trên FastAPI Server
1. Gọi API `/api/k230/control` và `/api/k230/telemetry/latest` để kiểm tra `rtsp_url`, `rtsp_connected`, `rtsp_fps`, `h264_available`, `stream_available`.
2. Đảm bảo `_k230_rtsp_pull_worker` dùng TCP interleaved (`RTP/AVP/TCP;unicast;interleaved=0-1`), giữ lại `play_tail` sau `PLAY 200 OK`, và tách đúng Single NAL / STAP-A / FU-A.
3. Đảm bảo hàng đợi WebSocket `/ws/k230/h264` chỉ bắt đầu gửi từ **Keyframe sống mới nhất** (không ghép `init_kf` cũ với P-frame của GOP mới) và xả hàng đợi an toàn theo ranh giới Keyframe.
4. Nếu có client mở Web qua `http://<LAN_IP>:8000` (không có WebCodecs), đảm bảo có luồng fallback `/api/k230/stream.mjpg` hoạt động.

## Bước 4: Kiểm Tra Trình Duyệt & Xác Minh
1. Xác nhận `window.VideoDecoder` có sẵn (chỉ có trên `localhost` / `127.0.0.1` / `https://`); nếu không, fallback tự động sang `/api/k230/stream.mjpg`.
2. Đảm bảo không vẽ đúp canvas (chỉ đánh dấu dirty trong `VideoDecoder.output` và vẽ 1 lần trong `requestAnimationFrame`), giữ nhịp poll telemetry hợp lý (`>= 250ms`), và tránh `backdrop-filter` / `blur` nặng trên dashboard.
3. Chạy kiểm thử xác minh:
   - `python 6_KIEM_THU_TESTS\verify_preserved.py`
   - Kiểm tra cú pháp JS (`node --check`) và toàn bộ ID DOM trong `1_MO_WEB/d_smart_park_web.html`.
   - Kiểm tra cú pháp Python (`py_compile`) và bộ test RTSP -> WebSocket end-to-end.
