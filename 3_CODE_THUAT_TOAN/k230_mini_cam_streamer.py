#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CanMV K230 Mini — Edge AI Interleaved Dual-Model KPU Engine & Telemetry Pusher
===============================================================================
Hỗ trợ 3 chế độ vận hành trên bo mạch CanMV K230 Mini (GC2093 / OV5647 / IMX335 CSI):
  1. `telemetry_only` (Chỉ truyền tín hiệu JSON đã xử lý trên KPU — Băng thông ~1 KB/s, 0% tải GPU PC):
     - KPU chạy xen kẽ (Interleaved Scheduling):
       + Model Ô đỗ 3 lớp (`slot_3class_yolo_k230.kmodel`): chạy định kỳ mỗi 3.0 giây (cập nhật lưới ô đỗ P-01..P-N vào RAM).
       + Model Nhận diện Xe (`car_yolo_k230.kmodel`): chạy liên tục ở mọi khung hình (30 FPS) và khớp hình học IoU + Tâm đáy xe
         với lưới ô đỗ trong RAM trên nhân RISC-V 1.6 GHz (< 0.2 ms).
     - Chỉ gửi gói JSON trạng thái (`slots`, `vehicles`, `counts`, `kpu_metrics`) về `/api/k230/telemetry`.
  2. `hybrid_event` (Mặc định khuyên dùng — Truyền JSON liên tục + Chỉ gửi kèm 1 ảnh JPEG nhẹ khi có xe vào/ra ô đỗ):
     - Vừa tiết kiệm > 95% băng thông và giải phóng hoàn toàn GPU máy chủ, vừa có ảnh chụp thực tế tại bãi mỗi khi đổi trạng thái.
  3. `raw_mjpeg` (Truyền luồng video HTTP MJPEG 60 FPS qua cổng :8080/stream.mjpeg).

Cách chạy trên bo mạch CanMV K230 Mini:
  - Mở CanMV IDE K230 -> Mở file `k230_mini_cam_streamer.py` -> Sửa `WEB_SERVER_URL` thành IP máy tính chạy Web
    (ví dụ `http://192.168.137.1:8000` nếu cắm cáp USB-RNDIS, hoặc `http://192.168.1.x:8000` qua Wi-Fi) -> Bấm Run (▶).

Cách chạy giả lập / kiểm thử ngay trên Windows PC:
  - `python k230_mini_cam_streamer.py --simulate --mode telemetry_only --server http://127.0.0.1:8000`
  - `python k230_mini_cam_streamer.py --simulate --mode hybrid_event --server http://127.0.0.1:8000`
"""

import os
try:
    import base64
except ImportError:
    import ubinascii as base64
import gc
import json
import math
import socket
import sys
import time

try:
    from media.sensor import Sensor, CAM_CHN_ID_0, CAM_CHN_ID_1, CAM_CHN_ID_2
    from media.media import MediaManager
    import image
    import nncase_runtime as nn  # type: ignore
    import ulab.numpy as np  # type: ignore
    K230_HARDWARE = True
except ImportError:
    K230_HARDWARE = False
    try:
        import numpy as np  # type: ignore
    except ImportError:
        np = None  # type: ignore

# ==============================================================================
# CẤU HÌNH MẶC ĐỊNH CHO BO MẠCH CANMV K230 MINI
# ==============================================================================
WEB_SERVER_URL = ""
AUTO_DISCOVER_UDP_PORT = 8888                 # Tự động tìm IP Web Server trong mạng LAN/Wi-Fi (không cần sửa tay khi đổi mạng)
WIFI_SSID = ""
WIFI_PASSWORD = ""
WIFI_PROFILES = []
STANDALONE_BOOT_DELAY_MS = 1500               # Chờ ổn định nguồn BEC 5V UAV & chip Wi-Fi K230 khi cấp nguồn độc lập
STANDALONE_RETRY_WIFI = True                  # Tự động thử lại Wi-Fi liên tục khi khởi động trên nguồn UAV (không bỏ cuộc sau 1 lần!)
DEVICE_KEY = ""
MIRROR_WEB_SERVER_URL = ""
MIRROR_DEVICE_KEY = ""
BOARD_ID = "canmv-k230-mini-01"

# Chế độ mặc định: "stream_and_telemetry" | "hybrid_event" | "telemetry_only" | "raw_mjpeg"
# - stream_and_telemetry: Vừa stream video MJPEG nhẹ vừa gửi dữ liệu số KPU (Xe + Ô trống) tách rời trên 2 luồng -> Web siêu nhẹ 0% tải AI!
OPERATING_MODE = "stream_and_telemetry"

STREAM_WIDTH = 512                   # Độ phân giải luồng stream video đẩy về Web (512x288 = 16:9, bội số 4096 byte NV12)
STREAM_HEIGHT = 288
AI_WIDTH = 640                       # Giữ nguyên độ phân giải kênh AI nhận diện trên CAM_CHN_ID_2 (640x360 RGBP888 -> KModel 640x640)
AI_HEIGHT = 360
STREAM_PORT = 8080
JPEG_QUALITY = 58

# Cấu hình truyền luồng Video RTSP Phần cứng H.264 (VENC -> rtsp://<IP_K230>:8554/live)
USE_RTSP_STREAM = True               # Bật H.264 VENC + RTSP Server trên luồng phần cứng riêng (siêu mượt, 0% nghẽn Python)
RTSP_PORT = 8554
RTSP_SESSION_NAME = "live"
RTSP_WIDTH = 512                     # Độ phân giải stream RTSP H.264 (512x288: 16:9 & bội số 4096 byte chống sọc cầu vồng VENC)
RTSP_HEIGHT = 288
RTSP_BITRATE_KBPS = 450              # 450 kbps tối ưu cho 512x288@30fps (ổn định cả Wi-Fi lẫn TLS Cloud WSS)

# Chế độ đẩy video H.264 ra Cloud/Internet (xuyên NAT/Router, hỗ trợ https:// và wss://):
# - "auto"   : Tự bật Cloud Push khi WEB_SERVER_URL là https:// hoặc tên miền/IP Public; dùng RTSP LAN khi ở mạng nội bộ
# - "always" : Luôn chủ động đẩy H.264 ra server (dùng được cả LAN lẫn Cloud)
# - "off"    : Chỉ phát RTSP Server cục bộ trong LAN
CLOUD_PUSH_MODE = "auto"

CAR_AI_INTERVAL_SEC = 0.35           # Chạy YOLO xe ~2.8 Hz (tuân thủ >=0.35s) để nhường >=80% GIL/DRAM cho luồng RTSP H.264 30 FPS không bị khựng
SLOT_UPDATE_INTERVAL_SEC = 2.0       # Quét lại vạch ô đỗ mỗi 2.0 giây (cập nhật nhanh gấp 3x khi drone di chuyển)
TELEMETRY_MAX_HZ = 6.0               # Gửi dữ liệu số 6 Hz qua TCP Keep-Alive (mượt hơn, gửi ngay khi đổi trạng thái)
STREAM_MAX_FPS = 30.0                # Tốc độ đẩy tối đa khi dùng fallback MJPEG

# Đường dẫn file .kmodel trên thẻ nhớ TF của CanMV K230 Mini
CAR_KMODEL_PATH = "/sdcard/k230_models/car_yolo_k230.kmodel"
SLOT_3CLASS_KMODEL_PATH = "/sdcard/k230_models/slot_3class_yolo_k230.kmodel"

# Chu kỳ lập lịch xen kẽ (Interleaved Dual-Model Scheduling)
CAR_TARGET_FPS = 30
SNAPSHOT_HEARTBEAT_SEC = 2.5         # Trong chế độ hybrid_event, gửi 1 ảnh nền nhẹ mỗi 2.5s hoặc ngay khi có xe vào/ra
KMODEL_INPUT_SIZE = 640              # Kích thước tensor đầu vào của .kmodel (640x640 letterbox RGB888)
CAR_CONF_THRESH = 0.48
SLOT_CONF_THRESH = 0.50
NMS_IOU_THRESH = 0.45

# ==============================================================================
# CAU HINH TRUYEN DU LIEU NHAN DIEN QUA EBYTE E01-2G4M27SX (nRF24L01P + PA/LNA 2.4GHz)
# [K230 Mini] --(18B Binary + CRC16)--> [E01-2G4M27SX] ~~~> [ESP32 + E01 RX] --(JSON USB)--> [Web]
# LUU Y NGUON: E01-2G4M27SX BAT BUOC DUNG NGUON 3.3V DOC LAP >= 1.5A + TU 100uF (KHONG CAP 5V!)
# ==============================================================================
RF_E01_ENABLED = False               # Doi thanh True khi gan module E01-2G4M27SX len K230 Mini
RF_E01_TRANSPORT = "e01_spi"         # "e01_spi" (SPI truc tiep nRF24) | "uart" (xuat 18B Binary+CRC16 ra UART)
RF_E01_CHANNEL = 118  # Must match the ground station (2518 MHz, clean channel)
RF_E01_PIPE_ADDR = b"DSP01"          # 5-byte dia chi khop voi code ESP32 Ground RX
RF_E01_PA_LEVEL = 1                  # 0=MIN, 1=LOW (test ban <3m), 2=HIGH, 3=MAX (27dBm/500mW bay ngoai troi)
RF_E01_LIVE_INTERVAL_SEC = 1.0       # Chu ky phat goi 18-byte LIVE khi dang bay
RF_E01_LAP_REPEAT = 3                # Gui lap 3 lan goi LAP_COMPLETE khi chot vong de chong rot goi
RF_E01_SPI_ID = 1
RF_E01_PIN_CSN = 14
RF_E01_PIN_SCK = 15
RF_E01_PIN_MOSI = 16
RF_E01_PIN_MISO = 17
RF_E01_PIN_CE = 18
RF_E01_USE_SOFT_SPI = False
RF_E01_UART_ID = 2
RF_E01_UART_BAUD = 115200

# ==============================================================================
# CAU NOI MAVLINK2 KHONG DAY 2 CHIEU: SPEEDYBEE F405 MINI UART <-> K230 MINI <-> WEB (WI-FI/4G)
#   Day noi (chi can 3 day): FC TX -> K230 RX (GPIO4) | FC RX -> K230 TX (GPIO3) | GND <-> GND
#   ArduPilot Mission Planner: SERIALx_PROTOCOL = 2 (MAVLink2), SERIALx_BAUD = 57 (57600)
# ==============================================================================
MAVLINK_BRIDGE_ENABLED = True
MAVLINK_UART_ID = 1
MAVLINK_UART_TX_PIN = 3
MAVLINK_UART_RX_PIN = 4
MAVLINK_UART_BAUD = 57600

# Keep deploy-specific values on the SD card, outside Git.
try:
    import k230_local as _local
except ImportError:
    _local = None
if _local is not None:
    WIFI_SSID = _local.WIFI_SSID
    WIFI_PASSWORD = _local.WIFI_PASSWORD
    WEB_SERVER_URL = _local.WEB_SERVER_URL.strip().rstrip("/")
    DEVICE_KEY = _local.DEVICE_KEY.strip()
    MIRROR_WEB_SERVER_URL = str(getattr(_local, "MIRROR_WEB_SERVER_URL", "") or "").strip().rstrip("/")
    MIRROR_DEVICE_KEY = str(getattr(_local, "MIRROR_DEVICE_KEY", "") or "").strip() or DEVICE_KEY
    OPERATING_MODE = getattr(_local, "OPERATING_MODE", OPERATING_MODE)
    MAVLINK_UART_BAUD = getattr(_local, "MAVLINK_UART_BAUD", MAVLINK_UART_BAUD)
    BOARD_ID = getattr(_local, "BOARD_ID", BOARD_ID)
    WIFI_PROFILES = getattr(_local, "WIFI_PROFILES", [])
    RF_E01_CHANNEL = int(getattr(_local, "RF_E01_CHANNEL", RF_E01_CHANNEL))
    RF_E01_ENABLED = OPERATING_MODE in ("parking_dual","parking_rf") and getattr(_local, "RF_E01_ENABLED", False) is True

PARKING_LINK = OPERATING_MODE in ("parking_dual","parking_rf")
if PARKING_LINK:
    # Parking traffic never configures any UART or starts a flight bridge.
    MAVLINK_BRIDGE_ENABLED = False
    STREAM_WIDTH = STREAM_HEIGHT = 224
    CAR_CONF_THRESH = 0.36
    SLOT_CONF_THRESH = 0.42
    RF_E01_USE_SOFT_SPI = True
    RF_E01_PA_LEVEL = max(0, min(3, int(getattr(_local, "RF_E01_PA_LEVEL", 0)))) if _local is not None else 0
    if RF_E01_ENABLED:
        pins = getattr(_local, "RF_E01_PINS", ())
        if (not isinstance(pins,(tuple,list)) or len(pins)!=5 or
                not all(type(i) is int and i in (3,4,41,42,43,46,47) for i in pins)
                or len(set(pins))!=5):
            print("[PARK] E01 OFF: verify CE CSN SCK MOSI MISO in k230_local.py")
            RF_E01_ENABLED = False
        else:
            RF_E01_PIN_CE, RF_E01_PIN_CSN, RF_E01_PIN_SCK, RF_E01_PIN_MOSI, RF_E01_PIN_MISO = pins
    if not RF_E01_ENABLED:
        print("[PARK] E01 disabled: no RF data")
    if OPERATING_MODE == "parking_rf" and not RF_E01_ENABLED:
        raise ValueError("parking_rf needs verified RF_E01_PINS and RF_E01_ENABLED=True")


# ==============================================================================
# BẢNG ĐIỀU KHIỂN BẬT/TẮT 2 KÊNH ĐỘC LẬP (dùng 1 trong 2 hoặc cả 2 cùng hoạt động)
#   - STREAM_ENABLED    : gửi luồng hình ảnh MJPEG về web (/api/k230/push_raw)
#   - TELEMETRY_ENABLED : chạy KPU + gửi dữ liệu số Xe/Ô trống về web (/api/k230/telemetry)
# ==============================================================================
CONTROL_POLL_SEC = 2.0
CONTROL_STATE = {"stream": True, "telemetry": True, "version": 0}


def mode_to_flags(mode):
    """stream_and_telemetry -> (True, True) | telemetry_only/hybrid_event -> (False, True) | raw_mjpeg -> (True, False)."""
    if mode == "raw_mjpeg":
        return True, False
    if mode in ("telemetry_only", "hybrid_event"):
        return False, True
    return True, True


def apply_control_from_response(resp):
    """Cập nhật cờ bật/tắt từ phản hồi server. Chỉ nhận khi Admin đã thay đổi (version > 1) và version mới."""
    try:
        ctrl = resp.get("control") if isinstance(resp, dict) else None
        if not ctrl:
            return False
        ver = int(ctrl.get("version", 0))
        if (ver > 1 and ver != CONTROL_STATE["version"]) or (PARKING_LINK and ver==1 and CONTROL_STATE["version"]==0):
            CONTROL_STATE["stream"] = bool(ctrl.get("stream_enabled", True))
            CONTROL_STATE["telemetry"] = bool(ctrl.get("telemetry_enabled", True))
            CONTROL_STATE["version"] = ver
            print("[K230-CTRL] Stream=%s | Telemetry=%s (v%d)" % (
                "ON" if CONTROL_STATE["stream"] else "OFF", "ON" if CONTROL_STATE["telemetry"] else "OFF", ver))
            return True
    except Exception:
        pass
    return False


def decode_yolo_kpu_output(
    out_arr,
    num_classes=1,
    conf_thresh=0.32,
    iou_thresh=0.45,
    src_w=640,
    src_h=360,
    model_size=640,
    max_det=None,
):
    """
    Giải mã đầu ra tensor YOLO11n/YOLO26n từ K230 KPU (hoặc nncase.Simulator):
      - Hỗ trợ shape [1, 4 + nc, N] (ví dụ [1, 5, 8400] cho xe, [1, 7, 8400] cho ô đỗ 3 lớp)
      - Chọn đúng 1 lớp argmax tốt nhất trên mỗi anchor (khớp chuẩn Ultralytics multi_label=False)
      - Hỗ trợ tự động un-letterbox từ (model_size x model_size) về tọa độ camera (src_w x src_h)
      - Chạy được trên cả ulab.numpy (CanMV K230 MicroPython) lẫn NumPy chuẩn trên PC.
    Trả về danh sách [x1, y1, x2, y2, score, cls_id] đã lọc NMS.
    """
    if out_arr is None:
        return []
    if max_det is None:
        max_det = 160 if int(num_classes) > 1 else 80
    arr = out_arr[0] if len(out_arr.shape) == 3 else out_arr
    # Đảm bảo hàng là (4 + nc), cột là số anchor N
    if arr.shape[0] != (4 + num_classes) and arr.shape[1] == (4 + num_classes):
        arr = arr.T
    if arr.shape[0] < 4 + num_classes:
        return []

    scale = min(float(model_size) / max(1.0, float(src_w)), float(model_size) / max(1.0, float(src_h)))
    nw = round(src_w * scale)
    nh = round(src_h * scale)
    pad_x = (model_size - nw) * 0.5
    pad_y = (model_size - nh) * 0.5
    inv_scale = 1.0 / max(1e-6, scale)
    min_wh = 2.0 if int(num_classes) > 1 else 8.0

    def _find_ge_indices(vec, thr, n_len):
        if np is not None and hasattr(np, "nonzero"):
            try:
                return np.nonzero(vec >= thr)[0]
            except Exception:
                pass
        if np is not None and hasattr(np, "max"):
            out_idx = []
            blk = 80
            b0 = 0
            while b0 < n_len:
                b1 = b0 + blk
                if b1 > n_len:
                    b1 = n_len
                try:
                    b_max = float(np.max(vec[b0:b1]))
                except Exception:
                    b_max = thr
                if b_max >= thr:
                    for k in range(b0, b1):
                        if float(vec[k]) >= thr:
                            out_idx.append(k)
                b0 = b1
            return out_idx
        return [i for i in range(n_len) if float(vec[i]) >= thr]

    cands = []
    n_anchors = arr.shape[1]
    if np is not None:
        scores_mat = arr[4 : 4 + num_classes, :]
        if num_classes == 1:
            best_sc = scores_mat[0]
            idxs = _find_ge_indices(best_sc, conf_thresh, n_anchors)
            for idx in idxs:
                ii = int(idx)
                sc = float(best_sc[ii])
                cx = float(arr[0, ii])
                cy = float(arr[1, ii])
                bw = float(arr[2, ii])
                bh = float(arr[3, ii])
                x1 = max(0.0, min(float(src_w), (cx - 0.5 * bw - pad_x) * inv_scale))
                y1 = max(0.0, min(float(src_h), (cy - 0.5 * bh - pad_y) * inv_scale))
                x2 = max(0.0, min(float(src_w), (cx + 0.5 * bw - pad_x) * inv_scale))
                y2 = max(0.0, min(float(src_h), (cy + 0.5 * bh - pad_y) * inv_scale))
                if (x2 - x1) >= min_wh and (y2 - y1) >= min_wh:
                    cands.append([x1, y1, x2, y2, sc, 0])
        else:
            best_sc = scores_mat[0]
            if hasattr(np, "maximum"):
                for c_id in range(1, num_classes):
                    best_sc = np.maximum(best_sc, scores_mat[c_id])
                idxs = _find_ge_indices(best_sc, conf_thresh, n_anchors)
            else:
                idxs = [i for i in range(n_anchors) if max(float(scores_mat[c, i]) for c in range(num_classes)) >= conf_thresh]
            for idx in idxs:
                ii = int(idx)
                best_c = 0
                sc = float(scores_mat[0, ii])
                for c_id in range(1, num_classes):
                    v_sc = float(scores_mat[c_id, ii])
                    if v_sc > sc:
                        sc = v_sc
                        best_c = c_id
                cx = float(arr[0, ii])
                cy = float(arr[1, ii])
                bw = float(arr[2, ii])
                bh = float(arr[3, ii])
                x1 = max(0.0, min(float(src_w), (cx - 0.5 * bw - pad_x) * inv_scale))
                y1 = max(0.0, min(float(src_h), (cy - 0.5 * bh - pad_y) * inv_scale))
                x2 = max(0.0, min(float(src_w), (cx + 0.5 * bw - pad_x) * inv_scale))
                y2 = max(0.0, min(float(src_h), (cy + 0.5 * bh - pad_y) * inv_scale))
                if (x2 - x1) >= min_wh and (y2 - y1) >= min_wh:
                    cands.append([x1, y1, x2, y2, sc, best_c])
    if not cands:
        return []

    cands.sort(key=lambda b: b[4], reverse=True)
    kept = []
    for box in cands:
        dup = False
        for k in kept:
            if k[5] == box[5] and _bbox_iou(box[:4], k[:4]) > iou_thresh:
                dup = True
                break
        if not dup:
            kept.append(box)
            if len(kept) >= max_det:
                break
    return kept


class K230OnboardKpuRunner:
    """Trình chạy AI2D (Letterbox RGB888) + KPU (.kmodel INT8) trực tiếp trên phần cứng CanMV K230 Mini."""

    def __init__(self, kmodel_path, num_classes, src_w=640, src_h=360, model_size=640):
        self.kmodel_path = kmodel_path
        self.num_classes = int(num_classes)
        self.src_w = int(src_w)
        self.src_h = int(src_h)
        self.model_size = int(model_size)
        self.kpu = None
        self.ai2d = None
        self.ai2d_builder = None
        self.ai2d_out = None
        self.ready = False
        self._load()

    def _load(self):
        if not K230_HARDWARE:
            return
        try:
            import os
            try:
                os.stat(self.kmodel_path)
            except OSError:
                print(f"[K230-KPU] Không tìm thấy file model: {self.kmodel_path}")
                return
            self.kpu = nn.kpu()
            self.kpu.load_kmodel(self.kmodel_path)

            scale = min(float(self.model_size) / self.src_w, float(self.model_size) / self.src_h)
            nw = int(round(self.src_w * scale))
            nh = int(round(self.src_h * scale))
            top = (self.model_size - nh) // 2
            bottom = self.model_size - nh - top
            left = (self.model_size - nw) // 2
            right = self.model_size - nw - left

            self.ai2d = nn.ai2d()
            self.ai2d.set_dtype(nn.ai2d_format.NCHW_FMT, nn.ai2d_format.NCHW_FMT, np.uint8, np.uint8)
            self.ai2d.set_pad_param(True, [0, 0, 0, 0, top, bottom, left, right], 0, [114, 114, 114])
            self.ai2d.set_resize_param(True, nn.interp_method.tf_bilinear, nn.interp_mode.half_pixel)
            self.ai2d_builder = self.ai2d.build(
                [1, 3, self.src_h, self.src_w],
                [1, 3, self.model_size, self.model_size],
            )
            self.ai2d_out = nn.from_numpy(np.ones((1, 3, self.model_size, self.model_size), dtype=np.uint8))
            self.ready = True
            print(f"[K230-KPU] Đã nạp thành công: {self.kmodel_path} ({self.model_size}x{self.model_size} INT8)")
        except Exception as exc:
            print(f"[K230-KPU] Lỗi nạp {self.kmodel_path}: {exc}")
            self.ready = False

    def infer(self, rgb888p_np, conf_thresh=0.32, iou_thresh=0.45):
        if not self.ready or self.kpu is None:
            return [], 0.0
        t0 = time.ticks_ms() if hasattr(time, "ticks_ms") else int(time.time() * 1000)
        inp_tensor = nn.from_numpy(rgb888p_np)
        self.ai2d_builder.run(inp_tensor, self.ai2d_out)
        self.kpu.set_input_tensor(0, self.ai2d_out)
        self.kpu.run()
        out_np = self.kpu.get_output_tensor(0).to_numpy()
        dets = decode_yolo_kpu_output(
            out_np,
            num_classes=self.num_classes,
            conf_thresh=conf_thresh,
            iou_thresh=iou_thresh,
            src_w=self.src_w,
            src_h=self.src_h,
            model_size=self.model_size,
        )
        t1 = time.ticks_ms() if hasattr(time, "ticks_ms") else int(time.time() * 1000)
        elapsed_ms = float(time.ticks_diff(t1, t0)) if hasattr(time, "ticks_diff") else float(t1 - t0)
        return dets, elapsed_ms


# ==============================================================================
# THUẬT TOÁN HẬU XỬ LÝ HÌNH HỌC TRÊN NHÂN RISC-V 1.6GHz (< 0.2ms / FRAME)
# ==============================================================================
def _bbox_iou(box_a, box_b):
    ax1, ay1, ax2, ay2 = box_a
    bx1, by1, bx2, by2 = box_b
    ix1 = max(ax1, bx1)
    iy1 = max(ay1, by1)
    ix2 = min(ax2, bx2)
    iy2 = min(ay2, by2)
    iw = max(0.0, ix2 - ix1)
    ih = max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    area_a = max(1.0, (ax2 - ax1) * (ay2 - ay1))
    area_b = max(1.0, (bx2 - bx1) * (by2 - by1))
    return inter / (area_a + area_b - inter)


def _point_in_polygon(px, py, polygon):
    inside = False
    n = len(polygon)
    j = n - 1
    for i in range(n):
        xi, yi = polygon[i][0], polygon[i][1]
        xj, yj = polygon[j][0], polygon[j][1]
        intersect = ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / ((yj - yi) or 1e-6) + xi)
        if intersect:
            inside = not inside
        j = i
    return inside


def _median(vals):
    s = sorted(vals)
    n = len(s)
    if n == 0:
        return 0.0
    return s[n // 2] if (n % 2) else 0.5 * (s[n // 2 - 1] + s[n // 2])


def _make_slot(poly, conf):
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return {
        "slot_index": 0,
        "slot_id": "",
        "confidence": round(float(conf), 3),
        "bbox": [round(min(xs), 1), round(min(ys), 1), round(max(xs), 1), round(max(ys), 1)],
        "polygon": [[round(p[0], 1), round(p[1], 1)] for p in poly],
        "occupancy": "free",
        "candidate_vehicle_ids": [],
        "association_ambiguous": False,
    }


def _is_valid_k230_slot_quad(poly, frame_w=640, frame_h=360):
    """
    Kiểm định hình học nghiêm ngặt cho đa giác 4 đỉnh của ô đỗ xe (loại bỏ 100% tam giác méo,
    dải hẹp trên trần nhà, hình vuông khổng lồ trên tường/khuôn mặt hoặc tứ giác tự cắt):
      - Đa giác lồi 4 đỉnh rõ ràng (cùng dấu tích có hướng ở cả 4 góc).
      - Cạnh đối diện xấp xỉ song song và có độ dài tương đồng (hình bình hành / chữ nhật phối cảnh).
      - Tỷ lệ cạnh dài / cạnh ngắn nằm trong ngưỡng ô đỗ thực tế [1.18, 3.05] (hỗ trợ cả ô dọc và ô ngang).
    """
    if not poly or len(poly) != 4:
        return False
    p0, p1, p2, p3 = poly[0], poly[1], poly[2], poly[3]

    # 1. Kiểm tra tính lồi nghiêm ngặt ở cả 4 đỉnh
    pos_c = 0
    neg_c = 0
    for i in range(4):
        a = poly[i]
        b = poly[(i + 1) & 3]
        c = poly[(i + 2) & 3]
        cross = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
        if cross > 12.0:
            pos_c += 1
        elif cross < -12.0:
            neg_c += 1
        else:
            return False
    if pos_c != 4 and neg_c != 4:
        return False

    # 2. Độ dài 4 cạnh (không dùng math.hypot để tương thích 100% CanMV MicroPython)
    dx_t, dy_t = p1[0] - p0[0], p1[1] - p0[1]
    dx_b, dy_b = p2[0] - p3[0], p2[1] - p3[1]
    dx_l, dy_l = p3[0] - p0[0], p3[1] - p0[1]
    dx_r, dy_r = p2[0] - p1[0], p2[1] - p1[1]

    w_top = math.sqrt(dx_t * dx_t + dy_t * dy_t)
    w_bot = math.sqrt(dx_b * dx_b + dy_b * dy_b)
    l_left = math.sqrt(dx_l * dx_l + dy_l * dy_l)
    l_right = math.sqrt(dx_r * dx_r + dy_r * dy_r)

    min_w_lim = 0.046 * frame_w
    max_w_lim = 0.225 * frame_w
    min_l_lim = 0.115 * frame_h
    max_l_lim = 0.48 * frame_h
    if w_top < min_w_lim or w_bot < min_w_lim or w_top > max_w_lim or w_bot > max_w_lim:
        return False
    if l_left < min_l_lim or l_right < min_l_lim or l_left > max_l_lim or l_right > max_l_lim:
        return False

    # 3. Hai cạnh đối phải tương đồng về chiều dài (loại bỏ tam giác suy biến như Slot #1)
    if min(w_top, w_bot) / max(w_top, w_bot) < 0.68:
        return False
    if min(l_left, l_right) / max(l_left, l_right) < 0.70:
        return False

    # 4. Hai cạnh đối phải gần song song
    dot_lr = (dx_l * dx_r + dy_l * dy_r) / max(1e-6, l_left * l_right)
    dot_tb = (dx_t * dx_b + dy_t * dy_b) / max(1e-6, w_top * w_bot)
    if dot_lr < 0.90 or dot_tb < 0.88:
        return False

    # 5. Góc giữa hai cạnh kề cả 4 đỉnh phải gần vuông (|cos| <= 0.34 -> ~70..110 độ)
    edges_vec = [
        (dx_t, dy_t, w_top),
        (dx_r, dy_r, l_right),
        (-dx_b, -dy_b, w_bot),
        (-dx_l, -dy_l, l_left),
    ]
    for k in range(4):
        ux, uy, lu = edges_vec[k]
        vx, vy, lv = edges_vec[(k + 1) & 3]
        cos_adj = abs(ux * vx + uy * vy) / max(1e-6, lu * lv)
        if cos_adj > 0.34:
            return False

    # 6. Tỷ lệ khung ô đỗ thực tế (loại bỏ dải hẹp 8:1 như Slot #36 và ô vuông 1:1 như Slot #10)
    avg_w = 0.5 * (w_top + w_bot)
    avg_l = 0.5 * (l_left + l_right)
    aspect = max(avg_w, avg_l) / max(1.0, min(avg_w, avg_l))
    if aspect < 1.18 or aspect > 3.10:
        return False
    return True


def eval_k230_scene_guard(rgb888p_np):
    """
    Bộ lọc cảnh thông minh siêu nhẹ (< 1.0 ms trên K230 RISC-V, lấy mẫu lưới thưa):
    Phát hiện khi camera đang chĩa lên trần nhà/tường trơn không có vạch kẻ, phòng tối đen,
    đèn tuýp chói lóa hoặc khuôn mặt người cận cảnh để tự động xóa sạch ô đỗ giả!
    Vẫn giữ nhạy 100% cho cả bãi đỗ thật ngoài trời lẫn mô hình bãi đỗ xe dưới đèn LED trong nhà.
    """
    if rgb888p_np is None:
        return {"is_parking_lot": True, "reason": "no_frame_ref"}
    try:
        sh = rgb888p_np.shape
        if len(sh) == 4:
            r_ch, g_ch, b_ch = rgb888p_np[0, 0], rgb888p_np[0, 1], rgb888p_np[0, 2]
            h, w = int(sh[2]), int(sh[3])
        elif len(sh) == 3 and sh[0] == 3:
            r_ch, g_ch, b_ch = rgb888p_np[0], rgb888p_np[1], rgb888p_np[2]
            h, w = int(sh[1]), int(sh[2])
        elif len(sh) == 3 and sh[2] == 3:
            r_ch, g_ch, b_ch = rgb888p_np[:, :, 0], rgb888p_np[:, :, 1], rgb888p_np[:, :, 2]
            h, w = int(sh[0]), int(sh[1])
        else:
            return {"is_parking_lot": True, "reason": "unknown_shape"}

        step = 16
        tot = 0
        dark_cnt = 0
        bright_cnt = 0
        skin_cnt = 0
        vivid_cnt = 0
        sharp_edge_cnt = 0
        flat_cnt = 0
        green_cnt = 0
        top_split = int(h * 0.44)
        top_tot = 0
        top_flat_cnt = 0
        top_mid_cnt = 0
        bot_tot = 0
        bot_dark_cnt = 0
        y = 24
        while y < h - 24:
            x = 24
            prev_lum = -1
            while x < w - 24:
                rv = int(r_ch[y, x])
                gv = int(g_ch[y, x])
                bv = int(b_ch[y, x])
                lum = (rv * 77 + gv * 150 + bv * 29) >> 8
                tot += 1
                if lum <= 45:
                    dark_cnt += 1
                elif lum >= 238:
                    bright_cnt += 1
                mx = rv if rv >= gv else gv
                if bv > mx:
                    mx = bv
                mn = rv if rv <= gv else gv
                if bv < mn:
                    mn = bv
                chr_v = mx - mn
                if chr_v >= 68:
                    vivid_cnt += 1
                if rv >= 45 and rv <= 235 and (rv - gv) >= 7 and (rv - bv) >= 12 and gv >= (bv - 2) and (rv - bv) <= 110:
                    skin_cnt += 1
                is_flat = (prev_lum >= 0 and abs(lum - prev_lum) <= 5)
                if is_flat:
                    flat_cnt += 1
                if gv >= 58 and (gv - rv) >= 14 and (gv - bv) >= 10:
                    green_cnt += 1
                if y < top_split:
                    top_tot += 1
                    if is_flat:
                        top_flat_cnt += 1
                    if lum >= 105:
                        top_mid_cnt += 1
                else:
                    bot_tot += 1
                    if lum <= 72:
                        bot_dark_cnt += 1
                if prev_lum >= 0 and abs(lum - prev_lum) >= 32:
                    sharp_edge_cnt += 1
                prev_lum = lum
                x += step
            y += step

        if tot <= 0:
            return {"is_parking_lot": True, "reason": "empty_sample"}
        dark_r = dark_cnt / float(tot)
        bright_r = bright_cnt / float(tot)
        skin_r = skin_cnt / float(tot)
        vivid_r = vivid_cnt / float(tot)
        edge_r = sharp_edge_cnt / float(tot)
        flat_r = flat_cnt / float(tot)
        green_r = green_cnt / float(tot)
        top_flat_r = (top_flat_cnt / float(top_tot)) if top_tot > 0 else 0.0
        top_mid_r = (top_mid_cnt / float(top_tot)) if top_tot > 0 else 0.0
        bot_dark_r = (bot_dark_cnt / float(bot_tot)) if bot_tot > 0 else 0.0

        if dark_r >= 0.38:
            return {"is_parking_lot": False, "reason": "too_dark", "edge_ratio": round(edge_r, 3)}
        if bright_r >= 0.34:
            return {"is_parking_lot": False, "reason": "overexposed_lamp", "edge_ratio": round(edge_r, 3)}
        if skin_r >= 0.14:
            return {"is_parking_lot": False, "reason": "human_skin_closeup", "skin_ratio": round(skin_r, 3)}
        if vivid_r >= 0.55 and edge_r < 0.06:
            return {"is_parking_lot": False, "reason": "vivid_indoor_clutter", "vivid_ratio": round(vivid_r, 3)}
        if edge_r < 0.016:
            return {"is_parking_lot": False, "reason": "blank_wall_or_ceiling", "edge_ratio": round(edge_r, 3)}
        if flat_r >= 0.68 and edge_r < 0.11:
            return {"is_parking_lot": False, "reason": "smooth_indoor_surface", "flat_ratio": round(flat_r, 3), "edge_ratio": round(edge_r, 3)}
        if top_tot > 0 and bot_tot > 0 and top_flat_r >= 0.65 and top_mid_r >= 0.70 and bot_dark_r >= 0.30:
            return {"is_parking_lot": False, "reason": "indoor_room_view", "top_flat_ratio": round(top_flat_r, 3), "bot_dark_ratio": round(bot_dark_r, 3)}
        return {"is_parking_lot": True, "reason": "ok", "edge_ratio": round(edge_r, 3)}
    except Exception:
        return {"is_parking_lot": True, "reason": "guard_bypass"}


def _k230_extract_rgb_channels(rgb888p_np):
    if rgb888p_np is None:
        return None
    sh = rgb888p_np.shape
    if len(sh) == 4:
        return rgb888p_np[0, 0], rgb888p_np[0, 1], rgb888p_np[0, 2], int(sh[2]), int(sh[3])
    if len(sh) == 3 and sh[0] == 3:
        return rgb888p_np[0], rgb888p_np[1], rgb888p_np[2], int(sh[1]), int(sh[2])
    if len(sh) == 3 and sh[2] == 3:
        return rgb888p_np[:, :, 0], rgb888p_np[:, :, 1], rgb888p_np[:, :, 2], int(sh[0]), int(sh[1])
    return None


def _k230_slot_has_border_paint(rgb888p_np, poly):
    """Kiểm tra tối thiểu 2/4 cạnh ô đỗ có tương phản vạch sơn thật, loại bỏ gạch lát nền đồng nhất."""
    ch = _k230_extract_rgb_channels(rgb888p_np)
    if ch is None or (not poly) or len(poly) != 4:
        return True
    r_ch, g_ch, b_ch, h, w = ch

    def _lum_at(px, py):
        ix = int(px)
        iy = int(py)
        if ix < 0:
            ix = 0
        elif ix >= w:
            ix = w - 1
        if iy < 0:
            iy = 0
        elif iy >= h:
            iy = h - 1
        return (int(r_ch[iy, ix]) * 77 + int(g_ch[iy, ix]) * 150 + int(b_ch[iy, ix]) * 29) >> 8

    cx = 0.25 * (poly[0][0] + poly[1][0] + poly[2][0] + poly[3][0])
    cy = 0.25 * (poly[0][1] + poly[1][1] + poly[2][1] + poly[3][1])
    paint_edges = 0
    for k in range(4):
        ax, ay = poly[k]
        bx, by = poly[(k + 1) & 3]
        ex = bx - ax
        ey = by - ay
        elen = math.sqrt(ex * ex + ey * ey)
        if elen < 6.0:
            continue
        nx = -ey / elen
        ny = ex / elen
        mx_e = 0.5 * (ax + bx)
        my_e = 0.5 * (ay + by)
        if ((cx - mx_e) * nx + (cy - my_e) * ny) < 0.0:
            nx = -nx
            ny = -ny
        sum_grad = 0.0
        sum_in_diff = 0.0
        for t in (0.2, 0.35, 0.5, 0.65, 0.8):
            px = ax + ex * t
            py = ay + ey * t
            le = _lum_at(px, py)
            lin = _lum_at(px + nx * 4.5, py + ny * 4.5)
            lout = _lum_at(px - nx * 4.5, py - ny * 4.5)
            g1 = abs(le - lin)
            g2 = abs(le - lout)
            sum_grad += g1 if g1 >= g2 else g2
            sum_in_diff += (le - lin)
        if (sum_grad / 5.0) >= 18.0 or (sum_in_diff / 5.0) >= 16.0:
            paint_edges += 1
    return paint_edges >= 2


def _filter_k230_vehicles(vehicles, slots, frame_w=640, frame_h=360):
    """Loại bỏ nhận nhầm kích thước lớn/méo cạnh màn hình trong nhà (bàn ghế, laptop, hộp đồ)."""
    if not vehicles:
        return []
    fw = float(max(1, frame_w))
    fh = float(max(1, frame_h))
    frame_area = fw * fh
    has_slots = bool(slots)
    kept = []
    for v in vehicles:
        bb = v.get("bbox") or []
        if len(bb) < 4:
            continue
        x1, y1, x2, y2 = float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3])
        bw = x2 - x1
        bh = y2 - y1
        if bw <= 4.0 or bh <= 4.0:
            continue
        area_r = (bw * bh) / frame_area
        aspect = max(bw, bh) / max(1.0, min(bw, bh))
        conf = float(v.get("confidence") or 0.0)
        if bw > 0.30 * fw or bh > 0.44 * fh or area_r > 0.075 or aspect > 3.5:
            continue
        if not has_slots:
            if conf < 0.58 or area_r > 0.055 or bw > 0.24 * fw or bh > 0.36 * fh:
                continue
            clipped = (x1 <= 4.0 or x2 >= fw - 4.0 or y1 <= 4.0 or y2 >= fh - 4.0)
            if clipped and conf < 0.80:
                continue
        item = dict(v)
        item["vehicle_id"] = len(kept) + 1
        kept.append(item)
    return kept


def solve_3class_primitives_on_k230(corners, h_lines, v_lines, frame_w=640, frame_h=360):
    """
    Ghép ô đỗ từ 3 lớp YOLO (corner / horizontal_line / vertical_line):
      1) Cặp vạch ngang đầu–cuối từng ô (`horizontal_line`, nhãn thực tế của parking_slot_yolo26n_best.pt) + bắt dính 4 góc `corner`.
      2) Vạch dọc (vách ngăn) cùng hàng sắp theo X: 2 vạch kề nhau có chiều dài & tâm Y khớp nhau tạo 1 ô đa giác chuẩn.
      3) Tương thích ngược với mẫu giả lập thanh ray ngang dài (wide rail > 25% khung hình).
      4) Mọi đa giác đều phải vượt qua kiểm định hình bình hành `_is_valid_k230_slot_quad` (không bao giờ tự bịa ô từ 1 điểm nhiễu!).
    """
    if not corners and not h_lines and not v_lines:
        return []
    # Nếu là dữ liệu giả lập thanh ngang dài xuyên cả dãy (w > 25% khung hình), dùng bộ dựng chuẩn giả lập
    if h_lines and any((h[2] - h[0]) > 0.25 * frame_w for h in h_lines):
        return _solve_primitives_fallback(corners, h_lines, v_lines, frame_w, frame_h)

    c_pts = [(0.5 * (c[0] + c[2]), 0.5 * (c[1] + c[3]), c[4] if len(c) > 4 else 0.85) for c in corners]

    def _snap_corner(px, py, max_r):
        bx, by, bd_sq = px, py, max_r * max_r
        for cx, cy, _ in c_pts:
            dx_c = cx - px
            dy_c = cy - py
            d_sq = dx_c * dx_c + dy_c * dy_c
            if d_sq < bd_sq:
                bx, by, bd_sq = cx, cy, d_sq
        return bx, by

    slots = []
    # Bước 1: Ghép cặp vạch ngang trên/dưới của cùng 1 ô (nhãn chuẩn dataset FPV: mỗi ô có 2 horizontal_line đầu & cuối)
    caps = []
    for h in h_lines:
        hw = h[2] - h[0]
        if 0.042 * frame_w <= hw <= 0.22 * frame_w:
            caps.append((0.5 * (h[0] + h[2]), 0.5 * (h[1] + h[3]), h[0], h[2], hw, h[4] if len(h) > 4 else 0.82))
    caps.sort(key=lambda q: q[1])
    used_cap = set()
    snap_r = max(8.0, 0.022 * frame_w)
    for i in range(len(caps)):
        if i in used_cap:
            continue
        ax, ay, ax1, ax2, aw, acf = caps[i]
        best_j, best_sc = -1, 1e9
        for j in range(i + 1, len(caps)):
            if j in used_cap:
                continue
            bx, by, bx1, bx2, bw_c, bcf = caps[j]
            dy = by - ay
            if dy < 0.115 * frame_h or dy > 0.46 * frame_h:
                continue
            if min(aw, bw_c) / max(1.0, max(aw, bw_c)) < 0.68:
                continue
            dx = abs(bx - ax)
            ref_w = max(aw, bw_c, 0.048 * frame_w)
            if dx <= 0.48 * ref_w and dx + 0.15 * dy < best_sc:
                best_sc = dx + 0.15 * dy
                best_j = j
        if best_j >= 0:
            bx, by, bx1, bx2, bw_c, bcf = caps[best_j]
            hw_top = max(0.5 * aw, 0.024 * frame_w)
            hw_bot = max(0.5 * bw_c, 0.024 * frame_w)
            raw_poly = [
                [ax - hw_top, ay],
                [ax + hw_top, ay],
                [bx + hw_bot, by],
                [bx - hw_bot, by],
            ]
            snapped_poly = [
                list(_snap_corner(raw_poly[0][0], raw_poly[0][1], snap_r)),
                list(_snap_corner(raw_poly[1][0], raw_poly[1][1], snap_r)),
                list(_snap_corner(raw_poly[2][0], raw_poly[2][1], snap_r)),
                list(_snap_corner(raw_poly[3][0], raw_poly[3][1], snap_r)),
            ]
            chosen_poly = snapped_poly if _is_valid_k230_slot_quad(snapped_poly, frame_w, frame_h) else (
                raw_poly if _is_valid_k230_slot_quad(raw_poly, frame_w, frame_h) else None
            )
            if chosen_poly is not None:
                used_cap.add(i)
                used_cap.add(best_j)
                cand = _make_slot(chosen_poly, min(acf, bcf))
                if not any(_bbox_iou(cand["bbox"], s["bbox"]) > 0.25 for s in slots):
                    slots.append(cand)

    # Bước 2: Ghép các cặp vạch dọc liền kề cùng hàng (bổ sung ô khi 1 trong 2 vạch ngang bị mờ/che)
    divs = []
    for v in v_lines:
        h = v[3] - v[1]
        if h < max(38.0, frame_h * 0.115) or h > frame_h * 0.48:
            continue
        divs.append((0.5 * (v[0] + v[2]), v[1], v[3], v[4] if len(v) > 4 else 0.8))
    rows = []
    for d in sorted(divs, key=lambda q: 0.5 * (q[1] + q[2])):
        yc = 0.5 * (d[1] + d[2])
        hh = d[2] - d[1]
        placed = False
        for r in rows:
            if abs(yc - r["yc"]) <= max(22.0, 0.42 * r["h"]):
                r["items"].append(d)
                n = len(r["items"])
                r["yc"] = (r["yc"] * (n - 1) + yc) / n
                r["h"] = max(r["h"], hh)
                placed = True
                break
        if not placed:
            rows.append({"yc": yc, "h": hh, "items": [d]})

    for r in rows:
        items = sorted(r["items"], key=lambda q: q[0])
        merged = []
        for it in items:
            if merged and (it[0] - merged[-1][0]) < 0.042 * frame_w:
                if it[3] > merged[-1][3]:
                    merged[-1] = it
                continue
            merged.append(it)
        items = merged
        if len(items) < 2:
            continue
        gaps = [items[i + 1][0] - items[i][0] for i in range(len(items) - 1)]
        good = [g for g in gaps if 0.048 * frame_w <= g <= 0.22 * frame_w]
        if not good:
            continue
        pitch = _median(good)
        for i in range(len(items) - 1):
            a, b = items[i], items[i + 1]
            ha = a[2] - a[1]
            hb = b[2] - b[1]
            if min(ha, hb) / max(1.0, max(ha, hb)) < 0.70:
                continue
            if abs(0.5 * (a[1] + a[2]) - 0.5 * (b[1] + b[2])) > 0.26 * max(ha, hb):
                continue
            g = gaps[i]
            conf = min(a[3], b[3])
            cands_v = []
            if 0.72 * pitch <= g <= 1.38 * pitch:
                raw_q = [[a[0], a[1]], [b[0], b[1]], [b[0], b[2]], [a[0], a[2]]]
                snap_q = [
                    list(_snap_corner(a[0], a[1], snap_r)),
                    list(_snap_corner(b[0], b[1], snap_r)),
                    list(_snap_corner(b[0], b[2], snap_r)),
                    list(_snap_corner(a[0], a[2], snap_r)),
                ]
                use_q = snap_q if _is_valid_k230_slot_quad(snap_q, frame_w, frame_h) else (
                    raw_q if _is_valid_k230_slot_quad(raw_q, frame_w, frame_h) else None
                )
                if use_q is not None:
                    cands_v.append(_make_slot(use_q, conf))
            elif 1.75 * pitch <= g <= 2.30 * pitch and len(items) >= 3:
                mx = 0.5 * (a[0] + b[0])
                mt = 0.5 * (a[1] + b[1])
                mb = 0.5 * (a[2] + b[2])
                q_left = [[a[0], a[1]], [mx, mt], [mx, mb], [a[0], a[2]]]
                q_right = [[mx, mt], [b[0], b[1]], [b[0], b[2]], [mx, mb]]
                if _is_valid_k230_slot_quad(q_left, frame_w, frame_h):
                    cands_v.append(_make_slot(q_left, conf * 0.9))
                if _is_valid_k230_slot_quad(q_right, frame_w, frame_h):
                    cands_v.append(_make_slot(q_right, conf * 0.9))
            for cv_s in cands_v:
                cx_v = 0.5 * (cv_s["bbox"][0] + cv_s["bbox"][2])
                cy_v = 0.5 * (cv_s["bbox"][1] + cv_s["bbox"][3])
                if not any(_bbox_iou(cv_s["bbox"], s["bbox"]) > 0.20 or _point_in_polygon(cx_v, cy_v, s["polygon"]) for s in slots):
                    slots.append(cv_s)

    slots.sort(key=lambda s: (round(0.5 * (s["bbox"][1] + s["bbox"][3]) / 70.0), s["bbox"][0]))
    slots = slots[:24]
    for i, s in enumerate(slots):
        s["slot_index"] = i + 1
        s["slot_id"] = "P-%02d" % (i + 1)
    return slots


def _solve_primitives_fallback(corners, h_lines, v_lines, frame_w=640, frame_h=360):
    """
    Ghép các điểm góc (corner), vạch ngang (horizontal_line), vạch dọc (vertical_line)
    từ `slot_3class_yolo_k230.kmodel` thành danh sách đa giác ô đỗ chuẩn hóa.
    """
    if not corners and not h_lines and not v_lines:
        return []

    # Sắp xếp các vạch dọc theo trục X để định hình các vách ngăn ô đỗ
    pts = []
    for c in corners:
        cx = 0.5 * (c[0] + c[2])
        cy = 0.5 * (c[1] + c[3])
        pts.append((cx, cy, c[4] if len(c) > 4 else 0.85))
    for v in v_lines:
        vx = 0.5 * (v[0] + v[2])
        vy = 0.5 * (v[1] + v[3])
        pts.append((vx, vy, v[4] if len(v) > 4 else 0.82))

    pts.sort(key=lambda p: (round(p[1] / 90.0), p[0]))
    slots = []
    slot_w = max(46.0, frame_w * 0.085)
    slot_h = max(72.0, frame_h * 0.22)

    used_x = []
    for (px, py, conf) in pts:
        if any(abs(px - ux) < slot_w * 1.02 and abs(py - uy) < slot_h * 0.90 for (ux, uy) in used_x):
            continue
        x1 = max(8.0, min(frame_w - slot_w - 8.0, px - slot_w * 0.5))
        y1 = max(12.0, min(frame_h - slot_h - 12.0, py - slot_h * 0.5))
        x2 = x1 + slot_w
        y2 = y1 + slot_h
        skew = 8.0
        cand_bbox = [round(x1 - skew, 1), round(y1, 1), round(x2 + skew, 1), round(y2, 1)]
        if any(_bbox_iou(cand_bbox, prev["bbox"]) > 0.02 for prev in slots):
            continue
        used_x.append((px, py))
        poly = [
            [round(x1 + skew, 1), round(y1, 1)],
            [round(x2 + skew, 1), round(y1, 1)],
            [round(x2 - skew, 1), round(y2, 1)],
            [round(x1 - skew, 1), round(y2, 1)],
        ]
        idx = len(slots) + 1
        slots.append({
            "slot_index": idx,
            "slot_id": f"P-{idx:02d}",
            "confidence": round(float(conf), 3),
            "bbox": cand_bbox,
            "polygon": poly,
            "occupancy": "free",
            "candidate_vehicle_ids": [],
            "association_ambiguous": False,
        })
        if len(slots) >= 16:
            break
    return slots


def evaluate_occupancy_on_k230(cached_slots, vehicles, state_store=None):
    """
    Đối chiếu danh sách hộp xe (`vehicles`) từ `car_yolo_k230.kmodel` với lưới ô đỗ trong RAM.
    Xe thuộc ô khi: tâm xe nằm trong đa giác ô, HOẶC giao(xe, ô)/min(diện tích) >= 0.30.
    `state_store` (dict) bật trễ chống nhấp nháy: đổi sang `occupied` sau 2 khung liên tiếp có xe,
    đổi về `free` sau 4 khung liên tiếp không có xe.
    """
    updated_slots = []
    occupied_count = 0
    free_count = 0
    overlaps_count = 0
    ambiguous_count = 0

    for s in cached_slots:
        s_copy = dict(s)
        s_bbox = s_copy["bbox"]
        s_poly = s_copy["polygon"]
        s_area = max(1.0, (s_bbox[2] - s_bbox[0]) * (s_bbox[3] - s_bbox[1]))
        matched_vids = []

        for v in vehicles:
            v_bbox = v["bbox"]
            vid = v["vehicle_id"]
            v_area = max(1.0, (v_bbox[2] - v_bbox[0]) * (v_bbox[3] - v_bbox[1]))
            ix = max(0.0, min(s_bbox[2], v_bbox[2]) - max(s_bbox[0], v_bbox[0]))
            iy = max(0.0, min(s_bbox[3], v_bbox[3]) - max(s_bbox[1], v_bbox[1]))
            ov_min = (ix * iy) / min(s_area, v_area)
            cx = 0.5 * (v_bbox[0] + v_bbox[2])
            cy = 0.5 * (v_bbox[1] + v_bbox[3])
            in_poly = _point_in_polygon(cx, cy, s_poly)
            if in_poly or ov_min >= 0.30:
                matched_vids.append(vid)
                overlaps_count += 1

        s_copy["candidate_vehicle_ids"] = matched_vids
        s_copy["association_ambiguous"] = len(matched_vids) > 1
        if len(matched_vids) > 1:
            ambiguous_count += 1
        raw_occ = len(matched_vids) >= 1
        if state_store is not None:
            key = s_copy.get("slot_id") or str(s_copy.get("slot_index"))
            st = state_store.get(key)
            if st is None:
                st = {"occ": raw_occ, "streak": 0}
                state_store[key] = st
            if raw_occ != st["occ"]:
                st["streak"] += 1
                if st["streak"] >= (2 if raw_occ else 4):
                    st["occ"] = raw_occ
                    st["streak"] = 0
            else:
                st["streak"] = 0
            raw_occ = st["occ"]
        if raw_occ:
            s_copy["occupancy"] = "occupied"
            occupied_count += 1
        else:
            s_copy["occupancy"] = "free"
            free_count += 1
        updated_slots.append(s_copy)

    counts = {
        "visible_slots": len(updated_slots),
        "vehicles": len(vehicles),
        "occupied_confirmed": occupied_count,
        "free_confirmed": free_count,
        "candidate_slot_car_overlaps": overlaps_count,
        "ambiguous_associations": ambiguous_count,
    }
    return updated_slots, counts


def _k230_slot_prefix(sid):
    s = str(sid or "").strip()
    if not s:
        return ""
    for sep in ("-", "_", ":"):
        pos = s.find(sep)
        if pos > 0:
            return s[:pos].strip()
    return s


def _k230_median(vals):
    if not vals:
        return 0.0
    s = sorted(vals)
    n = len(s)
    m = n // 2
    if n % 2 == 1:
        return float(s[m])
    return 0.5 * (float(s[m - 1]) + float(s[m]))


class K230PatrolLapAccumulator:
    """Bo suy luan Bayesian + Constellation toan bai MicroPython-safe cho moi vong tuan tra UAV."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.lap_number = getattr(self, "lap_number", 0) + 1
        self.frames_scanned = 0
        self.valid_frames = 0
        self.world_cam_x = 0.0
        self.world_cam_y = 0.0
        self.prev_anchors = []
        self.last_scan_vehicles = 0
        self.last_scan_slots = 0
        self.last_scan_occupied = 0
        self.last_scan_free = 0
        self.slot_registry = []
        self.vehicle_registry = []

    def _estimate_constellation_step(self, cur_anchors):
        prev_a = self.prev_anchors
        if len(prev_a) < 2 or len(cur_anchors) < 2:
            return 0.0, 0.0
        cands = []
        for p in prev_a:
            px, py, pp = p[0], p[1], p[2]
            for q in cur_anchors:
                qx, qy, qp = q[0], q[1], q[2]
                if pp and qp and pp != qp:
                    continue
                dx = qx - px
                dy = qy - py
                if dx > 125.0 or dx < -125.0 or dy > 125.0 or dy < -125.0:
                    continue
                if (dx * dx + dy * dy) > (135.0 * 135.0):
                    continue
                cands.append((dx, dy))
        if not cands:
            return 0.0, 0.0
        tol_sq = 18.0 * 18.0
        n_min = len(prev_a) if len(prev_a) < len(cur_anchors) else len(cur_anchors)
        req_in = int((0.45 * n_min) + 0.9999)
        if req_in < 2:
            req_in = 2

        def _consensus(vx, vy):
            pairs = []
            for pi in range(len(prev_a)):
                p = prev_a[pi]
                for qi in range(len(cur_anchors)):
                    q = cur_anchors[qi]
                    if p[2] and q[2] and p[2] != q[2]:
                        continue
                    dxv = q[0] - p[0]
                    dyv = q[1] - p[1]
                    ex = dxv - vx
                    ey = dyv - vy
                    esq = ex * ex + ey * ey
                    if esq <= tol_sq:
                        pairs.append((esq, pi, qi, dxv, dyv))
            pairs.sort(key=lambda item: item[0])
            up = set()
            uq = set()
            dxs = []
            dys = []
            esum = 0.0
            for item in pairs:
                pi = item[1]
                qi = item[2]
                if pi in up or qi in uq:
                    continue
                up.add(pi)
                uq.add(qi)
                dxs.append(item[3])
                dys.append(item[4])
                esum += item[0]
            return len(dxs), esum, dxs, dys

        sampled = []
        for vx, vy in cands:
            dup = False
            for sx, sy in sampled:
                if abs(vx - sx) < 6.0 and abs(vy - sy) < 6.0:
                    dup = True
                    break
            if not dup:
                sampled.append((vx, vy))
            if len(sampled) >= 48:
                break

        best_cnt = 0
        best_err = 1e18
        best_dxs = []
        best_dys = []
        for vx, vy in sampled:
            cnt, esum, dxs, dys = _consensus(vx, vy)
            if cnt > best_cnt or (cnt == best_cnt and esum < best_err):
                best_cnt = cnt
                best_err = esum
                best_dxs = dxs
                best_dys = dys

        if best_cnt < req_in or not best_dxs:
            return 0.0, 0.0
        mdx = _k230_median(best_dxs)
        mdy = _k230_median(best_dys)
        if (mdx * mdx + mdy * mdy) < 100.0:
            return 0.0, 0.0
        zcnt, _, _, _ = _consensus(0.0, 0.0)
        if zcnt >= best_cnt - 1:
            return 0.0, 0.0
        return mdx, mdy

    def update(self, vehicles, slots, scene_ok=True):
        self.frames_scanned += 1
        v_list = vehicles or []
        s_list = slots or []
        if not scene_ok:
            self.prev_anchors = []
            self.last_scan_vehicles = 0
            self.last_scan_slots = 0
            self.last_scan_occupied = 0
            self.last_scan_free = 0
            return
        cur_occ = 0
        for s in s_list:
            if s.get("occupancy") == "occupied" or s.get("candidate_vehicle_ids"):
                cur_occ += 1
        self.last_scan_vehicles = len(v_list)
        self.last_scan_slots = len(s_list)
        self.last_scan_occupied = cur_occ
        self.last_scan_free = max(0, len(s_list) - cur_occ)
        self.valid_frames += 1
        fidx = self.valid_frames

        cur_slots = []
        cur_anchors = []
        for s in s_list:
            pts = s.get("polygon") or s.get("polygon_xy") or s.get("corners") or []
            if not pts:
                continue
            sx_sum = 0.0
            sy_sum = 0.0
            cnt_p = 0
            for p in pts:
                if len(p) >= 2:
                    sx_sum += float(p[0])
                    sy_sum += float(p[1])
                    cnt_p += 1
            if cnt_p == 0:
                continue
            cx = sx_sum / float(cnt_p)
            cy = sy_sum / float(cnt_p)
            sid = str(s.get("slot_id") or "")
            cur_anchors.append((cx, cy, _k230_slot_prefix(sid)))
            cur_slots.append((s, cx, cy, sid))

        cur_vehs = []
        for v in v_list:
            bx = v.get("bbox") or v.get("bbox_xyxy") or []
            if len(bx) < 4:
                continue
            vx = 0.5 * (float(bx[0]) + float(bx[2]))
            vy = 0.5 * (float(bx[1]) + float(bx[3]))
            cur_vehs.append((v, vx, vy))

        sdx, sdy = self._estimate_constellation_step(cur_anchors)
        self.world_cam_x += sdx
        self.world_cam_y += sdy
        self.prev_anchors = cur_anchors

        slot_items = []
        for s, cx, cy, sid in cur_slots:
            slot_items.append((s, cx - self.world_cam_x, cy - self.world_cam_y, sid))

        veh_items = []
        for v, vx, vy in cur_vehs:
            veh_items.append((v, vx - self.world_cam_x, vy - self.world_cam_y))

        # 1-to-1 matching + Bayesian occupancy log-odds for slots
        thr_s = 52.0
        same_s = 42.0
        spairs = []
        for di in range(len(slot_items)):
            _, wx, wy, sid = slot_items[di]
            for ri in range(len(self.slot_registry)):
                rec = self.slot_registry[ri]
                d = math.sqrt((wx - rec["cx"]) * (wx - rec["cx"]) + (wy - rec["cy"]) * (wy - rec["cy"]))
                if sid and rec["slot_id"] == sid and d < same_s:
                    spairs.append((d * 0.7, di, ri))
                elif d < thr_s:
                    spairs.append((d, di, ri))
        spairs.sort(key=lambda x: x[0])
        u_sd = set()
        u_sr = set()
        for item_p in spairs:
            di = item_p[1]
            ri = item_p[2]
            if di in u_sd or ri in u_sr:
                continue
            u_sd.add(di)
            u_sr.add(ri)
            s, wx, wy, _ = slot_items[di]
            rec = self.slot_registry[ri]
            is_occ = bool(s.get("occupancy") == "occupied" or s.get("candidate_vehicle_ids"))
            conf_s = float(s.get("confidence") or 0.90)
            if conf_s < 0.55:
                conf_s = 0.55
            elif conf_s > 0.98:
                conf_s = 0.98
            w_ev = 0.65 + 1.15 * (conf_s - 0.50)
            has_lnk = bool(s.get("candidate_vehicle_ids") or s.get("vehicle_matches"))
            if fidx - rec["last_frame"] >= 6:
                rec["occ_log_odds"] *= 0.55
            if is_occ:
                rec["occ_log_odds"] += w_ev + (0.35 if has_lnk else 0.0)
                if rec["occ_log_odds"] > 6.0:
                    rec["occ_log_odds"] = 6.0
            else:
                rec["occ_log_odds"] -= w_ev
                if rec["occ_log_odds"] < -6.0:
                    rec["occ_log_odds"] = -6.0
            n = rec["seen"] + 1
            rec["seen"] = n
            rec["occ_votes"] += 1 if is_occ else 0
            rec["free_votes"] += 0 if is_occ else 1
            alpha = 1.0 / float(n if n < 12 else 12)
            if alpha < 0.08:
                alpha = 0.08
            rec["cx"] = rec["cx"] * (1.0 - alpha) + wx * alpha
            rec["cy"] = rec["cy"] * (1.0 - alpha) + wy * alpha
            rec["last_frame"] = fidx
            if len(rec["seen_frames"]) < 512:
                rec["seen_frames"].add(fidx)
            if conf_s > rec["max_conf"]:
                rec["max_conf"] = conf_s
            if n == 2 and rec["initial_occ"] is None:
                rec["initial_occ"] = rec["occ_log_odds"] > 0.08

        for di in range(len(slot_items)):
            if di in u_sd:
                continue
            s, wx, wy, sid = slot_items[di]
            is_occ = bool(s.get("occupancy") == "occupied" or s.get("candidate_vehicle_ids"))
            conf_s = float(s.get("confidence") or 0.90)
            if conf_s < 0.55:
                conf_s = 0.55
            elif conf_s > 0.98:
                conf_s = 0.98
            w_ev = 0.65 + 1.15 * (conf_s - 0.50)
            has_lnk = bool(s.get("candidate_vehicle_ids") or s.get("vehicle_matches"))
            self.slot_registry.append({
                "cx": wx,
                "cy": wy,
                "seen": 1,
                "occ_votes": 1 if is_occ else 0,
                "free_votes": 0 if is_occ else 1,
                "occ_log_odds": (w_ev + (0.35 if has_lnk else 0.0)) if is_occ else -w_ev,
                "initial_occ": None,
                "max_conf": conf_s,
                "slot_id": sid,
                "last_frame": fidx,
                "seen_frames": set([fidx]),
            })

        cur_v_linked = set()
        link_thr_sq = 48.0 * 48.0
        for vi in range(len(veh_items)):
            _, wx, wy = veh_items[vi]
            for _, sxw, syw, _ in slot_items:
                dx = wx - sxw
                dy = wy - syw
                if (dx * dx + dy * dy) <= link_thr_sq:
                    cur_v_linked.add(vi)
                    break

        thr_v = 48.0
        vpairs = []
        for di in range(len(veh_items)):
            _, wx, wy = veh_items[di]
            for ri in range(len(self.vehicle_registry)):
                rec = self.vehicle_registry[ri]
                d_mean = math.sqrt((wx - rec["cx"]) * (wx - rec["cx"]) + (wy - rec["cy"]) * (wy - rec["cy"]))
                d_last = math.sqrt((wx - rec["last_wx"]) * (wx - rec["last_wx"]) + (wy - rec["last_wy"]) * (wy - rec["last_wy"]))
                d = d_last if d_last < d_mean else d_mean
                if d < thr_v:
                    vpairs.append((d, di, ri))
        vpairs.sort(key=lambda x: x[0])
        u_vd = set()
        u_vr = set()
        for item_p in vpairs:
            di = item_p[1]
            ri = item_p[2]
            if di in u_vd or ri in u_vr:
                continue
            u_vd.add(di)
            u_vr.add(ri)
            v, wx, wy = veh_items[di]
            rec = self.vehicle_registry[ri]
            conf_v = float(v.get("confidence") or 0.85)
            n = rec["seen"] + 1
            rec["seen"] = n
            alpha = 1.0 / float(n if n < 12 else 12)
            if alpha < 0.08:
                alpha = 0.08
            rec["cx"] = rec["cx"] * (1.0 - alpha) + wx * alpha
            rec["cy"] = rec["cy"] * (1.0 - alpha) + wy * alpha
            rec["last_wx"] = wx
            rec["last_wy"] = wy
            if di in cur_v_linked:
                rec["linked_slot_hits"] += 1
            if len(rec["seen_frames"]) < 512:
                rec["seen_frames"].add(fidx)
            if conf_v > rec["max_conf"]:
                rec["max_conf"] = conf_v

        for di in range(len(veh_items)):
            if di in u_vd:
                continue
            v, wx, wy = veh_items[di]
            conf_v = float(v.get("confidence") or 0.85)
            self.vehicle_registry.append({
                "cx": wx,
                "cy": wy,
                "first_wx": wx,
                "first_wy": wy,
                "last_wx": wx,
                "last_wy": wy,
                "seen": 1,
                "max_conf": conf_v,
                "linked_slot_hits": 1 if di in cur_v_linked else 0,
                "seen_frames": set([fidx]),
            })

    def build_summary(self, lap_complete=False, trigger_reason="k230_patrol_lap"):
        min_seen = 2 if self.valid_frames >= 3 else 1
        conf_slots = [r for r in self.slot_registry if r["seen"] >= min_seen]
        noise_rej = len(self.slot_registry) - len(conf_slots)
        if not conf_slots and self.slot_registry and self.valid_frames < 3:
            conf_slots = list(self.slot_registry)
            noise_rej = 0

        conf_slots_sorted = sorted(conf_slots, key=lambda r: (r["seen"], r["max_conf"]), reverse=True)
        merged_slots = []
        dup_merged = 0
        merge_s_sq = 48.0 * 48.0
        for rec in conf_slots_sorted:
            merged = False
            for m in merged_slots:
                if not m["seen_frames"].isdisjoint(rec["seen_frames"]):
                    continue
                dx = rec["cx"] - m["cx"]
                dy = rec["cy"] - m["cy"]
                if (dx * dx + dy * dy) < merge_s_sq:
                    tw = float(m["seen"] + rec["seen"])
                    m["cx"] = (m["cx"] * m["seen"] + rec["cx"] * rec["seen"]) / (tw if tw > 1.0 else 1.0)
                    m["cy"] = (m["cy"] * m["seen"] + rec["cy"] * rec["seen"]) / (tw if tw > 1.0 else 1.0)
                    m["seen"] += rec["seen"]
                    m["seen_frames"].update(rec["seen_frames"])
                    if rec["last_frame"] > m["last_frame"]:
                        m["occ_log_odds"] = rec["occ_log_odds"] + 0.35 * m["occ_log_odds"]
                        m["last_frame"] = rec["last_frame"]
                    else:
                        m["occ_log_odds"] = m["occ_log_odds"] + 0.35 * rec["occ_log_odds"]
                    dup_merged += 1
                    merged = True
                    break
            if not merged:
                merged_slots.append({
                    "cx": rec["cx"],
                    "cy": rec["cy"],
                    "seen": rec["seen"],
                    "occ_log_odds": rec["occ_log_odds"],
                    "initial_occ": rec.get("initial_occ"),
                    "last_frame": rec["last_frame"],
                    "max_conf": rec["max_conf"],
                    "seen_frames": set(rec["seen_frames"]),
                })

        conf_vehs = [r for r in self.vehicle_registry if r["seen"] >= min_seen]
        noise_rej += len(self.vehicle_registry) - len(conf_vehs)
        if not conf_vehs and self.vehicle_registry and self.valid_frames < 3:
            conf_vehs = list(self.vehicle_registry)

        stat_vehs = []
        trans_filt = 0
        move_sq = 110.0 * 110.0
        for r in conf_vehs:
            dx = r["last_wx"] - r["first_wx"]
            dy = r["last_wy"] - r["first_wy"]
            if r["linked_slot_hits"] == 0 and (dx * dx + dy * dy) > move_sq:
                trans_filt += 1
                continue
            stat_vehs.append(r)

        stat_sorted = sorted(stat_vehs, key=lambda r: (r["seen"], r["max_conf"]), reverse=True)
        merged_vehs = []
        merge_v_sq = 44.0 * 44.0
        for rec in stat_sorted:
            merged = False
            for m in merged_vehs:
                if not m["seen_frames"].isdisjoint(rec["seen_frames"]):
                    continue
                dx = rec["cx"] - m["cx"]
                dy = rec["cy"] - m["cy"]
                if (dx * dx + dy * dy) < merge_v_sq:
                    tw = float(m["seen"] + rec["seen"])
                    m["cx"] = (m["cx"] * m["seen"] + rec["cx"] * rec["seen"]) / (tw if tw > 1.0 else 1.0)
                    m["cy"] = (m["cy"] * m["seen"] + rec["cy"] * rec["seen"]) / (tw if tw > 1.0 else 1.0)
                    m["seen"] += rec["seen"]
                    m["seen_frames"].update(rec["seen_frames"])
                    dup_merged += 1
                    merged = True
                    break
            if not merged:
                merged_vehs.append({
                    "cx": rec["cx"],
                    "cy": rec["cy"],
                    "seen": rec["seen"],
                    "max_conf": rec["max_conf"],
                    "seen_frames": set(rec["seen_frames"]),
                })

        unslotted = 0
        match_sq = 48.0 * 48.0
        for vr in merged_vehs:
            best_s = None
            best_dsq = match_sq
            for sr in merged_slots:
                dx = vr["cx"] - sr["cx"]
                dy = vr["cy"] - sr["cy"]
                dsq = dx * dx + dy * dy
                if dsq < best_dsq:
                    best_dsq = dsq
                    best_s = sr
            if best_s is not None:
                if best_s["occ_log_odds"] > -1.0 and best_s["occ_log_odds"] <= 0.12 and vr["seen"] >= min_seen and vr["max_conf"] >= 0.65:
                    best_s["occ_log_odds"] += 0.9
            else:
                unslotted += 1

        occ_cnt = 0
        rev_changes = 0
        for sr in merged_slots:
            is_occ_f = sr["occ_log_odds"] > 0.08
            if is_occ_f:
                occ_cnt += 1
            if sr.get("initial_occ") is not None and is_occ_f != bool(sr["initial_occ"]):
                rev_changes += 1

        tot_s = len(merged_slots)
        free_cnt = max(0, tot_s - occ_cnt)
        tot_v = occ_cnt + unslotted
        return {
            "lap_complete": bool(lap_complete),
            "trigger_reason": trigger_reason,
            "lap_number": self.lap_number,
            "frames_scanned": self.frames_scanned,
            "valid_frames": self.valid_frames,
            "total_vehicles": tot_v,
            "total_slots": tot_s,
            "occupied_slots": occ_cnt,
            "free_slots": free_cnt,
            "aggregation_method": "spatiotemporal_bayesian_constellation_v2",
            "reasoning": {
                "coord_frame": "world_px",
                "duplicates_merged": dup_merged,
                "noise_rejected": noise_rej,
                "transient_filtered": trans_filt,
                "revisit_state_changes": rev_changes,
                "unslotted_vehicles": unslotted,
            },
            "last_scan": {
                "vehicles": self.last_scan_vehicles,
                "total_slots": self.last_scan_slots,
                "occupied_slots": self.last_scan_occupied,
                "free_slots": self.last_scan_free,
            },
        }


def e01_crc16_ccitt(data):
    """CRC-16/CCITT-FALSE (init=0xFFFF, poly=0x1021) tuong thich 100% ESP32 & Server Python."""
    crc = 0xFFFF
    for b in data:
        crc ^= (b & 0xFF) << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def _e01_clamp_int(val, hi):
    try:
        iv = int(round(float(val)))
        if iv < 0:
            return 0
        if iv > hi:
            return hi
        return iv
    except Exception:
        return 0


def pack_e01_rf_packet(
    msg_type,
    lap_number,
    frames_scanned,
    total_vehicles,
    total_slots,
    occupied_slots,
    free_slots,
    last_scan_vehicles=0,
    last_scan_free=0,
    duration_sec=0.0,
    seq=0,
):
    """Dong goi 18-byte Binary co dinh + CRC16 phat qua E01-2G4M27SX (giai ma boi ESP32 RX)."""
    try:
        import ustruct as _st  # type: ignore
    except ImportError:
        import struct as _st
    dur_ds = _e01_clamp_int(float(duration_sec or 0.0) * 10.0, 65535)
    body = _st.pack(
        "<BBBBHBBBBBBHH",
        0xAA,
        0x55,
        _e01_clamp_int(msg_type, 255),
        _e01_clamp_int(lap_number, 255),
        _e01_clamp_int(frames_scanned, 65535),
        _e01_clamp_int(total_vehicles, 255),
        _e01_clamp_int(total_slots, 255),
        _e01_clamp_int(occupied_slots, 255),
        _e01_clamp_int(free_slots, 255),
        _e01_clamp_int(last_scan_vehicles, 255),
        _e01_clamp_int(last_scan_free, 255),
        dur_ds,
        _e01_clamp_int(seq, 65535),
    )
    crc = e01_crc16_ccitt(body)
    return body + _st.pack("<H", crc)


def unpack_e01_rf_packet(raw):
    """Giai ma goi 18-byte E01 va kiem tra Sync (0xAA 0x55) + CRC16."""
    if raw is None or len(raw) != 18:
        return None
    if raw[0] != 0xAA or raw[1] != 0x55:
        return None
    try:
        import ustruct as _st  # type: ignore
    except ImportError:
        import struct as _st
    rx_crc = _st.unpack("<H", raw[16:18])[0]
    if e01_crc16_ccitt(raw[:16]) != rx_crc:
        return None
    vals = _st.unpack("<BBBBHBBBBBBHH", raw[:16])
    return {
        "msg_type": int(vals[2]),
        "lap_number": int(vals[3]),
        "frames_scanned": int(vals[4]),
        "total_vehicles": int(vals[5]),
        "total_slots": int(vals[6]),
        "occupied_slots": int(vals[7]),
        "free_slots": int(vals[8]),
        "last_scan_vehicles": int(vals[9]),
        "last_scan_free": int(vals[10]),
        "duration_sec": round(float(vals[11]) / 10.0, 1),
        "seq": int(vals[12]),
    }


class K230E01Transmitter:
    """Driver MicroPython nhe phat 18B Binary + CRC16 qua E01-2G4M27SX (SPI) hoac UART."""

    def __init__(self):
        self.ready = False
        self.transport = RF_E01_TRANSPORT
        self.seq = 0
        self.sent_packets = 0
        self.spi = None
        self.soft_spi = False
        self.csn = None
        self.ce = None
        self.pin_sck = None
        self.pin_mosi = None
        self.pin_miso = None
        self.uart = None
        self._logged_first_tx = False
        if RF_E01_ENABLED and K230_HARDWARE:
            self._init_hw()

    def _sleep_us(self, us):
        if hasattr(time, "sleep_us"):
            time.sleep_us(us)
        else:
            time.sleep(float(us) / 1000000.0)

    def _xfer(self, tx_bytes):
        if not self.soft_spi and self.spi is not None:
            rx = bytearray(len(tx_bytes))
            self.spi.write_readinto(tx_bytes, rx)
            return rx
        rx = bytearray(len(tx_bytes))
        for i, b in enumerate(tx_bytes):
            in_b = 0
            for bit in range(7, -1, -1):
                self.pin_mosi.value((b >> bit) & 1)
                self._sleep_us(1)
                self.pin_sck.value(1)
                self._sleep_us(1)
                in_b = (in_b << 1) | (self.pin_miso.value() & 1)
                self.pin_sck.value(0)
            rx[i] = in_b
        return rx

    def _reg_write(self, reg, val):
        self.csn.value(0)
        if isinstance(val, (bytes, bytearray)):
            self._xfer(bytes([0x20 | (reg & 0x1F)]) + val)
        else:
            self._xfer(bytes([0x20 | (reg & 0x1F), int(val) & 0xFF]))
        self.csn.value(1)

    def _reg_read(self, reg):
        self.csn.value(0)
        rx = self._xfer(bytes([reg & 0x1F, 0xFF]))
        self.csn.value(1)
        return rx[1]

    def _cmd(self, opcode, data=None):
        self.csn.value(0)
        buf = bytes([opcode]) if data is None else (bytes([opcode]) + data)
        rx = self._xfer(buf)
        self.csn.value(1)
        return rx

    def _init_hw(self):
        try:
            from machine import FPIOA, Pin  # type: ignore
            fp = FPIOA()
            if self.transport == "uart":
                from machine import UART  # type: ignore
                self.uart = UART(RF_E01_UART_ID, baudrate=RF_E01_UART_BAUD)
                self.ready = True
                print("[K230-E01] UART Binary+CRC16 mode READY (UART%d @ %d)" % (RF_E01_UART_ID, RF_E01_UART_BAUD))
                return

            fp.set_function(RF_E01_PIN_CE, getattr(fp, "GPIO%d" % RF_E01_PIN_CE))
            fp.set_function(RF_E01_PIN_CSN, getattr(fp, "GPIO%d" % RF_E01_PIN_CSN))
            self.ce = Pin(RF_E01_PIN_CE, Pin.OUT, value=0)
            self.csn = Pin(RF_E01_PIN_CSN, Pin.OUT, value=1)

            if not RF_E01_USE_SOFT_SPI:
                try:
                    from machine import SPI  # type: ignore
                    self.spi = SPI(RF_E01_SPI_ID, baudrate=2000000, polarity=0, phase=0, bits=8)
                except Exception:
                    self.spi = None
            if self.spi is None:
                fp.set_function(RF_E01_PIN_SCK, getattr(fp, "GPIO%d" % RF_E01_PIN_SCK))
                fp.set_function(RF_E01_PIN_MOSI, getattr(fp, "GPIO%d" % RF_E01_PIN_MOSI))
                fp.set_function(RF_E01_PIN_MISO, getattr(fp, "GPIO%d" % RF_E01_PIN_MISO))
                self.pin_sck = Pin(RF_E01_PIN_SCK, Pin.OUT, value=0)
                self.pin_mosi = Pin(RF_E01_PIN_MOSI, Pin.OUT, value=0)
                self.pin_miso = Pin(RF_E01_PIN_MISO, Pin.IN)
                self.soft_spi = True

            self._reg_write(0x00, 0x0E)  # CONFIG: PWR_UP=1, EN_CRC=1, CRCO=1 (16-bit), PTX
            self._sleep_us(5000)
            self._reg_write(0x01, 0x3F)  # EN_AA: Auto-ACK all pipes (match RF24)
            self._reg_write(0x02, 0x01)  # EN_RXADDR: Pipe 0 enabled
            self._reg_write(0x03, 0x03)  # SETUP_AW: 5-byte addr
            self._reg_write(0x04, 0x5F)  # SETUP_RETR: 1500us delay, 15 retries
            self._reg_write(0x05, int(RF_E01_CHANNEL) & 0x7F)
            pa_bits = (int(RF_E01_PA_LEVEL) & 0x03) << 1
            self._reg_write(0x06, 0x21 | pa_bits)  # 250kbps + PA level + LNA_HCURR=1
            self._reg_write(0x10, RF_E01_PIPE_ADDR[:5])  # TX_ADDR
            self._reg_write(0x0A, RF_E01_PIPE_ADDR[:5])  # RX_ADDR_P0
            self._reg_write(0x11, 18)    # RX_PW_P0 = 18 bytes
            self._reg_write(0x1C, 0x00)  # DYNPD off (fixed 18B)
            self._reg_write(0x1D, 0x00)  # FEATURE off
            self._reg_write(0x07, 0x70)  # Clear IRQ flags
            self._cmd(0xE1)              # FLUSH_TX
            chk_ch = self._reg_read(0x05)
            self.ready = (chk_ch == (int(RF_E01_CHANNEL) & 0x7F))
            _k230_boot_log("[K230-E01] SPI E01-2G4M27SX %s (CH=%d, PA=%d, SoftSPI=%s)" % ("READY" if self.ready else "ERR", chk_ch, int(RF_E01_PA_LEVEL) & 0x03, self.soft_spi))
        except Exception as exc_rf:
            _k230_boot_log("[K230-E01] Chua khoi tao duoc E01: %s" % exc_rf)
            self.ready = False

    def send_packet_bytes(self, pkt_bytes):
        if not self.ready:
            return False
        if self.uart is not None:
            try:
                self.uart.write(pkt_bytes)
                self.sent_packets += 1
                return True
            except Exception:
                return False
        try:
            self._reg_write(0x07, 0x70)
            self._cmd(0xE1)
            self._cmd(0xA0, pkt_bytes[:18])  # W_TX_PAYLOAD
            # Hold CE=1 until TX_DS/MAX_RT completes (E01-2G4M27SX PA/LNA requires CE active during TX)
            self.ce.value(1)
            ok = False
            try:
                for _ in range(60):
                    st = self._reg_read(0x07)
                    if st & 0x20:  # TX_DS
                        ok = True
                        break
                    if st & 0x10:  # MAX_RT
                        self._cmd(0xE1)
                        break
                    self._sleep_us(1000)
            finally:
                self.ce.value(0)
            self._reg_write(0x07, 0x70)
            if ok:
                self.sent_packets += 1
            if not self._logged_first_tx:
                self._logged_first_tx = True
                _k230_boot_log("[K230-E01] First 18B TX %s" % ("OK (ACK)" if ok else "MAX_RT/NO_ACK"))
            return ok
        except Exception:
            return False

    def _pack_from_summary(self, msg_type, summary, duration_sec=0.0):
        self.seq = (self.seq + 1) & 0xFFFF
        ls = summary.get("last_scan") or {}
        return pack_e01_rf_packet(
            msg_type=msg_type,
            lap_number=summary.get("lap_number", 1),
            frames_scanned=summary.get("frames_scanned", 0),
            total_vehicles=summary.get("total_vehicles", 0),
            total_slots=summary.get("total_slots", 0),
            occupied_slots=summary.get("occupied_slots", 0),
            free_slots=summary.get("free_slots", 0),
            last_scan_vehicles=ls.get("vehicles", 0),
            last_scan_free=ls.get("free_slots", 0),
            duration_sec=duration_sec,
            seq=self.seq,
        )

    def send_live(self, summary, duration_sec=0.0, scan_only=False):
        pkt = self._pack_from_summary(3 if scan_only else 1, summary, duration_sec=duration_sec)
        return self.send_packet_bytes(pkt)

    def send_lap_complete(self, summary, duration_sec=0.0, repeats=RF_E01_LAP_REPEAT):
        pkt = self._pack_from_summary(2, summary, duration_sec=duration_sec)
        any_ok = False
        for _ in range(max(1, int(repeats))):
            if self.send_packet_bytes(pkt):
                any_ok = True
        return any_ok


class K230InterleavedEdgeEngine:
    """
    Bộ điều phối Lập lịch xen kẽ 2 model (Interleaved Dual-Model Scheduler) trên CanMV K230 Mini:
      - `car_kmodel`: chạy liên tục ở mỗi frame (30 FPS).
      - `slot_3class_kmodel`: chỉ chạy định kỳ mỗi `slot_interval_sec` giây (mặc định 3.0s)
        để giữ tốc độ KPU tối đa và không tốn thời gian chuyển ngữ cảnh (context switch).
    """

    def __init__(self, width=640, height=360, slot_interval_sec=3.0):
        self.width = int(width)
        self.height = int(height)
        self.slot_interval_sec = float(slot_interval_sec)
        self.last_slot_update_ts = 0.0
        self.slot_runs_count = 0
        self.car_runs_count = 0
        self.cached_slots = []
        self.cached_primitives = {"corners": [], "horizontal_lines": [], "vertical_lines": []}
        self.last_occupancy_signature = ""
        self.slot_state = {}
        self.slot_missed = {}
        self.slot_hits = {}
        self.patrol_acc = K230PatrolLapAccumulator()

    def should_run_slot_model(self, now_sec):
        if (not self.cached_slots) and self.slot_runs_count == 0:
            return True
        return (now_sec - self.last_slot_update_ts) >= self.slot_interval_sec

    def _merge_slots(self, new_slots):
        """Giữ ổn định ID/hình dạng ô giữa các lần quét: ô mới trùng (IoU>0.42) ô cũ thì làm mịn thích ứng (EMA nhanh khi lia, chặt khi đứng yên);
        ô đã xác nhận (>=2 lần) bị khuất tạm thời được giữ tối đa 2 chu kỳ để chống nhấp nháy, còn nhiễu 1-hit bị loại ngay."""
        if not self.cached_slots:
            self.slot_missed = {}
            self.slot_hits = {}
            for ns in new_slots:
                sid = ns.get("slot_id") or ""
                if sid:
                    self.slot_hits[sid] = 1
            return new_slots
        if not new_slots:
            kept_empty = []
            for os_ in self.cached_slots:
                sid = os_.get("slot_id") or ""
                self.slot_missed[sid] = self.slot_missed.get(sid, 0) + 1
                max_miss = 2 if self.slot_hits.get(sid, 1) >= 2 else 0
                if self.slot_missed[sid] <= max_miss:
                    kept_empty.append(os_)
            if not kept_empty:
                self.slot_missed = {}
                self.slot_hits = {}
                self.slot_state = {}
            return kept_empty
        merged = []
        used_old = set()
        for ns in new_slots:
            best_i, best_iou = -1, 0.0
            for i, os_ in enumerate(self.cached_slots):
                if i in used_old:
                    continue
                v = _bbox_iou(ns["bbox"], os_["bbox"])
                if v > best_iou:
                    best_iou, best_i = v, i
            if best_i >= 0 and best_iou > 0.42:
                used_old.add(best_i)
                os_ = self.cached_slots[best_i]
                poly = []
                n_pts = min(len(ns["polygon"]), len(os_["polygon"]))
                sum_shift = 0.0
                for k in range(n_pts):
                    dx_p = ns["polygon"][k][0] - os_["polygon"][k][0]
                    dy_p = ns["polygon"][k][1] - os_["polygon"][k][1]
                    sum_shift += math.sqrt(dx_p * dx_p + dy_p * dy_p)
                avg_shift = (sum_shift / float(n_pts)) if n_pts > 0 else 0.0
                alpha = 0.70 if avg_shift > 8.0 else (0.28 if avg_shift < 3.5 else 0.50)
                one_minus = 1.0 - alpha
                for k in range(n_pts):
                    poly.append([
                        os_["polygon"][k][0] * one_minus + ns["polygon"][k][0] * alpha,
                        os_["polygon"][k][1] * one_minus + ns["polygon"][k][1] * alpha,
                    ])
                if len(poly) == len(ns["polygon"]) and _is_valid_k230_slot_quad(poly, self.width, self.height):
                    keep = _make_slot(poly, max(ns["confidence"], os_["confidence"]))
                else:
                    keep = dict(ns)
                keep["slot_id"] = os_["slot_id"]
                keep["slot_index"] = os_["slot_index"]
                sid_k = keep["slot_id"]
                self.slot_missed[sid_k] = 0
                self.slot_hits[sid_k] = self.slot_hits.get(sid_k, 1) + 1
                merged.append(keep)
            else:
                ns_copy = dict(ns)
                ns_copy["slot_id"] = ""
                merged.append(ns_copy)
        for i, os_ in enumerate(self.cached_slots):
            if i in used_old:
                continue
            sid = os_["slot_id"]
            self.slot_missed[sid] = self.slot_missed.get(sid, 0) + 1
            max_miss = 2 if self.slot_hits.get(sid, 1) >= 2 else 0
            if self.slot_missed[sid] <= max_miss:
                merged.append(os_)
        # Đánh lại ID gọn trong khoảng P-01..P-24 (không bao giờ tăng tràn lên Slot #36, #51!)
        merged = merged[:24]
        seen_ids = set()
        for s in merged:
            sid = s.get("slot_id") or ""
            s_idx = int(s.get("slot_index") or 0)
            if sid and (1 <= s_idx <= 24) and sid not in seen_ids:
                seen_ids.add(sid)
            else:
                s["slot_id"] = ""
        n_id = 1
        for s in merged:
            if s.get("slot_id"):
                continue
            while ("P-%02d" % n_id) in seen_ids:
                n_id += 1
            s["slot_id"] = "P-%02d" % n_id
            s["slot_index"] = n_id
            seen_ids.add(s["slot_id"])
            self.slot_hits[s["slot_id"]] = 1
        active_ids = set(s["slot_id"] for s in merged)
        for dead_k in [k for k in self.slot_missed if k not in active_ids]:
            del self.slot_missed[dead_k]
        for dead_h in [k for k in self.slot_hits if k not in active_ids]:
            del self.slot_hits[dead_h]
        return merged

    def clear_slots(self):
        self.cached_slots = []
        self.cached_primitives = {"corners": [], "horizontal_lines": [], "vertical_lines": []}
        self.slot_missed = {}
        self.slot_hits = {}
        self.patrol_acc = K230PatrolLapAccumulator()
        self.slot_state = {}

    def update_slot_layout(self, corners, h_lines, v_lines, now_sec, frame_rgb888p=None):
        self.cached_primitives = {
            "corners": corners,
            "horizontal_lines": h_lines,
            "vertical_lines": v_lines,
        }
        solved = solve_3class_primitives_on_k230(corners, h_lines, v_lines, self.width, self.height)
        if frame_rgb888p is not None and solved:
            solved = [s for s in solved if _k230_slot_has_border_paint(frame_rgb888p, s["polygon"])]
        self.cached_slots = self._merge_slots(solved)
        self.last_slot_update_ts = now_sec
        self.slot_runs_count += 1

    def step_car_and_occupancy(self, vehicles, frame_id, timestamp_ms, kpu_exec_ms=8.4, mode="telemetry_only"):
        self.car_runs_count += 1
        updated_slots, counts = evaluate_occupancy_on_k230(self.cached_slots, vehicles, self.slot_state)
        occ_sig = "|".join(f"{s['slot_index']}:{s['occupancy']}" for s in updated_slots)
        state_changed = (occ_sig != self.last_occupancy_signature)
        self.last_occupancy_signature = occ_sig
        self.patrol_acc.update(vehicles, updated_slots, scene_ok=True)

        return {
            "schema": "dsmart.k230.edge.telemetry.v1",
            "board_id": BOARD_ID,
            "mode": mode,
            "frame_id": int(frame_id),
            "timestamp_ms": round(float(timestamp_ms), 2),
            "width": self.width,
            "height": self.height,
            "state_changed": state_changed,
            "kpu_metrics": {
                "kpu_inference_ms": round(float(kpu_exec_ms), 2),
                "riscv_postproc_ms": 0.18,
                "car_kmodel_runs": self.car_runs_count,
                "slot_3class_kmodel_runs": self.slot_runs_count,
                "slot_update_interval_sec": self.slot_interval_sec,
                "interleaved_ratio": f"{self.car_runs_count}:{max(1, self.slot_runs_count)}",
            },
            "counts": counts,
            "vehicles": vehicles,
            "slots": updated_slots,
            "kpu_primitives": self.cached_primitives,
            "patrol_lap": self.patrol_acc.build_summary(lap_complete=False),
        }


def _b64_encode_ascii(raw_bytes):
    if hasattr(base64, "b64encode"):
        return base64.b64encode(raw_bytes).decode("ascii")
    import ubinascii  # type: ignore
    return ubinascii.b2a_base64(raw_bytes).decode("ascii").replace("\n", "").replace("\r", "")


def _socket_send_all(sock, data):
    mv = memoryview(data)
    total = len(data)
    sent = 0
    send_fn = sock.send if hasattr(sock, "send") else sock.write
    stalls = 0
    while sent < total:
        n = send_fn(mv[sent:])
        if n is None:
            stalls += 1
            if stalls > 100:
                raise OSError("Socket write stalled")
            if hasattr(time, "sleep_ms"):
                time.sleep_ms(2)
            else:
                time.sleep(0.002)
            continue
        if n <= 0:
            raise OSError("socket send returned 0")
        sent += n
        stalls = 0


def _decode_chunked_body(raw_body):
    out = b""
    pos = 0
    n = len(raw_body)
    while pos < n:
        nl = raw_body.find(b"\r\n", pos)
        if nl < 0:
            break
        sz_hex = raw_body[pos:nl].split(b";", 1)[0].strip()
        try:
            sz = int(sz_hex, 16)
        except Exception:
            break
        pos = nl + 2
        if sz <= 0:
            break
        out += raw_body[pos : pos + sz]
        pos += sz + 2
    return out if out else raw_body


def _sock_read_exact(sock, total_len):
    buf = b""
    while len(buf) < total_len:
        chunk = sock.read(total_len - len(buf))
        if chunk is None:
            if hasattr(time, "sleep_ms"):
                time.sleep_ms(2)
            else:
                time.sleep(0.002)
            continue
        if not chunk:
            break
        buf += chunk
    return buf


def _http_recv_json(sock):
    """Đọc phản hồi HTTP và thoát NGAY khi nhận đủ JSON (hỗ trợ cả socket.recv và MicroPython SSLSocket read/readline)."""
    content_len = -1
    is_chunked = False
    body_part = b""
    try:
        if hasattr(sock, "recv"):
            raw_resp = b""
            while len(raw_resp) < 4096:
                part = sock.recv(512)
                if not part:
                    break
                raw_resp += part
                hdr_end = raw_resp.find(b"\r\n\r\n")
                if hdr_end >= 0:
                    if content_len < 0 and (not is_chunked):
                        hdr_txt = raw_resp[:hdr_end].decode("ascii", "ignore").lower()
                        for ln in hdr_txt.split("\r\n"):
                            if ln.startswith("content-length:"):
                                try:
                                    content_len = int(ln.split(":", 1)[1].strip())
                                except Exception:
                                    content_len = -1
                            elif ln.startswith("transfer-encoding:") and "chunked" in ln:
                                is_chunked = True
                    body_now = raw_resp[hdr_end + 4 :]
                    if is_chunked:
                        if b"\r\n0\r\n\r\n" in body_now or body_now.startswith(b"0\r\n\r\n"):
                            break
                    elif content_len >= 0 and len(body_now) >= content_len:
                        break
                    elif body_now.rstrip().endswith(b"}"):
                        break
            if b"\r\n\r\n" in raw_resp:
                body_part = raw_resp.split(b"\r\n\r\n", 1)[1]
                if is_chunked:
                    body_part = _decode_chunked_body(body_part)
        else:
            hdr_lines = []
            total_hdr = 0
            while total_hdr < 4096:
                ln = sock.readline()
                if not ln:
                    break
                total_hdr += len(ln)
                if ln == b"\r\n" or ln == b"\n":
                    break
                hdr_lines.append(ln)
            hdr_txt = b"".join(hdr_lines).decode("ascii", "ignore").lower()
            for ln_s in hdr_txt.splitlines():
                if ln_s.startswith("content-length:"):
                    try:
                        content_len = int(ln_s.split(":", 1)[1].strip())
                    except Exception:
                        content_len = -1
                elif ln_s.startswith("transfer-encoding:") and "chunked" in ln_s:
                    is_chunked = True
            if is_chunked:
                chunks = []
                while True:
                    sz_ln = sock.readline()
                    if not sz_ln:
                        break
                    sz_hex = sz_ln.strip().split(b";", 1)[0]
                    try:
                        sz = int(sz_hex, 16)
                    except Exception:
                        break
                    if sz <= 0:
                        sock.readline()
                        break
                    chunks.append(_sock_read_exact(sock, sz))
                    sock.readline()
                body_part = b"".join(chunks)
            elif content_len > 0:
                body_part = _sock_read_exact(sock, content_len)
            elif content_len == 0:
                body_part = b"{}"
            else:
                part_b = sock.read(2048) if hasattr(sock, "read") else b""
                body_part = part_b or b""
    except Exception:
        pass
    try:
        return json.loads(body_part.decode("utf-8"))
    except Exception:
        return {"status": "ok"}


def _parse_http_url(url):
    u = str(url or "").strip()
    use_tls = False
    default_port = 80
    if u.startswith("https://"):
        use_tls = True
        default_port = 443
        clean = u[8:]
    elif u.startswith("http://"):
        clean = u[7:]
    elif u.startswith("wss://"):
        use_tls = True
        default_port = 443
        clean = u[6:]
    elif u.startswith("ws://"):
        clean = u[5:]
    else:
        clean = u
    if "/" in clean:
        host_port, path = clean.split("/", 1)
        path = "/" + path
    else:
        host_port, path = clean, "/"
    if ":" in host_port:
        host, port_s = host_port.split(":", 1)
        return use_tls, host, int(port_s), path
    return use_tls, host_port, default_port, path


def _parse_http_host_port_path(url):
    _, host, port, path = _parse_http_url(url)
    return host, port, path


def _format_host_header(host, port, use_tls):
    if (use_tls and int(port) == 443) or ((not use_tls) and int(port) == 80):
        return host
    return "%s:%d" % (host, int(port))


def _is_cloud_url(url):
    use_tls, host, _, _ = _parse_http_url(url)
    if use_tls:
        return True
    h = host.strip().lower()
    if not h:
        return False
    if h == "localhost" or h.startswith("127.") or h.startswith("10.") or h.startswith("192.168.") or h == "0.0.0.0":
        return False
    if h.startswith("172."):
        parts = h.split(".")
        if len(parts) >= 2:
            try:
                sec = int(parts[1])
                if 16 <= sec <= 31:
                    return False
            except Exception:
                pass
    return True


def _open_k230_tcp_socket(host, port, use_tls=False, timeout=3.0):
    addr_info = socket.getaddrinfo(host, int(port))[0][-1]
    s = socket.socket()
    s.settimeout(timeout)
    if hasattr(socket, "IPPROTO_TCP") and hasattr(socket, "TCP_NODELAY"):
        try:
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception:
            pass
    s.connect(addr_info)
    if use_tls:
        ssl_mod = None
        for mod_n in ("ssl", "ussl"):
            try:
                ssl_mod = __import__(mod_n)
                break
            except Exception:
                pass
        if ssl_mod is None:
            s.close()
            raise RuntimeError("Missing ssl/ussl module for HTTPS/WSS")
        if hasattr(ssl_mod, "create_default_context"):
            s = ssl_mod.create_default_context().wrap_socket(s, server_hostname=host)
        else:
            s = ssl_mod.wrap_socket(s, server_hostname=host)
    return s


class _KeepAliveRawStreamClient:
    """Giữ 1 kết nối TCP/TLS Keep-Alive liên tục gửi thẳng JPEG nhị phân -> POST /api/k230/push_raw (hỗ trợ cả LAN & HTTPS Cloud)."""

    def __init__(self, server_url, device_key=DEVICE_KEY):
        self.use_tls, self.host, self.port, self.path = _parse_http_url(server_url.rstrip("/") + "/api/k230/push_raw")
        self.host_hdr = _format_host_header(self.host, self.port, self.use_tls)
        self.device_key = device_key
        self.sock = None

    def close(self):
        if self.sock is not None:
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None

    def _ensure(self):
        if self.sock is None:
            self.sock = _open_k230_tcp_socket(self.host, self.port, use_tls=self.use_tls, timeout=3.0 if self.use_tls else 1.5)

    def push_jpeg(self, jpg_bytes):
        for attempt in range(2):
            try:
                self._ensure()
                hdr = (
                    "POST %s HTTP/1.1\r\nHost: %s\r\nContent-Type: image/jpeg\r\nX-K230-Device-Key: %s\r\nContent-Length: %d\r\nConnection: keep-alive\r\n\r\n"
                    % (self.path, self.host_hdr, self.device_key, len(jpg_bytes))
                ).encode("ascii")
                _socket_send_all(self.sock, hdr + jpg_bytes)
                resp = _http_recv_json(self.sock)
                apply_control_from_response(resp)
                return resp
            except Exception:
                self.close()
                if attempt == 1:
                    raise
        return None


class _KeepAliveJsonClient:
    """Kết nối TCP/TLS Keep-Alive dùng chung cho JSON Telemetry & Control trên K230 (hỗ trợ cả HTTP LAN & HTTPS Cloud)."""

    def __init__(self, server_url, device_key=DEVICE_KEY):
        self.server_url = server_url.rstrip("/")
        self.use_tls, self.host, self.port, _ = _parse_http_url(self.server_url + "/api/k230/control")
        self.host_hdr = _format_host_header(self.host, self.port, self.use_tls)
        self.device_key = device_key
        self.sock = None

    def close(self):
        if self.sock is not None:
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None

    def _ensure(self):
        if self.sock is None:
            self.sock = _open_k230_tcp_socket(self.host, self.port, use_tls=self.use_tls, timeout=3.0 if self.use_tls else 1.0)

    def request_json(self, method, endpoint, body_bytes=None):
        path = endpoint if endpoint.startswith("/") else ("/" + endpoint)
        for attempt in range(2):
            was_connected = self.sock is not None
            try:
                self._ensure()
                if body_bytes is not None:
                    hdr = (
                        "%s %s HTTP/1.1\r\nHost: %s\r\nContent-Type: application/json\r\nX-K230-Device-Key: %s\r\nContent-Length: %d\r\nConnection: keep-alive\r\n\r\n"
                        % (method, path, self.host_hdr, self.device_key, len(body_bytes))
                    ).encode("ascii")
                    _socket_send_all(self.sock, hdr + body_bytes)
                else:
                    hdr = (
                        "%s %s HTTP/1.1\r\nHost: %s\r\nX-K230-Device-Key: %s\r\nConnection: keep-alive\r\n\r\n"
                        % (method, path, self.host_hdr, self.device_key)
                    ).encode("ascii")
                    _socket_send_all(self.sock, hdr)
                resp = _http_recv_json(self.sock)
                apply_control_from_response(resp)
                return resp
            except Exception:
                self.close()
                if (not was_connected) or attempt == 1:
                    raise
        return None


def _h264_annexb_has_idr(raw_bytes):
    if not raw_bytes:
        return False
    pos = 0
    n = len(raw_bytes)
    while pos < n - 3:
        idx = raw_bytes.find(b"\x00\x00\x01", pos)
        if idx < 0:
            break
        if idx + 3 < n:
            nt = raw_bytes[idx + 3] & 0x1F
            if nt == 5 or nt == 7:
                return True
        pos = idx + 3
    return False


class _K230CloudH264WsPusher:
    """
    Bộ đẩy H.264 Annex-B trực tiếp qua WebSocket (ws:// hoặc wss://) từ CanMV K230 Mini ra Server Cloud:
      - Không cần mở port / RTSP inbound xuyên NAT (hoạt động mượt trên mọi mạng Wi-Fi / 4G / Render / VPS).
      - Đóng gói frame nhị phân chuẩn RFC 6455 (MASK=0x00000000 để không tốn CPU XOR trên MicroPython).
    """

    def __init__(self, server_url, device_key=DEVICE_KEY):
        self.server_url = ""
        self.use_tls = False
        self.host = ""
        self.port = 80
        self.path = "/ws/k230/ingest_h264"
        self.host_hdr = ""
        self.device_key = device_key
        self.sock = None
        self.backoff_until = 0.0
        self.frames_pushed = 0
        self.last_err_log_ts = 0.0
        self.wait_idr = True
        self.update_server_url(server_url)

    def update_server_url(self, server_url):
        norm = str(server_url or "").rstrip("/")
        if norm == self.server_url and self.host:
            return
        self.close()
        self.server_url = norm
        self.use_tls, self.host, self.port, base_path = _parse_http_url(norm + "/ws/k230/ingest_h264")
        prefix = "" if base_path == "/ws/k230/ingest_h264" else base_path.rstrip("/")
        if prefix.endswith("/ws/k230/ingest_h264"):
            self.path = prefix
        else:
            self.path = "/ws/k230/ingest_h264"
        self.host_hdr = _format_host_header(self.host, self.port, self.use_tls)

    def close(self):
        self.wait_idr = True
        if self.sock is not None:
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None

    def _connect_ws(self):
        s = _open_k230_tcp_socket(self.host, self.port, use_tls=self.use_tls, timeout=3.5)
        hs = (
            "GET %s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Version: 13\r\nX-K230-Device-Key: %s\r\n\r\n"
            % (self.path, self.host_hdr, self.device_key)
        ).encode("ascii")
        _socket_send_all(s, hs)
        resp = b""
        if hasattr(s, "recv"):
            while b"\r\n\r\n" not in resp and len(resp) < 4096:
                chunk = s.recv(512)
                if not chunk:
                    break
                resp += chunk
        else:
            while len(resp) < 4096:
                ln = s.readline()
                if not ln:
                    break
                resp += ln
                if ln == b"\r\n" or ln == b"\n":
                    break
        first_ln = resp.split(b"\r\n", 1)[0]
        if b"101" not in first_ln:
            s.close()
            raise RuntimeError("WS handshake failed: %s" % first_ln)
        self.sock = s
        self.wait_idr = True
        _k230_boot_log("[K230-CLOUD-WS] Ket noi OK -> %s" % self.host)

    def _drain_ws_incoming(self):
        if self.sock is None:
            return
        if hasattr(self.sock, "recv") and hasattr(self.sock, "settimeout"):
            try:
                self.sock.settimeout(0.0)
                try:
                    self.sock.recv(1024)
                except Exception:
                    pass
            finally:
                try:
                    self.sock.settimeout(3.5)
                except Exception:
                    pass
            return
        try:
            sel_mod = None
            for m_sel in ("select", "uselect"):
                try:
                    sel_mod = __import__(m_sel)
                    break
                except Exception:
                    pass
            if sel_mod is None or not hasattr(sel_mod, "poll"):
                return
            p_obj = sel_mod.poll()
            p_obj.register(self.sock, getattr(sel_mod, "POLLIN", 1))
            if p_obj.poll(0):
                h2 = _sock_read_exact(self.sock, 2)
                if len(h2) == 2:
                    plen = h2[1] & 0x7F
                    if plen == 126:
                        ext = _sock_read_exact(self.sock, 2)
                        if len(ext) == 2:
                            plen = (ext[0] << 8) | ext[1]
                        else:
                            plen = 0
                    elif plen == 127:
                        ext8 = _sock_read_exact(self.sock, 8)
                        if len(ext8) == 8:
                            plen = ((ext8[4] << 24) | (ext8[5] << 16) | (ext8[6] << 8) | ext8[7])
                        else:
                            plen = 0
                    if 0 < plen <= 4096:
                        _sock_read_exact(self.sock, plen)
        except Exception:
            pass

    def _pack_ws_binary(self, payload):
        n = len(payload)
        if n < 126:
            hdr = bytes([0x82, 0x80 | n, 0, 0, 0, 0])
        elif n < 65536:
            hdr = bytes([0x82, 0x80 | 126, (n >> 8) & 0xFF, n & 0xFF, 0, 0, 0, 0])
        else:
            hdr = bytes([
                0x82,
                0x80 | 127,
                0, 0, 0, 0,
                (n >> 24) & 0xFF, (n >> 16) & 0xFF, (n >> 8) & 0xFF, n & 0xFF,
                0, 0, 0, 0,
            ])
        return hdr + payload

    def send_h264_frame(self, raw_bytes, dropped_gap=False):
        if (not raw_bytes) or (not self.host):
            return False
        if dropped_gap:
            self.wait_idr = True
        now_s = time.ticks_ms() / 1000.0 if hasattr(time, "ticks_ms") else time.time()
        if self.sock is None and now_s < self.backoff_until:
            return False
        if self.wait_idr:
            if not _h264_annexb_has_idr(raw_bytes):
                return True
            self.wait_idr = False
        for attempt in range(2):
            try:
                if self.sock is None:
                    self._connect_ws()
                    if not _h264_annexb_has_idr(raw_bytes):
                        return True
                    self.wait_idr = False
                frame_bytes = self._pack_ws_binary(raw_bytes)
                _socket_send_all(self.sock, frame_bytes)
                self.frames_pushed += 1
                if self.frames_pushed % 20 == 0:
                    self._drain_ws_incoming()
                return True
            except Exception as exc_ws:
                self.close()
                if attempt == 1:
                    self.backoff_until = now_s + 1.5
                    if (now_s - self.last_err_log_ts) >= 5.0:
                        self.last_err_log_ts = now_s
                        _k230_boot_log("[K230-CLOUD-WS] Loi day WS (%s): %s" % (self.host, exc_ws))
                    return False
        return False


class _K230MavlinkWsBridge:
    """
    Cau noi MAVLink2 khong day 2 chieu tren CanMV K230 Mini:
      SpeedyBee F405 Mini UART (TX/RX) <-> K230 UART <-> WebSocket (/ws/k230/mavlink) <-> Web GCS.
    Chi kich hoat ket noi WebSocket khi phat hien du lieu MAVLink that (0xFD/0xFE) tren cong UART.
    """

    def __init__(
        self,
        server_url,
        device_key=DEVICE_KEY,
        board_id=BOARD_ID,
        uart_id=MAVLINK_UART_ID,
        tx_pin=MAVLINK_UART_TX_PIN,
        rx_pin=MAVLINK_UART_RX_PIN,
        baud=MAVLINK_UART_BAUD,
        uart_obj=None,
    ):
        self.server_url = ""
        self.use_tls = False
        self.host = ""
        self.port = 80
        self.path = "/ws/k230/mavlink"
        self.host_hdr = ""
        self.device_key = device_key
        self.board_id = board_id
        self.uart_id = int(uart_id)
        self.tx_pin = int(tx_pin)
        self.rx_pin = int(rx_pin)
        self.baud = int(baud)
        self.uart = uart_obj
        self.uart_ok = uart_obj is not None
        self.sock = None
        self.backoff_until = 0.0
        self.last_err_log_ts = 0.0
        self.seen_mavlink = False
        self.rx_buf = b""
        self.last_step = None
        self.tx_buf = bytearray()
        self.tx_packets = 0
        self.rx_packets = 0
        self.update_server_url(server_url)
        if self.uart is None and (K230_HARDWARE or OPERATING_MODE == "mavlink_only"):
            self._init_uart()

    def _init_uart(self):
        try:
            from machine import FPIOA, UART  # type: ignore
            fp = FPIOA()
            tx_fn = getattr(fp, "UART%d_TXD" % self.uart_id, None)
            rx_fn = getattr(fp, "UART%d_RXD" % self.uart_id, None)
            if tx_fn is None or rx_fn is None:
                raise RuntimeError("FPIOA UART TX/RX unavailable")
            fp.set_function(self.tx_pin, tx_fn)
            fp.set_function(self.rx_pin, rx_fn)
            self.uart = UART(getattr(UART, "UART%d" % self.uart_id, self.uart_id), self.baud)
            self.uart_ok = True
            _k230_boot_log("[K230-MAV] UART%d READY (TX=GPIO%d, RX=GPIO%d, baud=%d)" % (
                self.uart_id, self.tx_pin, self.rx_pin, self.baud
            ))
        except Exception as exc_u:
            self.uart = None
            self.uart_ok = False
            _k230_boot_log("[K230-MAV] Khong khoi tao duoc UART%d: %s" % (self.uart_id, exc_u))

    def update_server_url(self, server_url):
        norm = str(server_url or "").rstrip("/")
        if norm == self.server_url and self.host:
            return
        self.close()
        self.server_url = norm
        if not norm:
            self.host = ""
            return
        self.use_tls, self.host, self.port, base_path = _parse_http_url(norm + "/ws/k230/mavlink")
        prefix = "" if base_path == "/ws/k230/mavlink" else base_path.rstrip("/")
        ep = prefix if prefix.endswith("/ws/k230/mavlink") else "/ws/k230/mavlink"
        self.path = "%s?baud=%d&board_id=%s" % (ep, self.baud, self.board_id)
        self.host_hdr = _format_host_header(self.host, self.port, self.use_tls)

    def close(self):
        self.rx_buf = b""
        self.tx_buf = bytearray()
        self.seen_mavlink = False
        if self.sock is not None:
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None

    def _pack_ws_frame(self, payload, opcode=0x82):
        n = len(payload)
        if n > 65535:
            raise ValueError("MAVLink WS frame too long")
        hdr = bytes([opcode, 128 | n]) if n < 126 else bytes([opcode, 254, n >> 8, n & 255])
        mask = os.urandom(4)
        data = bytearray(payload)
        for i in range(n):
            data[i] ^= mask[i & 3]
        return hdr + mask + bytes(data)

    def _connect_ws(self):
        if not self.device_key or "\r" in self.device_key or "\n" in self.device_key:
            raise ValueError("Missing/invalid DEVICE_KEY")
        s = _open_k230_tcp_socket(self.host, self.port, use_tls=self.use_tls, timeout=3.5)
        self.sock = s
        try:
            import binascii
        except ImportError:
            import ubinascii as binascii
        nonce = binascii.b2a_base64(os.urandom(16)).strip().decode()
        hs = (
            "GET %s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\nX-K230-Device-Key: %s\r\n\r\n"
            % (self.path, self.host_hdr, nonce, self.device_key)
        ).encode("ascii")
        _socket_send_all(s, hs)
        resp = b""
        while b"\r\n\r\n" not in resp and len(resp) < 4096:
            chunk = s.recv(512) if hasattr(s, "recv") else s.readline()
            if not chunk:
                break
            resp += chunk
        parts = resp.split(b"\r\n\r\n", 1)
        first_ln = resp.split(b"\r\n", 1)[0]
        if len(parts) != 2 or first_ln.split()[1:2] != [b"101"]:
            raise RuntimeError("MAV WS handshake failed: %s" % first_ln)
        # TCP may coalesce the first binary frames and the upgrade response.
        self.rx_buf = parts[1]
        _k230_boot_log("[K230-MAV-WS] WS ready -> %s, waiting for FC HEARTBEAT" % self.host)

    def _has_ws_readable(self):
        if self.sock is None:
            return False
        if hasattr(self.sock, "recv") and hasattr(self.sock, "settimeout"):
            return True
        try:
            sel_mod = None
            for m_sel in ("select", "uselect"):
                try:
                    sel_mod = __import__(m_sel)
                    break
                except Exception:
                    pass
            if sel_mod is None or not hasattr(sel_mod, "poll"):
                return False
            p_obj = sel_mod.poll()
            p_obj.register(self.sock, getattr(sel_mod, "POLLIN", 1))
            return bool(p_obj.poll(0))
        except Exception:
            return False

    def _try_recv_ws_frame(self):
        if self.sock is None:
            return None, None
        # Keep incomplete frames across steps. Never block UART draining for a TCP fragment.
        for attempt in range(4):
            data = self.rx_buf
            if len(data) >= 2:
                if not (data[0] & 128) or data[1] & 128:
                    raise ValueError("Unsupported MAV WS frame")
                n = data[1] & 127
                if n == 127:
                    raise ValueError("Oversize MAV WS frame")
                off = 4 if n == 126 else 2
                if len(data) >= off:
                    if off == 4:
                        n = (data[2] << 8) | data[3]
                    if len(data) >= off + n:
                        self.rx_buf = data[off+n:]
                        return data[0] & 15, data[off:off+n]
            if attempt == 3 or not self._has_ws_readable():
                break
            sock = self.sock
            if hasattr(sock, "recv") and hasattr(sock, "settimeout"):
                try:
                    sock.settimeout(0.0)
                    chunk = sock.recv(4096)
                except OSError as err:
                    if (err.args and err.args[0] in (11, 35, 10035)):
                        break
                    if (err.args and err.args[0] in (2, 110, 116, -26880)) or "timed out" in str(err):
                        break
                    raise
                finally:
                    sock.settimeout(1.5)
            else:
                # MicroPython TLS read(n) can wait for all n bytes. Read just the missing part.
                want = 2 if len(data) < 2 else (off if len(data) < off else off + n)
                chunk = sock.read(min(4096, want - len(data))) if not hasattr(sock, "recv") else sock.recv(4096)
            if chunk is None:
                break
            if not chunk:
                raise EOFError("WS EOF")
            self.rx_buf += chunk
        return None, None

    def _poll_uart_rx(self):
        if (not self.uart_ok) or self.uart is None:
            return
        try:
            avail = self.uart.any() if hasattr(self.uart, "any") else 1
        except Exception:
            avail = 0
        if not avail:
            return
        try:
            chunk = self.uart.read(min(512, avail) if hasattr(self.uart, "any") else 512)
        except TypeError:
            chunk = self.uart.read()
        except Exception:
            chunk = None
        if not chunk:
            return
        raw = bytes(chunk)
        if not self.seen_mavlink:
            if (0xFD in raw) or (0xFE in raw):
                self.seen_mavlink = True
        if self.seen_mavlink:
            if len(self.tx_buf) + len(raw) > 2048:
                self.tx_buf = bytearray(raw[-1024:])
            else:
                self.tx_buf.extend(raw)

    def step(self):
        now = time.ticks_ms() if hasattr(time, "ticks_ms") else int(time.time() * 1000)
        if self.last_step is not None and self.sock:
            delay = time.ticks_diff(now, self.last_step) if hasattr(time, "ticks_diff") else now - self.last_step
            if delay > 4000:
                # Drop queued control bytes after an extended camera/network stall.
                self.close()
        self.last_step = now
        self._poll_uart_rx()
        if (not self.seen_mavlink) or (not self.host):
            return False
        now_s = time.ticks_ms() / 1000.0 if hasattr(time, "ticks_ms") else time.time()
        if self.sock is None:
            if now_s < self.backoff_until:
                self.tx_buf = bytearray()
                return False
            try:
                self._connect_ws()
            except Exception as exc_c:
                self.close()
                self.backoff_until = now_s + 2.0
                if (now_s - self.last_err_log_ts) >= 6.0:
                    self.last_err_log_ts = now_s
                    _k230_boot_log("[K230-MAV-WS] Chua noi duoc cau MAVLink (%s): %s" % (self.host, exc_c))
                return False

        try:
            if len(self.tx_buf) > 0:
                send_chunk = bytes(self.tx_buf[:512])
                self.tx_buf = bytearray(self.tx_buf[len(send_chunk):])
                _socket_send_all(self.sock, self._pack_ws_frame(send_chunk, opcode=0x82))
                self.tx_packets += 1

            for _ in range(8):
                op, payload = self._try_recv_ws_frame()
                if op is None:
                    break
                if op == 0x02 and payload and self.uart is not None:
                    offset = 0
                    while offset < len(payload):
                        written = self.uart.write(payload[offset:])
                        if not written or written < 0:
                            raise OSError("UART TX stalled")
                        offset += written
                    self.rx_packets += 1
                elif op == 0x01:
                    info = json.loads(payload.decode())
                    if info.get("type") == "connected":
                        _k230_boot_log("[K230-MAV] FC HEARTBEAT OK")
                    elif info.get("type") == "error":
                        _k230_boot_log("[K230-MAV] %s" % info.get("detail"))
                elif op == 0x09:
                    _socket_send_all(self.sock, self._pack_ws_frame(payload or b"", opcode=0x8A))
                elif op == 0x08:
                    self.close()
                    self.backoff_until = now_s + 2.0
                    break
            return True
        except Exception as exc_io:
            self.close()
            self.backoff_until = now_s + 2.0
            if (now_s - self.last_err_log_ts) >= 6.0:
                self.last_err_log_ts = now_s
                _k230_boot_log("[K230-MAV-WS] Mat ket noi cau MAVLink (%s): %s" % (self.host, exc_io))
            return False


class _K230UdpServerDiscoverer:
    """Lắng nghe gói UDP broadcast `DSMART_WEB:<port>` từ máy tính để K230 tự động cập nhật WEB_SERVER_URL khi đổi Wi-Fi."""

    def __init__(self, port=AUTO_DISCOVER_UDP_PORT):
        self.sock = None
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            except Exception:
                pass
            s.bind(("0.0.0.0", int(port)))
            s.setblocking(False)
            self.sock = s
        except Exception:
            self.sock = None

    def poll(self):
        if self.sock is None:
            return None
        found = None
        for _ in range(4):
            try:
                data, addr = self.sock.recvfrom(96)
                if data and data.startswith(b"DSMART_WEB:"):
                    port_txt = data.split(b":", 1)[1].strip().decode("ascii")
                    srv_port = int(port_txt)
                    found = "http://%s:%d" % (addr[0], srv_port)
            except Exception:
                break
        return found

    def wait_once(self, max_ms=1600):
        t0 = time.ticks_ms() if hasattr(time, "ticks_ms") else int(time.time() * 1000)
        while True:
            u = self.poll()
            if u:
                return u
            now_m = time.ticks_ms() if hasattr(time, "ticks_ms") else int(time.time() * 1000)
            diff_m = time.ticks_diff(now_m, t0) if hasattr(time, "ticks_diff") else (now_m - t0)
            if diff_m >= max_ms:
                return None
            if hasattr(time, "sleep_ms"):
                time.sleep_ms(60)
            else:
                time.sleep(0.06)

    def close(self):
        if self.sock is not None:
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None


_JSON_KA_POOL = {}


def _get_json_ka_client(server_url, device_key=DEVICE_KEY):
    key = (server_url.rstrip("/"), device_key)
    cli = _JSON_KA_POOL.get(key)
    if cli is None:
        cli = _KeepAliveJsonClient(server_url, device_key)
        _JSON_KA_POOL[key] = cli
    return cli


def post_json_to_web_server(server_url, endpoint, payload_dict, device_key=DEVICE_KEY):
    """Gửi gói JSON siêu nhẹ từ CanMV K230 Mini (hoặc PC Simulator) về Web Server."""
    body_bytes = json.dumps(payload_dict).encode("utf-8")
    url = server_url.rstrip("/") + endpoint
    try:
        import urllib.request
        req = urllib.request.Request(
            url,
            data=body_bytes,
            headers={
                "Content-Type": "application/json",
                "X-K230-Device-Key": device_key,
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            data_resp = json.loads(resp.read().decode("utf-8"))
            apply_control_from_response(data_resp)
            return data_resp, len(body_bytes)
    except ImportError:
        cli = _get_json_ka_client(server_url, device_key)
        data_resp = cli.request_json("POST", endpoint, body_bytes)
        return data_resp, len(body_bytes)


def fetch_control_from_web_server(server_url, device_key=DEVICE_KEY):
    """Hỏi trạng thái bật/tắt Stream & Dữ liệu số (GET /api/k230/control) và áp dụng ngay."""
    url = server_url.rstrip("/") + "/api/k230/control"
    try:
        import urllib.request
        req = urllib.request.Request(url, headers={"X-K230-Device-Key": device_key}, method="GET")
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            data_resp = json.loads(resp.read().decode("utf-8"))
        apply_control_from_response(data_resp)
        return data_resp
    except ImportError:
        pass
    except Exception:
        return None
    try:
        cli = _get_json_ka_client(server_url, device_key)
        return cli.request_json("GET", "/api/k230/control", None)
    except Exception:
        return None


def _try_load_k230_rtsp_modules():
    """Nạp mô-đun VENC H.264 + RTSP Server phần cứng trên firmware CanMV K230 v1.8+."""
    if not K230_HARDWARE or not USE_RTSP_STREAM:
        return None
    venc_mod = None
    for m_name in ("media.vencoder", "media.venc"):
        try:
            venc_mod = __import__(m_name, None, None, ("*",))
            break
        except Exception:
            pass
    if venc_mod is None:
        return None
    mm_mod = None
    for mm_name in ("multimedia", "media.media"):
        try:
            cand = __import__(mm_name, None, None, ("*",))
            if hasattr(cand, "rtsp_server"):
                mm_mod = cand
                break
        except Exception:
            pass
    if mm_mod is None:
        return None
    try:
        import _thread  # type: ignore
        import uctypes  # type: ignore
    except Exception:
        return None
    try:
        from media.media import VIDEO_ENCODE_MOD_ID, VENC_DEV_ID, VENC_CHN_ID_0  # type: ignore
    except Exception:
        try:
            VIDEO_ENCODE_MOD_ID = getattr(venc_mod, "VIDEO_ENCODE_MOD_ID")
            VENC_DEV_ID = getattr(venc_mod, "VENC_DEV_ID")
            VENC_CHN_ID_0 = getattr(venc_mod, "VENC_CHN_ID_0")
        except Exception:
            return None
    return {
        "venc": venc_mod,
        "mm": mm_mod,
        "_thread": _thread,
        "uctypes": uctypes,
        "VIDEO_ENCODE_MOD_ID": VIDEO_ENCODE_MOD_ID,
        "VENC_DEV_ID": VENC_DEV_ID,
        "VENC_CHN_ID_0": VENC_CHN_ID_0,
    }


class K230HardwareRtspStreamer:
    """
    Bộ phát RTSP Phần cứng H.264 trên CanMV K230 Mini:
      - Gắn trực tiếp CAM_CHN_ID_0 (YUV420SP 1280x720) -> VENC H.264 qua MediaManager.link (DMA phần cứng, 0% CPU copy).
      - Bơm gói NALU H.264 sang multimedia.rtsp_server (:8554/live) trên _thread riêng biệt, không bao giờ bị chặn bởi KPU AI!
    """

    def __init__(self, board_ip, width=RTSP_WIDTH, height=RTSP_HEIGHT, port=RTSP_PORT, session_name=RTSP_SESSION_NAME):
        self.board_ip = board_ip or "0.0.0.0"
        self.width = (int(width) // 16) * 16
        self.height = (int(height) // 16) * 16
        self.port = int(port)
        self.session_name = str(session_name)
        self.mods = _try_load_k230_rtsp_modules()
        self.encoder = None
        self.venc_chn = None
        self.venc_link = None
        self.rtsp_srv = None
        self.active = False
        self.running = False
        self.thread_exited = True
        self.frames_sent = 0
        self.cloud_pusher = None
        self.rtsp_url = "rtsp://%s:%d/%s" % (self.board_ip, self.port, self.session_name)

    def can_use_rtsp(self):
        return self.mods is not None

    def prepare_before_media_init(self, sensor):
        """Gọi TRƯỚC MediaManager.init(): cấu hình CAM_CHN_ID_0 YUV420SP và liên kết DMA sang VENC."""
        if self.mods is None:
            return False
        try:
            venc_mod = self.mods["venc"]
            self.venc_chn = self.mods["VENC_CHN_ID_0"]
            try:
                sensor.set_framesize(width=self.width, height=self.height, alignment=12, chn=CAM_CHN_ID_0)
            except TypeError:
                sensor.set_framesize(width=self.width, height=self.height, chn=CAM_CHN_ID_0)
            sensor.set_pixformat(Sensor.YUV420SP, chn=CAM_CHN_ID_0)

            self.encoder = venc_mod.Encoder()
            self.encoder.SetOutBufs(self.venc_chn, 8, self.width, self.height)
            bind_info = sensor.bind_info(x=0, y=0, chn=CAM_CHN_ID_0)
            self.venc_link = MediaManager.link(
                bind_info["src"],
                (self.mods["VIDEO_ENCODE_MOD_ID"], self.mods["VENC_DEV_ID"], self.venc_chn),
            )
            return True
        except Exception as exc_prep:
            print("[WARN] Khong khoi tao duoc VENC link truoc MediaManager.init:", exc_prep)
            self.venc_link = None
            self.encoder = None
            return False

    def start_after_media_init(self):
        """Gọi SAU MediaManager.init() & sensor.run(): bật kênh H.264 VENC + khởi chạy RTSP Server thread."""
        if self.encoder is None or self.mods is None:
            return False
        try:
            venc_mod = self.mods["venc"]
            mm_mod = self.mods["mm"]
            ChnAttrStr = venc_mod.ChnAttrStr
            # BẮT BUỘC dùng H264_PROFILE_MAIN trên CanMV K230 v1.8 (H264_PROFILE_BASELINE sinh PPS lỗi 6848e3c8 khiến FFmpeg báo non-existing PPS 0!)
            px = self.width * self.height
            if px <= 512 * 288:
                eff_bitrate = RTSP_BITRATE_KBPS
            elif px <= 640 * 480:
                eff_bitrate = max(RTSP_BITRATE_KBPS, 750)
            else:
                eff_bitrate = max(RTSP_BITRATE_KBPS, 1200)
            chn_attr = None
            for kw_try in (
                {"bit_rate": eff_bitrate},
                {},
            ):
                try:
                    chn_attr = ChnAttrStr(
                        self.encoder.PAYLOAD_TYPE_H264,
                        self.encoder.H264_PROFILE_MAIN,
                        self.width,
                        self.height,
                        **kw_try,
                    )
                    break
                except TypeError:
                    chn_attr = None
            if chn_attr is None:
                chn_attr = ChnAttrStr(
                    self.encoder.PAYLOAD_TYPE_H264,
                    self.encoder.H264_PROFILE_MAIN,
                    self.width,
                    self.height,
                )
            self.encoder.Create(self.venc_chn, chn_attr)

            self.rtsp_srv = mm_mod.rtsp_server()
            self.rtsp_srv.rtspserver_init(self.port)
            video_type = mm_mod.multi_media_type.media_h264
            self.rtsp_srv.rtspserver_createsession(self.session_name, video_type, False)
            self.rtsp_srv.rtspserver_start()

            self.encoder.Start(self.venc_chn)
            self.running = True
            self.thread_exited = False
            self.active = True
            self.mods["_thread"].start_new_thread(self._pump_loop, ())
            print("[K230-RTSP] Hardware H.264 RTSP Server ACTIVE:", self.rtsp_url)
            return True
        except Exception as exc_st:
            print("[WARN] Loi khoi chay RTSP H.264 Server:", exc_st)
            self.stop()
            return False

    def _pump_loop(self):
        venc_mod = self.mods["venc"]
        uctypes_mod = self.mods["uctypes"]
        StreamData = venc_mod.StreamData
        stream_data = StreamData()
        prev_pts_ms = -1
        try:
            while self.running:
                try:
                    try:
                        ret = self.encoder.GetStream(self.venc_chn, stream_data, 200)
                    except TypeError:
                        ret = self.encoder.GetStream(self.venc_chn, stream_data)
                    if ret is not None and isinstance(ret, int) and ret < 0:
                        if hasattr(time, "sleep_ms"):
                            time.sleep_ms(4)
                        continue
                    try:
                        if CONTROL_STATE["stream"] and (self.rtsp_srv is not None or self.cloud_pusher is not None):
                            pts_ms = time.ticks_ms() if hasattr(time, "ticks_ms") else int(time.time() * 1000)
                            if prev_pts_ms >= 0:
                                pts_gap = time.ticks_diff(pts_ms, prev_pts_ms) if hasattr(time, "ticks_diff") else (pts_ms - prev_pts_ms)
                            else:
                                pts_gap = 0
                            prev_pts_ms = pts_ms
                            p_cnt = int(stream_data.pack_cnt)
                            frame_chunks = [] if self.cloud_pusher is not None else None
                            for p_i in range(p_cnt):
                                p_sz = int(stream_data.data_size[p_i])
                                if p_sz > 0:
                                    pkt = bytes(uctypes_mod.bytearray_at(stream_data.data[p_i], p_sz))
                                    if self.rtsp_srv is not None:
                                        self.rtsp_srv.rtspserver_sendvideodata(self.session_name, pkt, p_sz, pts_ms)
                                    if frame_chunks is not None:
                                        frame_chunks.append(pkt)
                            if frame_chunks:
                                self.cloud_pusher.send_h264_frame(b"".join(frame_chunks), dropped_gap=(pts_gap > 55))
                            self.frames_sent += 1
                    finally:
                        self.encoder.ReleaseStream(self.venc_chn, stream_data)
                except Exception:
                    if hasattr(time, "sleep_ms"):
                        time.sleep_ms(8)
        finally:
            self.thread_exited = True

    def pop_frame_count(self):
        cnt = self.frames_sent
        self.frames_sent = 0
        return cnt

    def stop(self):
        self.running = False
        self.active = False
        for _ in range(35):
            if self.thread_exited:
                break
            if hasattr(time, "sleep_ms"):
                time.sleep_ms(10)
            else:
                time.sleep(0.01)
        if self.encoder is not None and self.venc_chn is not None:
            try:
                self.encoder.Stop(self.venc_chn)
            except Exception:
                pass
        if self.venc_link is not None:
            try:
                del self.venc_link
            except Exception:
                pass
            self.venc_link = None
        if self.encoder is not None and self.venc_chn is not None:
            try:
                self.encoder.Destroy(self.venc_chn)
            except Exception:
                pass
        self.encoder = None
        if self.rtsp_srv is not None:
            try:
                self.rtsp_srv.rtspserver_stop()
            except Exception:
                pass
            try:
                self.rtsp_srv.rtspserver_deinit()
            except Exception:
                pass
            self.rtsp_srv = None
        if self.cloud_pusher is not None:
            try:
                self.cloud_pusher.close()
            except Exception:
                pass
            self.cloud_pusher = None


def run_pc_edge_telemetry_simulation(server_url, mode="stream_and_telemetry", fps=15, duration_sec=0):
    """
    Chế độ giả lập luồng Edge AI của CanMV K230 Mini ngay trên máy tính Windows/Linux:
      - `stream_and_telemetry`: Chạy song song 2 luồng độc lập:
          (1) Luồng Stream Hình Ảnh (MJPEG frame relay -> `/api/k230/push_frame`)
          (2) Luồng Dữ Liệu Số KPU (`vehicles` + `slots` có xe & ô trống -> `/api/k230/telemetry`)
      - `telemetry_only` / `hybrid_event`: Tương thích đầy đủ với các chế độ cũ.
    """
    import threading as _threading
    from pathlib import Path as _Path

    engine = K230InterleavedEdgeEngine(width=1280, height=720, slot_interval_sec=3.0)
    print("=" * 78)
    print(f"  [CANMV K230 MINI — DUAL-CHANNEL STREAM + DIGITAL TELEMETRY] Mode = {mode.upper()}")
    print(f"  * Luồng Dữ liệu số KPU : {server_url}/api/k230/telemetry")
    if mode == "stream_and_telemetry":
        print(f"  * Luồng Stream Video   : {server_url}/api/k230/push_frame -> /api/k230/stream.mjpg")
    print(f"  * Lập lịch xen kẽ KPU  : Car Model @ {fps} FPS | Slot 3-Class Model @ mỗi 3.0s")
    print("=" * 78)

    stop_evt = _threading.Event()
    shared_vehicles_ref = {"vehicles": []}
    CONTROL_STATE["stream"], CONTROL_STATE["telemetry"] = mode_to_flags(mode)
    CONTROL_STATE["version"] = 0

    def _video_stream_worker():
        try:
            import cv2 as _cv2
            import numpy as _np_v
        except ImportError:
            return
        root_dir = _Path(__file__).resolve().parent.parent
        sample_imgs = sorted((root_dir / "5_DATASETS/datasets/fpv_parking/images/val").glob("*.jpg"))
        base_bgr = None
        if sample_imgs:
            try:
                raw = _cv2.imdecode(_np_v.fromfile(str(sample_imgs[0]), dtype=_np_v.uint8), _cv2.IMREAD_COLOR)
                if raw is not None:
                    base_bgr = _cv2.resize(raw, (STREAM_WIDTH, STREAM_HEIGHT), interpolation=_cv2.INTER_AREA)
            except Exception:
                base_bgr = None
        v_interval = 1.0 / max(1, min(24, int(fps)))
        v_seq = 0
        while not stop_evt.is_set():
            if not CONTROL_STATE["stream"]:
                stop_evt.wait(0.25)
                continue
            vt0 = time.time()
            v_seq += 1
            if base_bgr is not None:
                frm = base_bgr.copy()
            else:
                frm = _np_v.full((STREAM_HEIGHT, STREAM_WIDTH, 3), (176, 178, 180), dtype=_np_v.uint8)
                for sx in range(80, 560, 60):
                    _cv2.line(frm, (sx, 95), (sx, 180), (242, 242, 242), 2)
                    _cv2.line(frm, (sx - 10, 95), (sx + 10, 95), (242, 242, 242), 2)
                for v_item in shared_vehicles_ref.get("vehicles", []):
                    bx = v_item.get("bbox", [0, 0, 0, 0])
                    vx1 = int(bx[0] * (STREAM_WIDTH / 1280.0))
                    vy1 = int(bx[1] * (STREAM_HEIGHT / 720.0))
                    vx2 = int(bx[2] * (STREAM_WIDTH / 1280.0))
                    vy2 = int(bx[3] * (STREAM_HEIGHT / 720.0))
                    _cv2.rectangle(frm, (vx1, vy1), (vx2, vy2), (55, 75, 195), -1)
            ok_j, enc_j = _cv2.imencode(".jpg", frm, [int(_cv2.IMWRITE_JPEG_QUALITY), 72])
            if ok_j:
                try:
                    post_json_to_web_server(
                        server_url,
                        "/api/k230/push_frame",
                        {
                            "jpeg_base64": base64.b64encode(enc_j.tobytes()).decode("ascii"),
                            "width": STREAM_WIDTH,
                            "height": STREAM_HEIGHT,
                            "timestamp_ms": round(vt0 * 1000.0, 1),
                        },
                    )
                except Exception:
                    pass
            v_dt = time.time() - vt0
            if v_dt < v_interval:
                stop_evt.wait(max(0.005, v_interval - v_dt))

    _threading.Thread(target=_video_stream_worker, name="k230-sim-video-stream", daemon=True).start()

    # Khởi tạo 8 ô đỗ chuẩn từ mẫu 3-class primitives
    base_corners = [
        [170, 250, 186, 266, 0.92], [290, 250, 306, 266, 0.91],
        [410, 250, 426, 266, 0.90], [530, 250, 546, 266, 0.93],
        [650, 250, 666, 266, 0.89], [770, 250, 786, 266, 0.91],
        [890, 250, 906, 266, 0.90], [1010, 250, 1026, 266, 0.88],
    ]
    base_hlines = [[160, 210, 1060, 224, 0.89], [150, 355, 1050, 370, 0.87]]
    base_vlines = [[x[0], 215, x[2], 360, 0.86] for x in base_corners]

    t_start = time.time()
    last_snapshot_ts = 0.0
    last_ctrl_poll = 0.0
    frame_id = 0
    interval = 1.0 / max(1, int(fps))

    while True:
        t0 = time.time()
        elapsed = t0 - t_start
        if duration_sec > 0 and elapsed >= duration_sec:
            break
        if t0 - last_ctrl_poll >= CONTROL_POLL_SEC:
            last_ctrl_poll = t0
            fetch_control_from_web_server(server_url)
        if not CONTROL_STATE["telemetry"]:
            time.sleep(0.20)
            continue
        frame_id += 1

        if engine.should_run_slot_model(t0):
            engine.update_slot_layout(base_corners, base_hlines, base_vlines, t0)

        # Mô phỏng 5 xe đang đỗ cố định + 1 xe đang di chuyển vào/ra ô đỗ P-04
        moving_Phase = math.sin(elapsed * 0.9)
        car4_y = 225.0 if moving_Phase > 0.0 else 430.0
        vehicles = [
            {"vehicle_id": 1, "class_name": "car", "confidence": 0.93, "bbox": [125.0, 200.0, 215.0, 340.0]},
            {"vehicle_id": 2, "class_name": "car", "confidence": 0.91, "bbox": [365.0, 200.0, 455.0, 340.0]},
            {"vehicle_id": 3, "class_name": "car", "confidence": 0.89, "bbox": [485.0, round(car4_y, 1), 575.0, round(car4_y + 135.0, 1)]},
            {"vehicle_id": 4, "class_name": "car", "confidence": 0.92, "bbox": [725.0, 200.0, 815.0, 340.0]},
            {"vehicle_id": 5, "class_name": "car", "confidence": 0.90, "bbox": [965.0, 200.0, 1055.0, 340.0]},
        ]
        shared_vehicles_ref["vehicles"] = vehicles

        slot_ran_this_tick = (engine.last_slot_update_ts == t0)
        kpu_ms = 14.2 if slot_ran_this_tick else 7.8
        packet = engine.step_car_and_occupancy(
            vehicles=vehicles,
            frame_id=frame_id,
            timestamp_ms=elapsed * 1000.0,
            kpu_exec_ms=kpu_ms,
            mode=mode,
        )
        if frame_id > 0 and (frame_id % 120 == 0):
            packet["patrol_lap"] = engine.patrol_acc.build_summary(
                lap_complete=True, trigger_reason="k230_sim_lap_complete"
            )
            packet["patrol_lap_complete"] = True
            engine.patrol_acc.reset()

        # Trong chế độ telemetry_only: tuyệt đối không gửi ảnh (0 byte ảnh)
        # Trong chế độ hybrid_event: chỉ gửi kèm snapshot khi có sự kiện đổi trạng thái ô đỗ hoặc mỗi 2.5s
        include_snapshot = False
        if mode == "hybrid_event" and (packet["state_changed"] or (t0 - last_snapshot_ts >= SNAPSHOT_HEARTBEAT_SEC)):
            include_snapshot = True
            last_snapshot_ts = t0
        packet["snapshot_attached"] = include_snapshot

        try:
            resp, sent_bytes = post_json_to_web_server(server_url, "/api/k230/telemetry", packet)
            if frame_id % max(1, int(fps)) == 1 or packet["state_changed"]:
                c = packet["counts"]
                ratio_s = packet["kpu_metrics"]["interleaved_ratio"]
                print(
                    "[K230 Edge #%04d] Mode=%s | Payload=%.2f KB | KPU=%.1fms (Ratio %s) | Slots=%d (Có xe=%d, Trống=%d) | Changed=%s"
                    % (frame_id, mode, sent_bytes / 1024.0, kpu_ms, ratio_s, c["visible_slots"], c["occupied_confirmed"], c["free_confirmed"], packet["state_changed"])
                )
        except Exception as e:
            print(f"[WARN] Không kết nối được Web Server ({server_url}): {e}")

        dt = time.time() - t0
        if dt < interval:
            time.sleep(max(0.002, interval - dt))
    stop_evt.set()


_K230_BOOT_T0_MS = time.ticks_ms() if hasattr(time, "ticks_ms") else 0


def _k230_boot_log(msg):
    print(msg)
    if not K230_HARDWARE:
        return
    try:
        t_ms = time.ticks_diff(time.ticks_ms(), _K230_BOOT_T0_MS) if hasattr(time, "ticks_ms") else int(time.time() * 1000)
        line = "[%dms] %s\n" % (t_ms, msg)
        mode_w = "a"
        try:
            import os as _os_l
            if _os_l.stat("/sdcard/k230_boot.log")[6] > 16384:
                mode_w = "w"
        except Exception:
            pass
        f = open("/sdcard/k230_boot.log", mode_w)
        try:
            f.write(line)
        finally:
            f.close()
    except Exception:
        pass


def _is_valid_k230_ip(ip_s):
    if not ip_s:
        return False
    s = str(ip_s).strip()
    if s == "0.0.0.0" or s.startswith("127."):
        return False
    return True


def _k230_wifi_still_up():
    try:
        import network  # type: ignore
        if hasattr(network, "WLAN"):
            wlan = network.WLAN(network.STA_IF)
            if wlan.isconnected() and _is_valid_k230_ip(wlan.ifconfig()[0]):
                return True
        for iface_name in ("LAN", "USB"):
            if hasattr(network, iface_name):
                nic = getattr(network, iface_name)()
                if nic.isconnected() and _is_valid_k230_ip(nic.ifconfig()[0]):
                    return True
        return False
    except Exception:
        return True


def connect_k230_network(wait_forever=False, max_attempts=0):
    """Tự động kết nối Wi-Fi (hỗ trợ chạy nguồn UAV độc lập, thử lại liên tục tới khi nhận IP DHCP thật)."""
    try:
        import network  # type: ignore
    except ImportError:
        return None

    profiles = []
    if WIFI_SSID:
        profiles.append((WIFI_SSID, WIFI_PASSWORD))
    for item in WIFI_PROFILES:
        try:
            s_it, p_it = item[0], item[1]
            if s_it and (s_it, p_it) not in profiles:
                profiles.append((s_it, p_it))
        except Exception:
            pass

    attempt = 0
    while True:
        attempt += 1
        # 1. Thử Wi-Fi (STA_IF)
        if hasattr(network, "WLAN"):
            try:
                wlan = network.WLAN(network.STA_IF)
                wlan.active(True)
                if wlan.isconnected():
                    ip_info = wlan.ifconfig()
                    if _is_valid_k230_ip(ip_info[0]):
                        print("[K230-NET] Wi-Fi da ket noi! IP =", ip_info[0])
                        return ip_info[0]
                if profiles:
                    if hasattr(time, "sleep_ms"):
                        time.sleep_ms(400)
                    else:
                        time.sleep(0.4)
                    seen_ssids = []
                    try:
                        for ap in wlan.scan():
                            try:
                                s_name = ap[0].decode("utf-8") if isinstance(ap[0], (bytes, bytearray)) else str(ap[0])
                                if s_name and s_name not in seen_ssids:
                                    seen_ssids.append(s_name)
                            except Exception:
                                pass
                        if seen_ssids:
                            print("[K230-NET] Wi-Fi 2.4GHz quet duoc:", ", ".join(seen_ssids[:12]))
                    except Exception:
                        pass
                    ordered = [pr for pr in profiles if pr[0] in seen_ssids] + [pr for pr in profiles if pr[0] not in seen_ssids]
                    for ssid_try, pwd_try in ordered:
                        if seen_ssids and (ssid_try not in seen_ssids):
                            print("[WARN] Khong thay '%s' trong quet 2.4GHz, van thu ket noi..." % ssid_try)
                        try:
                            wlan.disconnect()
                        except Exception:
                            pass
                        if hasattr(time, "sleep_ms"):
                            time.sleep_ms(150)
                        else:
                            time.sleep(0.15)
                        print("[K230-NET] Dang ket noi Wi-Fi (lan %d): %s" % (attempt, ssid_try))
                        wlan.connect(ssid_try, pwd_try)
                        for _ in range(48):
                            if wlan.isconnected():
                                ip_info = wlan.ifconfig()
                                if _is_valid_k230_ip(ip_info[0]):
                                    _k230_boot_log("[K230-NET] Wi-Fi OK! SSID=%s | IP K230=%s" % (ssid_try, ip_info[0]))
                                    return ip_info[0]
                            if hasattr(time, "sleep_ms"):
                                time.sleep_ms(250)
                            else:
                                time.sleep(0.25)
                    _k230_boot_log("[WARN] Ket noi Wi-Fi that bai (lan %d)! Kiem tra ten/mat khau Wi-Fi (chi ho tro 2.4GHz)." % attempt)
            except Exception as exc_w:
                _k230_boot_log("[WARN] Loi Wi-Fi K230: %s" % exc_w)
        # 2. Thử cổng mạng LAN / USB-ETH nếu có
        for iface_name in ("LAN", "USB"):
            if hasattr(network, iface_name):
                try:
                    nic = getattr(network, iface_name)()
                    nic.active(True)
                    if nic.isconnected():
                        ip_info = nic.ifconfig()
                        if _is_valid_k230_ip(ip_info[0]):
                            _k230_boot_log("[K230-NET] %s OK! IP = %s" % (iface_name, ip_info[0]))
                            return ip_info[0]
                except Exception:
                    pass
        if (not profiles) or (not wait_forever and (max_attempts <= 0 or attempt >= max_attempts)):
            break
        _k230_boot_log("[K230-NET] Chua ket noi duoc Wi-Fi (lan %d), tu dong thu lai sau 2 giay..." % attempt)
        if hasattr(time, "sleep_ms"):
            time.sleep_ms(2000)
        else:
            time.sleep(2.0)

    print("[WARN] K230 chua co ket noi mang! Hay dien WIFI_SSID va WIFI_PASSWORD trong k230_local.py.")
    return None


class ParkingFcRx:
    """Passive MAVLink reader. No UART TX mapping, outbound frames or command handling."""
    # message: (CRC extra, minimum untruncated size)
    spec = {0:(50,9), 1:(124,31), 24:(24,30), 30:(39,28), 33:(104,28), 242:(104,52)}
    def __init__(self, sysid=1):
        self.sysid=sysid
        self.buf=b""
        self.uart=None
        self.samples={}

    def start(self,baud):
        try:
            from machine import FPIOA, UART
            fp=FPIOA()
            # CanMV v1.8 requires both UART2 TXD & RXD mapped in FPIOA; IO11 stays unwired and never written.
            fp.set_function(11,FPIOA.UART2_TXD)
            fp.set_function(12,FPIOA.UART2_RXD)
            self.uart=UART(UART.UART2,baud)
            _k230_boot_log("[FC RX] UART2 IO12 (TX11 idle) baud=%d SYS=%d" % (baud,self.sysid))
        except Exception as error:
            _k230_boot_log("[FC RX] UART unavailable: %s" % error)

    def poll(self,now):
        if self.uart is None:
            return
        try:
            for _ in range(6):
                n=self.uart.any() if hasattr(self.uart,"any") else 512
                if not n:
                    break
                chunk=self.uart.read(min(n,512))
                if not chunk:
                    break
                self.feed(bytes(chunk),now)
        except Exception as error:
            self.samples.clear()
            self.buf=b""
            print("[FC RX] read error",error)
            self.close()

    def close(self):
        if self.uart:
            try:
                self.uart.deinit()
            except Exception:
                pass
        self.uart=None

    def feed(self,chunk,now):
        try:
            import ustruct as st
        except ImportError:
            import struct as st
        buf=self.buf+chunk
        i=0
        while i<len(buf):
            if buf[i] not in (253,254):
                i+=1
                continue
            v2=buf[i]==253
            h=10 if v2 else 6
            if len(buf)-i<h:
                break
            n=buf[i+1]
            if v2 and buf[i+2]&254:
                i+=1
                continue
            mid=(buf[i+7]+256*buf[i+8]+65536*buf[i+9]) if v2 else buf[i+5]
            base=i+(5 if v2 else 3)
            if mid not in self.spec or buf[base]!=self.sysid or buf[base+1]!=1:
                i+=1
                continue
            extra,size=self.spec[mid]
            end=i+h+n
            after=end+2+(13 if v2 and buf[i+2]&1 else 0)
            if not n or (not v2 and n!=size):
                i+=1
                continue
            if after>len(buf):
                break
            crc=65535
            for byte in buf[i+1:end]+bytes([extra]):
                t=(crc^byte)&255
                t=(t^(t<<4))&255
                crc=(crc>>8)^(t<<8)^(t<<3)^(t>>4)
            if crc!=buf[end]+256*buf[end+1]:
                i+=1
                continue
            data=buf[i+h:end]+b"\x00"*max(0,size-n)
            i=after
            if mid==0:
                if data[5]!=3 or data[8]!=3:
                    continue
                value=(bool(data[6]&128),st.unpack("<I",data[:4])[0])
            elif mid==1:
                value=st.unpack("<H",data[14:16])[0]
            elif mid==24:
                value=(data[28],)+st.unpack("<ii",data[8:16])
            elif mid==30:
                value=st.unpack("<fff",data[4:16])
            elif mid==33:
                lat,lon,msl,rel=st.unpack("<iiii",data[4:20])
                value=(lat,lon,rel)
            else:
                value=st.unpack("<ii",data[:8])
            self.samples[mid]=(now,value)
        self.buf=buf[i:]

    def get(self,mid,now,ttl):
        entry=self.samples.get(mid)
        return entry[1] if entry and 0<=now-entry[0]<ttl else None

    def snapshot(self,now):
        hb=self.get(0,now,4)
        if not hb:
            self.samples.pop(242,None)
        gps=self.get(24,now,3) if hb else None
        pos=self.get(33,now,3) if hb else None
        home=self.get(242,now,120) if hb else None
        mv=self.get(1,now,5) if hb else None
        def valid(point):
            return point and (point[0] or point[1]) and abs(point[0])<=900000000 and abs(point[1])<=1800000000
        fix=gps and 3<=gps[0]<=8
        xy=pos if valid(pos) else (gps[1:] if gps else None)
        coords=bool(fix and valid(xy))
        rel=round(pos[2]/100) if coords and valid(pos) and valid(home) else None
        return dict(type="fc",heartbeat=bool(hb),armed=hb[0] if hb else None,
                    mode=hb[1] if hb and hb[1]<255 else None,
                    lat_e7=xy[0] if coords else None,lon_e7=xy[1] if coords else None,
                    rel_dm=int(rel) if rel is not None and -32767<=rel<=32767 else None,
                    batt_dv=int((mv+50)//100) if mv and 1000<=mv<25450 else None)

    @staticmethod
    def pack(d):
        try:
            import ustruct as st
        except ImportError:
            import struct as st
        flags=int(d["heartbeat"]) | (2 if d["armed"] else 0) | (4 if d["lat_e7"] is not None else 0)
        body=st.pack("<BBBBiihBB",170,85,4,flags,d["lat_e7"] or 0,d["lon_e7"] or 0,
                     -32768 if d["rel_dm"] is None else d["rel_dm"],d["batt_dv"] or 255,
                     255 if d["mode"] is None else d["mode"])
        return body+st.pack("<H",e01_crc16_ccitt(body))


def scan_geometry(fc, now, config):
    # Opt-in only. Nadir camera, flat ground at the home elevation.
    import math
    if not getattr(config,"SCAN_FLAT_NADIR",False):
        return None
    att=fc.get(30,now,0.6)
    pos=fc.get(33,now,1.2)
    snap=fc.snapshot(now)
    if not att or not pos or not snap["armed"] or snap["rel_dm"] is None:
        return None
    roll,pitch,yaw=att
    hfov=getattr(config,"SCAN_HFOV_DEG",0)
    offset=getattr(config,"SCAN_TOP_DEG",None)
    if not (isinstance(hfov,(int,float)) and 10<hfov<145 and isinstance(offset,(int,float)) and -360<=offset<=360):
        return None
    if not (abs(roll)<0.05236 and abs(pitch)<0.05236 and abs(yaw)<=3.15 and 30<=snap["rel_dm"]<=1500):
        return None
    span=2*(snap["rel_dm"]/10)*math.tan(hfov*math.pi/360)
    if not 2<span<500:
        return None
    return {"span_m":round(span,2),"top_deg":(yaw*180/math.pi+offset+360)%360}


def scan_frames(packet, seq):
    # 18 bytes, CRC16. Header includes the GPS for this exact scan, never reuse last FC GPS.
    try:
        import ustruct as st
    except ImportError:
        import struct as st
    fc=packet.get("fc_monitor") or {}
    if not fc.get("heartbeat") or fc.get("lat_e7") is None or fc.get("lon_e7") is None:
        return
    if not packet.get("scene_guard",{}).get("is_parking_lot",False) or packet.get("detector_ok") is not True:
        return
    items=packet.get("vehicles",[])
    if len(items)>64 or packet.get("width")!=640 or packet.get("height")!=360:
        return
    geo=packet.get("scan_geo") or {}
    def seal(body):
        return body+st.pack("<H",e01_crc16_ccitt(body))
    def norm(x):
        return max(0,min(255,int(round(x*255))))
    yield seal(st.pack("<BBBBBiiBH",170,85,5,seq,len(items),fc["lat_e7"],fc["lon_e7"],
                       round(geo.get("top_deg",0)*256/360)%256,round(geo.get("span_m",0)*10)))
    for start in range(0,len(items),2):
        body=bytes([170,85,6,seq,start,len(items)])
        for v in items[start:start+2]:
            l,t,r,b=v["bbox"]
            body+=bytes([norm(l/640),norm(t/360),norm(r/640),norm(b/360),norm(v["confidence"])])
        yield seal(body+bytes(16-len(body)))


class ParkingUplink:
    """Camera thread owns RF. The network thread takes only the latest snapshots."""
    def __init__(self, url, key, mirror_url="", mirror_key=""):
        self.url, self.key = (url or "").strip().rstrip("/"), key
        m_url = (mirror_url or "").strip().rstrip("/")
        if m_url == self.url:
            m_url = ""
        self.mirror_url = m_url
        self.mirror_key = (mirror_key or "").strip() or key
        self.live = True
        self.online = False
        self.mirror_online = False
        self.jpeg = self.stats = None
        self.mirror_jpeg = self.mirror_stats = None
        self.fc = None
        self.scan_seq=0
        self.next_rf = 0
        self.next_log = 0
        self.failed = 0

    def publish(self, packet, now, radio):
        if self.fc:
            packet["fc_monitor"]=self.fc.snapshot(now)
            packet["scan_geo"]=scan_geometry(self.fc,now,_local)
        if radio and radio.ready and now >= self.next_rf:
            self.next_rf = now + RF_E01_LIVE_INTERVAL_SEC
            scanning = OPERATING_MODE=="parking_rf" or not (CONTROL_STATE["stream"] or CONTROL_STATE["telemetry"])
            ok = radio.send_live(packet["patrol_lap"], duration_sec=now, scan_only=scanning)
            if self.fc:
                fc_ok=radio.send_packet_bytes(self.fc.pack(packet["fc_monitor"]))
                if now>=self.next_log:
                    print("[FC RX] heartbeat=%s E01 ACK=%s" % (packet["fc_monitor"]["heartbeat"],fc_ok))
            if ok and self.fc and packet.get("detector_ok") and getattr(_local,"RF_SCAN_ENABLED",True):
                self.scan_seq=(self.scan_seq+1)%256
                try:
                    for piece in scan_frames(packet,self.scan_seq):
                        if not radio.send_packet_bytes(piece):
                            break
                except Exception as error:
                    print("[SCAN] drop",type(error).__name__)
            if not ok:
                self.failed += 1
            if now >= self.next_log:
                self.next_log = now + 5
                print("[PARK] E01 ACK=%s failed=%d IP=%s" % (ok,self.failed,self.online))
        if self.online and CONTROL_STATE["telemetry"]:
            self.stats = packet
        if self.mirror_online and CONTROL_STATE["telemetry"]:
            self.mirror_stats = packet

    def offline(self):
        self.online = False
        self.stats = self.jpeg = None

    def offline_mirror(self):
        self.mirror_online = False
        self.mirror_stats = self.mirror_jpeg = None

    def work(self):
        raw = _KeepAliveRawStreamClient(self.url, self.key)
        is_cloud = _is_cloud_url(self.url)
        last_control = last_link = last_tel = time.ticks_ms()
        try:
            while self.live:
                try:
                    if not self.online:
                        if not connect_k230_network(wait_forever=False,max_attempts=1):
                            time.sleep_ms(2000)
                            continue
                        if not self.live:
                            break
                        # Read the server selection BEFORE queueing any video on (re)connect.
                        initial = fetch_control_from_web_server(self.url, self.key)
                        if not initial or not initial.get("control"):
                            raise OSError("cannot read parking mode")
                        apply_control_from_response(initial)
                        self.online = True
                        last_link = last_control = last_tel = time.ticks_ms()
                        print("[PARK] IP online")
                    now = time.ticks_ms()
                    if time.ticks_diff(now,last_link) >= 1500:
                        last_link = now
                        if not _k230_wifi_still_up():
                            raise OSError("network disconnected")
                    did_io = False
                    frame = self.jpeg
                    if frame is not None and CONTROL_STATE["stream"] and self.live:
                        raw.push_jpeg(frame)
                        if self.jpeg is frame:
                            self.jpeg = None
                        did_io = True
                    packet = self.stats
                    tel_due = (not is_cloud) or (not self.mirror_url) or bool(packet and packet.get("state_changed")) or (time.ticks_diff(time.ticks_ms(), last_tel) >= 500)
                    if packet is not None and CONTROL_STATE["telemetry"] and tel_due:
                        post_json_to_web_server(self.url,"/api/k230/telemetry",packet,self.key)
                        if self.stats is packet:
                            self.stats = None
                        last_control = last_tel = time.ticks_ms()
                        did_io = True
                    if time.ticks_diff(time.ticks_ms(),last_control) >= 2500:
                        last_control = time.ticks_ms()
                        fetch_control_from_web_server(self.url, self.key)
                    if not CONTROL_STATE["stream"]:
                        self.jpeg = None
                        raw.close()
                    if not CONTROL_STATE["telemetry"]:
                        self.stats = None
                    time.sleep_ms(1 if did_io else 5)
                except Exception as err:
                    self.offline()
                    raw.close()
                    print("[PARK] IP retry, E01 independent",type(err).__name__)
                    time.sleep_ms(2000)
        finally:
            self.offline()
            raw.close()

    def work_mirror(self):
        mirror_raw = _KeepAliveRawStreamClient(self.mirror_url, self.mirror_key)
        last_control = last_link = time.ticks_ms()
        try:
            while self.live:
                try:
                    if not self.mirror_online:
                        if self.url and self.key:
                            if not _k230_wifi_still_up():
                                time.sleep_ms(500)
                                continue
                        elif not connect_k230_network(wait_forever=False,max_attempts=1):
                            time.sleep_ms(2000)
                            continue
                        if not self.live:
                            break
                        initial = fetch_control_from_web_server(self.mirror_url, self.mirror_key)
                        if not initial or not initial.get("control"):
                            raise OSError("cannot read mirror parking mode")
                        if not self.online:
                            apply_control_from_response(initial)
                        self.mirror_online = True
                        last_link = last_control = time.ticks_ms()
                        print("[PARK] Mirror IP online")
                    now = time.ticks_ms()
                    if time.ticks_diff(now,last_link) >= 1500:
                        last_link = now
                        if not _k230_wifi_still_up():
                            raise OSError("network disconnected")
                    did_io = False
                    frame = self.mirror_jpeg
                    if frame is not None and CONTROL_STATE["stream"] and self.live:
                        mirror_raw.push_jpeg(frame)
                        if self.mirror_jpeg is frame:
                            self.mirror_jpeg = None
                        did_io = True
                    packet = self.mirror_stats
                    if packet is not None and CONTROL_STATE["telemetry"]:
                        post_json_to_web_server(self.mirror_url,"/api/k230/telemetry",packet,self.mirror_key)
                        if self.mirror_stats is packet:
                            self.mirror_stats = None
                        last_control = time.ticks_ms()
                        did_io = True
                    if (not self.online) and time.ticks_diff(time.ticks_ms(),last_control) >= 2500:
                        last_control = time.ticks_ms()
                        fetch_control_from_web_server(self.mirror_url, self.mirror_key)
                    if not CONTROL_STATE["stream"]:
                        self.mirror_jpeg = None
                        mirror_raw.close()
                    if not CONTROL_STATE["telemetry"]:
                        self.mirror_stats = None
                    time.sleep_ms(1 if did_io else 5)
                except Exception as err:
                    self.offline_mirror()
                    mirror_raw.close()
                    print("[PARK] Mirror retry:",type(err).__name__)
                    time.sleep_ms(3000)
        finally:
            self.offline_mirror()
            mirror_raw.close()

    def start(self):
        if OPERATING_MODE == "parking_rf" or not ((self.url and self.key) or (self.mirror_url and self.mirror_key)):
            print("[PARK] RF only")
            return
        try:
            import _thread
            if self.url and self.key:
                _thread.start_new_thread(self.work, ())
            if self.mirror_url and self.mirror_key:
                _thread.start_new_thread(self.work_mirror, ())
        except Exception as err:
            print("[PARK] No network thread, RF only:",err)


def run_mavlink_only():
    """Use UART and Wi-Fi without starting the camera, KPU, or background threads."""
    if not WEB_SERVER_URL or not DEVICE_KEY:
        raise ValueError("Configure k230_local.py first")
    if not connect_k230_network(wait_forever=True):
        raise RuntimeError("Wi-Fi unavailable")
    bridge = _K230MavlinkWsBridge(WEB_SERVER_URL, DEVICE_KEY, BOARD_ID)
    if not bridge.uart_ok:
        raise RuntimeError("UART unavailable")
    last = time.ticks_ms()
    try:
        while True:
            bridge.step()
            if time.ticks_diff(time.ticks_ms(), last) >= 5000:
                last = time.ticks_ms()
                if not _k230_wifi_still_up():
                    return
                print("[K230-MAV] UART detected=%s WS=%s FC->web=%d web->FC=%d" % (
                    bridge.seen_mavlink, bridge.sock is not None, bridge.tx_packets, bridge.rx_packets))
            time.sleep_ms(5)
    finally:
        bridge.close()
        if hasattr(bridge.uart, "deinit"):
            bridge.uart.deinit()


def run_k230_mini_onboard():
    if OPERATING_MODE == "mavlink_only":
        return run_mavlink_only()
    if not K230_HARDWARE:
        print("[INFO] Đang chạy trên máy tính (không phải firmware CanMV K230). Chuyển sang chế độ giả lập Edge AI...")
        run_pc_edge_telemetry_simulation(WEB_SERVER_URL, mode=OPERATING_MODE, fps=15, duration_sec=5)
        return

    if MAVLINK_BRIDGE_ENABLED and (not WEB_SERVER_URL or not DEVICE_KEY):
        _k230_boot_log("[K230-MAV] Disabled. Configure WEB_SERVER_URL and DEVICE_KEY in k230_local.py")
    _k230_boot_log("[K230-BOOT] Khoi dong D-SMART-PARK | Mode=%s | Stream=%dx%d | AI=%dx%d" % (
        OPERATING_MODE, RTSP_WIDTH, RTSP_HEIGHT, AI_WIDTH, AI_HEIGHT
    ))

    if STANDALONE_BOOT_DELAY_MS > 0:
        if hasattr(time, "sleep_ms"):
            time.sleep_ms(STANDALONE_BOOT_DELAY_MS)
        else:
            time.sleep(STANDALONE_BOOT_DELAY_MS / 1000.0)

    board_ip = None if PARKING_LINK else connect_k230_network(
        wait_forever=(STANDALONE_RETRY_WIFI and not RF_E01_ENABLED),
        max_attempts=(3 if RF_E01_ENABLED else 0),
    )

    # Dọn dẹp trạng thái cũ nếu lần chạy trước chưa kịp giải phóng sensor
    try:
        gc.collect()
    except Exception:
        pass

    sensor = None
    def _init_k230_sensor():
        errs = []
        for sid in (2, 1, 0):
            try:
                s_obj = Sensor(id=sid, width=1280, height=720, fps=30)
                _k230_boot_log("[K230-CAM] Tim thay camera CSI id=%d (1280x720@30)" % sid)
                return s_obj
            except Exception as e1:
                try:
                    s_obj = Sensor(id=sid, width=1280, height=720)
                    _k230_boot_log("[K230-CAM] Tim thay camera CSI id=%d (1280x720)" % sid)
                    return s_obj
                except Exception as e2:
                    errs.append("id=%d:%s" % (sid, e2))
        raise OSError("Khong tim thay camera CSI (%s)" % "; ".join(errs))
    try:
        # Giữ nguyên cảm biến đầu vào 1280x720@30fps cho chất lượng thu ảnh tối ưu
        sensor = _init_k230_sensor()
    except OSError as exc_s:
        if "already inited" in str(exc_s):
            try:
                MediaManager.deinit()
            except Exception:
                pass
            try:
                sensor = _init_k230_sensor()
            except OSError:
                _k230_boot_log("[LOI K230] Cam bien dang bi giu tu lan chay truoc (sensor already inited).")
                print("-> Hay bam Tools -> Reset CanMV Cam (hoac bam nut RST tren mach) 1 lan, roi bam Run lai!")
                return
        else:
            raise

    rtsp_streamer = None
    media_ready = False
    want_rtsp = bool(USE_RTSP_STREAM and board_ip and OPERATING_MODE in ("stream_and_telemetry", "raw_mjpeg"))

    try:
        if want_rtsp:
            rtsp_candidates = []
            for wh_cand in ((RTSP_WIDTH, RTSP_HEIGHT), (640, 384), (256, 256), (1280, 720)):
                if wh_cand not in rtsp_candidates:
                    rtsp_candidates.append(wh_cand)
            for (cand_w, cand_h) in rtsp_candidates:
                cand_rtsp = K230HardwareRtspStreamer(
                    board_ip=board_ip,
                    width=cand_w,
                    height=cand_h,
                    port=RTSP_PORT,
                    session_name=RTSP_SESSION_NAME,
                )
                if not cand_rtsp.can_use_rtsp():
                    break
                try:
                    sensor.reset()
                    if not cand_rtsp.prepare_before_media_init(sensor):
                        raise RuntimeError("prepare_before_media_init failed")
                    if OPERATING_MODE != "raw_mjpeg":
                        # Kênh 2 xuất thẳng RGBP888 planar (3 x 360 x 640) cho AI2D -> KPU độc lập hoàn toàn với VENC RTSP!
                        sensor.set_framesize(width=AI_WIDTH, height=AI_HEIGHT, chn=CAM_CHN_ID_2)
                        sensor.set_pixformat(Sensor.RGBP888, chn=CAM_CHN_ID_2)
                    MediaManager.init()
                    sensor.run()
                    if not cand_rtsp.start_after_media_init():
                        raise RuntimeError("start_after_media_init failed")
                    rtsp_streamer = cand_rtsp
                    media_ready = True
                    _k230_boot_log("[K230-RTSP] Chon do phan giai stream %dx%d OK -> %s" % (
                        cand_rtsp.width, cand_rtsp.height, cand_rtsp.rtsp_url
                    ))
                    break
                except Exception as exc_rc:
                    _k230_boot_log("[WARN] VENC/VICAP khong ho tro %dx%d (%s) -> thu muc ke tiep..." % (
                        cand_w, cand_h, exc_rc
                    ))
                    try:
                        cand_rtsp.stop()
                    except Exception:
                        pass
                    try:
                        sensor.stop()
                    except Exception:
                        pass
                    try:
                        MediaManager.deinit()
                    except Exception:
                        pass

        if not media_ready:
            mjpeg_candidates = []
            for wh_fb in ((STREAM_WIDTH, STREAM_HEIGHT), (320, 240), (640, 360)):
                if wh_fb not in mjpeg_candidates:
                    mjpeg_candidates.append(wh_fb)
            sensor.reset()
            fb_ok = False
            for (fb_w, fb_h) in mjpeg_candidates:
                try:
                    sensor.set_framesize(width=fb_w, height=fb_h, chn=CAM_CHN_ID_0)
                    sensor.set_pixformat(Sensor.RGB565, chn=CAM_CHN_ID_0)
                    fb_ok = True
                    _k230_boot_log("[K230-MJPEG] Fallback RGB565 stream %dx%d" % (fb_w, fb_h))
                    break
                except Exception:
                    pass
            if not fb_ok:
                sensor.set_framesize(width=640, height=360, chn=CAM_CHN_ID_0)
                sensor.set_pixformat(Sensor.RGB565, chn=CAM_CHN_ID_0)
            if OPERATING_MODE != "raw_mjpeg":
                # Kênh 2 xuất thẳng RGBP888 planar (3 x 360 x 640) cho AI2D -> KPU độc lập hoàn toàn với VENC RTSP!
                sensor.set_framesize(width=AI_WIDTH, height=AI_HEIGHT, chn=CAM_CHN_ID_2)
                sensor.set_pixformat(Sensor.RGBP888, chn=CAM_CHN_ID_2)
            MediaManager.init()
            sensor.run()

        _run_k230_capture_loop(sensor, rtsp_streamer=rtsp_streamer, board_ip=board_ip)
    finally:
        if rtsp_streamer is not None:
            try:
                rtsp_streamer.stop()
            except Exception:
                pass
        if sensor is not None:
            try:
                sensor.stop()
            except Exception:
                pass
        for cli_ka in list(_JSON_KA_POOL.values()):
            try:
                cli_ka.close()
            except Exception:
                pass
        _JSON_KA_POOL.clear()
        try:
            MediaManager.deinit()
        except Exception:
            pass


def _announce_k230_rtsp_to_server(rtsp_streamer, board_ip, server_url=None):
    if rtsp_streamer is None or not rtsp_streamer.active:
        return False
    target_srv = server_url or WEB_SERVER_URL
    try:
        post_json_to_web_server(
            target_srv,
            "/api/k230/register_rtsp",
            {
                "board_id": BOARD_ID,
                "board_ip": board_ip or "",
                "rtsp_url": rtsp_streamer.rtsp_url,
                "width": rtsp_streamer.width,
                "height": rtsp_streamer.height,
                "codec": "H264",
            },
        )
        print("[K230-RTSP] Da dang ky RTSP thanh cong voi Web Server:", target_srv)
        return True
    except Exception as exc_reg:
        print("[WARN] Chua dang ky duoc RTSP voi %s: %s" % (target_srv, exc_reg))
        return False


def _run_k230_capture_loop(sensor, rtsp_streamer=None, board_ip=None):
    rtsp_active = bool(rtsp_streamer is not None and rtsp_streamer.active)

    if OPERATING_MODE == "raw_mjpeg" and not rtsp_active:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("0.0.0.0", STREAM_PORT))
        srv.listen(2)
        print("[CanMV K230 Mini] MJPEG 60FPS Server dang chay tai: http://0.0.0.0:%d/stream.mjpeg" % STREAM_PORT)
        while True:
            client = None
            try:
                client, _ = srv.accept()
                client.settimeout(3.0)
                _ = client.recv(512)
                header = "HTTP/1.1 200 OK\r\nContent-Type: multipart/x-mixed-replace; boundary=frame\r\nCache-Control: no-store, no-cache, must-revalidate\r\nAccess-Control-Allow-Origin: *\r\nConnection: close\r\n\r\n"
                client.send(header.encode("ascii"))
                frame_idx = 0
                while True:
                    img = sensor.snapshot(chn=CAM_CHN_ID_0)
                    jpg = img.to_jpeg(quality=JPEG_QUALITY)
                    jpg_bytes = jpg.bytearray()
                    part_hdr = ("--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(jpg_bytes)).encode("ascii")
                    client.send(part_hdr)
                    client.send(jpg_bytes)
                    client.send(b"\r\n")
                    frame_idx += 1
                    if frame_idx % 60 == 0:
                        gc.collect()
            except Exception:
                pass
            finally:
                if client is not None:
                    try:
                        client.close()
                    except Exception:
                        pass
    elif OPERATING_MODE == "raw_mjpeg" and rtsp_active:
        CONTROL_STATE["stream"], CONTROL_STATE["telemetry"] = True, False
        _announce_k230_rtsp_to_server(rtsp_streamer, board_ip)
        print("[CanMV K230 Mini] RTSP-Only H.264 dang phat tai:", rtsp_streamer.rtsp_url)
        t_boot_r = time.ticks_ms() if hasattr(time, "ticks_ms") else int(time.time() * 1000)
        last_ctrl_r = -10.0
        last_reg_r = 0.0
        fps_t0_r = 0.0
        while True:
            now_ms_r = float(time.ticks_diff(time.ticks_ms(), t_boot_r)) if hasattr(time, "ticks_ms") else 0.0
            now_sec_r = now_ms_r / 1000.0
            if now_sec_r - last_ctrl_r >= CONTROL_POLL_SEC:
                last_ctrl_r = now_sec_r
                fetch_control_from_web_server(WEB_SERVER_URL)
            if now_sec_r - last_reg_r >= 5.0:
                last_reg_r = now_sec_r
                _announce_k230_rtsp_to_server(rtsp_streamer, board_ip)
            if now_sec_r - fps_t0_r >= 2.0:
                sent_n = rtsp_streamer.pop_frame_count()
                real_fps = sent_n / max(0.1, now_sec_r - fps_t0_r)
                fps_t0_r = now_sec_r
                print("[K230-RTSP] H264=%.1f FPS (%s) | Stream=%s" % (
                    real_fps, rtsp_streamer.rtsp_url, "ON" if CONTROL_STATE["stream"] else "OFF"
                ))
            if hasattr(time, "sleep_ms"):
                time.sleep_ms(100)
            else:
                time.sleep(0.1)
    else:
        # Chế độ Edge AI chạy KPU thật trên mạch K230 Mini (stream_and_telemetry, telemetry_only, hoặc hybrid_event)
        car_runner = K230OnboardKpuRunner(
            CAR_KMODEL_PATH, num_classes=1, src_w=AI_WIDTH, src_h=AI_HEIGHT, model_size=KMODEL_INPUT_SIZE
        )
        slot_runner = K230OnboardKpuRunner(
            SLOT_3CLASS_KMODEL_PATH, num_classes=3, src_w=AI_WIDTH, src_h=AI_HEIGHT, model_size=KMODEL_INPUT_SIZE
        )
        engine = K230InterleavedEdgeEngine(
            width=AI_WIDTH,
            height=AI_HEIGHT,
            slot_interval_sec=SLOT_UPDATE_INTERVAL_SEC,
        )

        shared_k230_http = {"jpg": b"", "json": b"{}"}
        mjpeg_srv = None
        mjpeg_clients = []
        if not PARKING_LINK and (not rtsp_active) and OPERATING_MODE != "hybrid_event" and OPERATING_MODE != "telemetry_only":
            try:
                mjpeg_srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                mjpeg_srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                mjpeg_srv.bind(("0.0.0.0", STREAM_PORT))
                mjpeg_srv.listen(3)
                mjpeg_srv.setblocking(False)
                print("[CanMV K230 Mini] Dual-Stream HTTP active: http://0.0.0.0:%d/stream.mjpeg & /telemetry" % STREAM_PORT)
            except Exception as exc_s:
                print("[WARN] Khong mo duoc cong MJPEG %d: %s" % (STREAM_PORT, exc_s))
                mjpeg_srv = None

        is_cloud_target = _is_cloud_url(WEB_SERVER_URL)
        udp_disc = _K230UdpServerDiscoverer(AUTO_DISCOVER_UDP_PORT)
        active_srv_url = WEB_SERVER_URL
        if not PARKING_LINK and not is_cloud_target and not DEVICE_KEY:
            auto_found = udp_disc.wait_once(1600)
            if auto_found and auto_found != active_srv_url:
                print("[K230-AUTO] Tu dong tim thay Web Server trong LAN:", auto_found)
                active_srv_url = auto_found

        want_cloud_push = (CLOUD_PUSH_MODE == "always") or (CLOUD_PUSH_MODE == "auto" and _is_cloud_url(active_srv_url))
        if rtsp_active and want_cloud_push:
            rtsp_streamer.cloud_pusher = _K230CloudH264WsPusher(active_srv_url, DEVICE_KEY)
            _k230_boot_log("[K230-CLOUD] Bat che do day H.264 ra Server Cloud (WS) -> %s" % active_srv_url)

        raw_stream_cli = None if PARKING_LINK else _KeepAliveRawStreamClient(active_srv_url, DEVICE_KEY)
        rf_tx = K230E01Transmitter() if RF_E01_ENABLED else None
        parking = ParkingUplink(WEB_SERVER_URL,DEVICE_KEY,MIRROR_WEB_SERVER_URL,MIRROR_DEVICE_KEY) if PARKING_LINK else None
        if parking and not (car_runner.ready and slot_runner.ready):
            raise RuntimeError("Missing parking KPU models; refusing to transmit zero counts")
        if parking and not (rf_tx and rf_tx.ready):
            print("[PARK] E01 unavailable, verify SPI pins and power")
            if OPERATING_MODE=="parking_rf":
                raise RuntimeError("RF only: no E01 detected")
        has_wifi = bool(board_ip)
        mav_bridge = _K230MavlinkWsBridge(WEB_SERVER_URL, DEVICE_KEY, BOARD_ID) if (MAVLINK_BRIDGE_ENABLED and has_wifi and WEB_SERVER_URL and DEVICE_KEY) else None
        started_mav_thr = False
        mav_stop = [False]
        if mav_bridge is not None and mav_bridge.uart_ok:
            def _mav_bridge_worker():
                while not mav_stop[0]:
                    try:
                        mav_bridge.step()
                    except Exception:
                        pass
                    if hasattr(time, "sleep_ms"):
                        time.sleep_ms(15)
                    else:
                        time.sleep(0.015)

            started_mav_thr = False
            try:
                import _thread as _uth
                _uth.start_new_thread(_mav_bridge_worker, ())
                started_mav_thr = True
            except Exception:
                pass
            if not started_mav_thr:
                try:
                    import threading as _pyth
                    _pyth.Thread(target=_mav_bridge_worker, name="k230-mav-bridge", daemon=True).start()
                    started_mav_thr = True
                except Exception:
                    _k230_boot_log("[K230-MAV] Using main loop, no threads")
        last_rf_live_sec = -10.0
        frame_idx = 0
        t_boot = time.ticks_ms() if hasattr(time, "ticks_ms") else int(time.time() * 1000)
        last_snap_sec = 0.0
        last_push_frame_sec = 0.0
        last_car_ai_sec = -10.0
        last_tel_sec = -10.0
        last_ctrl_sec = -10.0
        last_rtsp_reg_sec = -10.0
        last_wifi_retry_sec = 0.0
        net_backoff_until = 0.0
        consec_net_err = 0
        last_vehicles_out = []
        last_kpu_ms = 0.0
        video_fps_cnt = 0
        video_fps_t0 = 0.0
        CONTROL_STATE["stream"], CONTROL_STATE["telemetry"] = mode_to_flags(OPERATING_MODE)

        if parking:
            print("[PARK] Mode=%s | AI local | SPI ready=%s" % (OPERATING_MODE,bool(rf_tx and rf_tx.ready)))
        elif rtsp_active:
            if not (want_cloud_push and is_cloud_target):
                if _announce_k230_rtsp_to_server(rtsp_streamer, board_ip, active_srv_url):
                    last_rtsp_reg_sec = 0.0
            print("[CanMV K230 Mini] H.264 (%s | CloudPush=%s) + KPU Telemetry -> %s" % (
                rtsp_streamer.rtsp_url, "ON" if want_cloud_push else "OFF", active_srv_url
            ))
        else:
            print("[CanMV K230 Mini] Edge AI (%s) dang stream video + day du lieu so ve %s" % (OPERATING_MODE, active_srv_url))

        if parking:
            CONTROL_STATE.update(stream=False,telemetry=False,version=0)
            if getattr(_local,"FC_RX_ENABLED",False):
                parking.fc=ParkingFcRx(int(getattr(_local,"FC_SYSID",1)))
                parking.fc.start(int(getattr(_local,"FC_BAUD",57600)))
            parking.start()
        try:
            while True:
                if mav_bridge and mav_bridge.uart_ok and not started_mav_thr:
                    mav_bridge.step()
                frame_idx += 1
                now_ms = float(time.ticks_diff(time.ticks_ms(), t_boot)) if hasattr(time, "ticks_ms") else float(frame_idx * (1000.0 / CAR_TARGET_FPS))
                now_sec = now_ms / 1000.0

                if parking and parking.fc:
                    parking.fc.poll(now_sec)
                # Liên tục bắt UDP beacon chỉ khi đang dùng server LAN (tránh server LAN ghi đè URL Cloud!)
                new_srv = None if parking or is_cloud_target or DEVICE_KEY else udp_disc.poll()
                if new_srv and new_srv != active_srv_url:
                    print("[K230-AUTO] Chuyen Web Server tu dong sang:", new_srv)
                    active_srv_url = new_srv
                    raw_stream_cli.close()
                    raw_stream_cli = _KeepAliveRawStreamClient(active_srv_url, DEVICE_KEY)
                    if rtsp_active and rtsp_streamer.cloud_pusher is not None:
                        rtsp_streamer.cloud_pusher.update_server_url(active_srv_url)
                    net_backoff_until = 0.0
                    last_rtsp_reg_sec = -10.0
                    if rtsp_active and (not _is_cloud_url(active_srv_url)):
                        _announce_k230_rtsp_to_server(rtsp_streamer, board_ip, active_srv_url)

                stream_on = bool(CONTROL_STATE["stream"])
                tele_on = bool(CONTROL_STATE["telemetry"])

                # Chỉ hỏi GET /api/k230/control khi Telemetry chưa gửi gần đây (vì mọi gói telemetry đã trả về 'control'!)
                if has_wifi and (now_sec - last_ctrl_sec >= CONTROL_POLL_SEC) and ((not tele_on) or (now_sec - last_tel_sec >= 1.5)) and now_sec >= net_backoff_until:
                    last_ctrl_sec = now_sec
                    if fetch_control_from_web_server(active_srv_url) is None:
                        net_backoff_until = now_sec + 2.0
                        consec_net_err += 1
                    else:
                        consec_net_err = 0
                    stream_on = bool(CONTROL_STATE["stream"])
                    tele_on = bool(CONTROL_STATE["telemetry"])

                # Chỉ đăng ký RTSP Pull nội bộ khi đang dùng server LAN (Cloud dùng WebSocket Push outbound)
                if rtsp_active and stream_on and (not (want_cloud_push and is_cloud_target)) and (now_sec - last_rtsp_reg_sec >= 5.0) and now_sec >= net_backoff_until:
                    last_rtsp_reg_sec = now_sec
                    if _announce_k230_rtsp_to_server(rtsp_streamer, board_ip, active_srv_url):
                        consec_net_err = 0
                    else:
                        consec_net_err += 1

                if has_wifi and consec_net_err >= 8 and K230_HARDWARE and (not _k230_wifi_still_up()):
                    print("[K230-NET] Mat ket noi Wi-Fi! Tu dong khoi dong lai mang...")
                    return

                if not parking and (not has_wifi) and RF_E01_ENABLED and K230_HARDWARE and (now_sec - last_wifi_retry_sec >= 20.0):
                    last_wifi_retry_sec = now_sec
                    try:
                        new_ip = connect_k230_network(wait_forever=False, max_attempts=1)
                        if new_ip:
                            _k230_boot_log("[K230-NET] Wi-Fi da ket noi lai -> khoi dong lai luong stream")
                            return
                    except Exception:
                        pass

                if parking:
                    stream_on = (parking.online or parking.mirror_online) and stream_on
                    tele_on = True  # local inference continues independently of web controls
                if not stream_on and not tele_on:
                    raw_stream_cli.close()
                    if hasattr(time, "sleep_ms"):
                        time.sleep_ms(120)
                    else:
                        time.sleep(0.12)
                    continue

                # Khi RTSP phần cứng đang chạy, VENC tự động đẩy H.264 trên _thread riêng -> vòng lặp Python không cần chụp RGB565!
                img_rgb565 = None
                if parking:
                    if stream_on and now_sec-last_push_frame_sec >= 1.0/min(STREAM_MAX_FPS,20):
                        last_push_frame_sec=now_sec
                        try:
                            frame=sensor.snapshot(chn=CAM_CHN_ID_0)
                            jpeg=frame.to_jpeg(quality=JPEG_QUALITY)
                            jb=bytes(jpeg.bytearray())
                            if parking.online:
                                parking.jpeg=jb
                            if parking.mirror_online:
                                parking.mirror_jpeg=jb
                            video_fps_cnt+=1
                        except Exception as exc:
                            print("[PARK] JPEG skipped",exc)
                elif not rtsp_active:
                    img_rgb565 = sensor.snapshot(chn=CAM_CHN_ID_0) if (stream_on or OPERATING_MODE == "hybrid_event") else None

                if (not rtsp_active) and stream_on and img_rgb565 is not None:
                    jpg_obj = img_rgb565.to_jpeg(quality=JPEG_QUALITY)
                    jpg_bytes = bytes(jpg_obj.bytearray())
                    shared_k230_http["jpg"] = jpg_bytes
                    if mjpeg_srv is not None:
                        try:
                            cl, _ = mjpeg_srv.accept()
                            cl.settimeout(0.05)
                            req_raw = b""
                            try:
                                req_raw = cl.recv(256)
                            except Exception:
                                pass
                            if b"GET /telemetry" in req_raw:
                                jb = shared_k230_http["json"]
                                cl.send(
                                    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nAccess-Control-Allow-Origin: *\r\nContent-Length: "
                                    + str(len(jb)).encode("ascii")
                                    + b"\r\nConnection: close\r\n\r\n"
                                    + jb
                                )
                                cl.close()
                            else:
                                cl.send(
                                    b"HTTP/1.1 200 OK\r\nContent-Type: multipart/x-mixed-replace; boundary=frame\r\nCache-Control: no-store, no-cache\r\nAccess-Control-Allow-Origin: *\r\nConnection: close\r\n\r\n"
                                )
                                mjpeg_clients.append(cl)
                        except Exception:
                            pass
                    if mjpeg_clients:
                        part = (
                            b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                            + str(len(jpg_bytes)).encode("ascii")
                            + b"\r\n\r\n"
                            + jpg_bytes
                            + b"\r\n"
                        )
                        alive_clients = []
                        for cl in mjpeg_clients:
                            try:
                                cl.send(part)
                                alive_clients.append(cl)
                            except Exception:
                                try:
                                    cl.close()
                                except Exception:
                                    pass
                        mjpeg_clients = alive_clients

                    if has_wifi and now_sec - last_push_frame_sec >= (1.0 / STREAM_MAX_FPS) and now_sec >= net_backoff_until:
                        last_push_frame_sec = now_sec
                        try:
                            raw_stream_cli.push_jpeg(jpg_bytes)
                            video_fps_cnt += 1
                        except Exception as exc_pf:
                            print("[K230-ERR] push_raw:", exc_pf)
                            net_backoff_until = now_sec + 1.5
                elif not parking and not rtsp_active:
                    raw_stream_cli.close()

                # Chạy AI trên CAM_CHN_ID_2 (640x360 RGBP888)
                run_ai_now = tele_on and ((not parking and not stream_on) or (now_sec - last_car_ai_sec) >= CAR_AI_INTERVAL_SEC)
                if run_ai_now:
                    last_car_ai_sec = now_sec
                    rgb888p_np = sensor.snapshot(chn=CAM_CHN_ID_2).to_numpy_ref()
                    scene_guard = eval_k230_scene_guard(rgb888p_np)
                    is_parking_scene = bool(scene_guard.get("is_parking_lot", True))
                    kpu_ms_total = 0.0

                    vehicles_out = []
                    if car_runner.ready and is_parking_scene:
                        car_dets, car_ms = car_runner.infer(rgb888p_np, conf_thresh=CAR_CONF_THRESH, iou_thresh=NMS_IOU_THRESH)
                        kpu_ms_total += car_ms
                        for v_i, d in enumerate(car_dets):
                            vehicles_out.append({
                                "vehicle_id": v_i + 1,
                                "class_name": "car",
                                "confidence": round(float(d[4]), 3),
                                "bbox": [round(float(d[0]), 1), round(float(d[1]), 1), round(float(d[2]), 1), round(float(d[3]), 1)],
                            })

                    if not is_parking_scene:
                        engine.clear_slots()
                        engine.last_slot_update_ts = now_sec
                    elif slot_runner.ready and engine.should_run_slot_model(now_sec):
                        if rtsp_active and hasattr(time, "sleep_ms"):
                            time.sleep_ms(3)
                        slot_dets, slot_ms = slot_runner.infer(rgb888p_np, conf_thresh=SLOT_CONF_THRESH, iou_thresh=NMS_IOU_THRESH)
                        kpu_ms_total += slot_ms
                        c_list = [d[:5] for d in slot_dets if d[5] == 0]
                        h_list = [d[:5] for d in slot_dets if d[5] == 1]
                        v_list = [d[:5] for d in slot_dets if d[5] == 2]
                        engine.update_slot_layout(c_list, h_list, v_list, now_sec, frame_rgb888p=rgb888p_np)

                    if rtsp_active and hasattr(time, "sleep_ms"):
                        time.sleep_ms(3)

                    last_vehicles_out = _filter_k230_vehicles(vehicles_out, engine.cached_slots, AI_WIDTH, AI_HEIGHT)
                    last_kpu_ms = kpu_ms_total

                    pkt = engine.step_car_and_occupancy(
                        vehicles=last_vehicles_out,
                        frame_id=frame_idx,
                        timestamp_ms=now_ms,
                        kpu_exec_ms=last_kpu_ms,
                        mode="stream_and_telemetry" if parking else OPERATING_MODE,
                    )
                    pkt["scene_guard"] = scene_guard
                    pkt["detector_ok"] = bool(car_runner.ready and is_parking_scene)
                    if rtsp_active:
                        pkt["rtsp_url"] = rtsp_streamer.rtsp_url
                        pkt["board_ip"] = board_ip or ""
                        pkt["stream_transport"] = "rtsp_h264"
                    if not parking:
                        shared_k230_http["json"] = json.dumps(pkt).encode("utf-8")

                    if OPERATING_MODE == "hybrid_event" and (not stream_on) and img_rgb565 is not None and (pkt["state_changed"] or (now_sec - last_snap_sec >= SNAPSHOT_HEARTBEAT_SEC)):
                        jpg = img_rgb565.to_jpeg(quality=JPEG_QUALITY)
                        pkt["jpeg_base64"] = _b64_encode_ascii(bytes(jpg.bytearray()))
                        pkt["snapshot_attached"] = True
                        last_snap_sec = now_sec

                    if parking:
                        parking.publish(pkt,now_sec,rf_tx)
                    elif rf_tx is not None and rf_tx.ready and (pkt["state_changed"] or (now_sec - last_rf_live_sec) >= RF_E01_LIVE_INTERVAL_SEC):
                        last_rf_live_sec = now_sec
                        rf_tx.send_live(pkt.get("patrol_lap") or {}, duration_sec=now_sec)

                    if has_wifi and now_sec >= net_backoff_until and (
                        pkt["state_changed"] or (now_sec - last_tel_sec) >= (1.0 / TELEMETRY_MAX_HZ)
                    ):
                        last_tel_sec = now_sec
                        try:
                            post_json_to_web_server(active_srv_url, "/api/k230/telemetry", pkt)
                            consec_net_err = 0
                        except Exception as exc_tl:
                            print("[K230-ERR] telemetry:", exc_tl)
                            net_backoff_until = now_sec + 1.5
                            consec_net_err += 1
                elif parking:
                    time.sleep_ms(10)
                elif rtsp_active:
                    # Nhường CPU cho _thread VENC RTSP bơm H.264 mượt mà ở 30 FPS!
                    if hasattr(time, "sleep_ms"):
                        time.sleep_ms(12)
                    else:
                        time.sleep(0.012)

                if not parking and now_sec - video_fps_t0 >= 2.0:
                    dt_fps = max(0.1, now_sec - video_fps_t0)
                    if rtsp_active:
                        real_fps = rtsp_streamer.pop_frame_count() / dt_fps
                    else:
                        real_fps = video_fps_cnt / dt_fps
                        video_fps_cnt = 0
                    video_fps_t0 = now_sec
                    tag_p = "K230-RTSP" if rtsp_active else "K230-LIVE"
                    rtsp_info = (" (%s)" % rtsp_streamer.rtsp_url) if rtsp_active else ""
                    print("[%s] Video=%.1f FPS%s | Srv=%s | Stream=%s | So=%s | Xe=%d | CoXe=%d | Trong=%d | KPU=%.1fms" % (
                        tag_p,
                        real_fps,
                        rtsp_info,
                        active_srv_url,
                        "ON" if stream_on else "OFF",
                        "ON" if tele_on else "OFF",
                        len(last_vehicles_out),
                        sum(1 for s in engine.cached_slots if s.get("occupancy") == "occupied"),
                        sum(1 for s in engine.cached_slots if s.get("occupancy") != "occupied"),
                        last_kpu_ms,
                    ))
                if frame_idx % 240 == 0:
                    gc.collect()
        finally:
            mav_stop[0] = True
            if mav_bridge is not None:
                mav_bridge.close()
            if parking:
                parking.live=False
                if parking.fc:
                    parking.fc.close()
            if raw_stream_cli:
                raw_stream_cli.close()
            udp_disc.close()


if __name__ == "__main__":
    if "--simulate" in sys.argv:
        srv_url = WEB_SERVER_URL
        sim_mode = "stream_and_telemetry"
        sim_dur = 0
        for i, arg in enumerate(sys.argv):
            if arg == "--server" and i + 1 < len(sys.argv):
                srv_url = sys.argv[i + 1]
            elif arg == "--mode" and i + 1 < len(sys.argv):
                sim_mode = sys.argv[i + 1]
            elif arg == "--duration" and i + 1 < len(sys.argv):
                sim_dur = int(sys.argv[i + 1])
        run_pc_edge_telemetry_simulation(srv_url, mode=sim_mode, fps=15, duration_sec=sim_dur)
    else:
        if K230_HARDWARE or OPERATING_MODE == "mavlink_only":
            while True:
                try:
                    run_k230_mini_onboard()
                except KeyboardInterrupt:
                    raise
                except Exception as exc_boot:
                    _k230_boot_log("[K230-BOOT] Loi tam thoi, tu dong khoi dong lai sau 2s: %s" % exc_boot)
                if hasattr(time, "sleep_ms"):
                    time.sleep_ms(2000)
                else:
                    time.sleep(2.0)
        else:
            run_k230_mini_onboard()
