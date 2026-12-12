"""Web Integration Service & Adapter Layer for D-SMART-PARK-WEB.

Provides:
1. Single shared inference worker & session lifecycle manager (`WebDualStreamManager`)
   - Live mode (`mode="live"`): bounded queue (maxsize=1), drops stale waiting frame when busy,
     tracks dropped frames, and keeps overlay + JSON synchronized on the exact same frame.
   - Offline video review mode (`mode="offline"`): sequential timestamped processing
     (`CAP_PROP_POS_MSEC` with `frame_id / fps * 1000` fallback), safe `seek()` / `switch_source()`
     with new `stream_id` generation and stale packet rejection.
   - Safe start/stop/logout cleanup without duplicate workers or resource leaks.
2. Honest UI view-model formatter (`format_review_packet_for_ui`)
   - Preserves `dsmart.dual.review.v1` semantics (`occupancy="unknown"`, `free_confirmed=None`,
     `occupied_confirmed=None`, `alerts=[]`, `alerting_enabled=False`).
   - Displays `"Ô đỗ: hình học, chưa dùng YOLO"` when `slot_mode == "geometry"`.
   - Highlights `association_ambiguous=True` as `"Cần kiểm tra"`.
   - Preserves partial results on single-branch `degraded` status (`None` -> `"Lỗi nhánh"`).
3. Security, RBAC, RTSP credential masking & transactional config updates
   - `sanitize_source_url()`: masks `user:password@` and sensitive query params in URLs.
   - `validate_safe_source_path()`: prevents path traversal and protects preserved/system files.
   - `check_permission()`: enforces authentication and `admin` role for model/config changes.
   - `TransactionalConfigManager`: validates weights before committing and rolls back on failure.
4. Synchronized JPEG + JSON + UTF-8-BOM CSV export (`export_synchronized_bundle`)
   - Escapes CSV formula injection (`=`, `+`, `-`, `@`, `\t`, `\r`) and writes UTF-8 with BOM.
"""
from __future__ import annotations

import copy
import csv
import json
import math
import os
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp|stimeout;1500000|rw_timeout;1500000")
import re
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import cv2
import numpy as np

from dual_cli import create_pipeline, read_config, readiness
from dual_pipeline import DualParkingPipeline, render_overlay
from slot_adapter import PreservedSlotDetector
from vehicle_detector import CAR_SHA256, CAR_WEIGHT, VehicleDetector, file_sha256, validate_frame

ROOT = Path(__file__).resolve().parent

ALLOWED_MEDIA_SUFFIXES = {
    ".mp4", ".avi", ".mov", ".mkv", ".webm", ".apv",
    ".ts", ".mts", ".m2ts", ".flv", ".m4v", ".mpg", ".mpeg", ".264", ".h264", ".hevc",
    ".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff",
}


class APVStreamCapture:
    """High-speed memory-mapped fallback reader for .apv / FPV DVR / MJPEG frame streams and wrapped containers."""

    def __init__(self, file_path: Path | str, default_fps: float = 30.0):
        import mmap
        self.file_path = Path(file_path).resolve()
        self._fps = float(default_fps) if default_fps > 0 else 30.0
        self._pos_frame = 0
        self._frame_spans: list[tuple[int, int]] = []
        self._fh = None
        self._mm = None
        self._temp_path: Path | None = None
        self._delegate_cap: cv2.VideoCapture | None = None
        self._opened = False
        self._init_stream()

    def _init_stream(self) -> None:
        import mmap
        if not self.file_path.is_file() or self.file_path.stat().st_size < 16:
            return
        with self.file_path.open("rb") as _hf:
            raw_head = _hf.read(131072)
        # Check if an ISO-BMFF (ftyp/moov), RIFF (AVI), or EBML (MKV/WebM) header exists after a custom APV/DVR header
        payload_offset = -1
        target_ext = ".mp4"
        ftyp_idx = raw_head.find(b"ftyp")
        if ftyp_idx >= 4:
            payload_offset = ftyp_idx - 4
            target_ext = ".mp4"
        elif raw_head.find(b"RIFF") >= 0 and raw_head.find(b"AVI ") >= 0:
            payload_offset = raw_head.find(b"RIFF")
            target_ext = ".avi"
        elif raw_head.find(b"\x1a\x45\xdf\xa3") >= 0:
            payload_offset = raw_head.find(b"\x1a\x45\xdf\xa3")
            target_ext = ".mkv"

        if payload_offset >= 0:
            fd, tmp_name = tempfile.mkstemp(prefix="dsmart_apv_", suffix=target_ext)
            os.close(fd)
            self._temp_path = Path(tmp_name)
            with self.file_path.open("rb") as src_f, self._temp_path.open("wb") as dst_f:
                if payload_offset > 0:
                    src_f.seek(payload_offset)
                shutil.copyfileobj(src_f, dst_f, length=4 * 1024 * 1024)
            cap = cv2.VideoCapture(str(self._temp_path))
            if cap.isOpened():
                self._delegate_cap = cap
                fps_v = float(cap.get(cv2.CAP_PROP_FPS))
                if math.isfinite(fps_v) and 1.0 <= fps_v <= 240.0:
                    self._fps = fps_v
                self._opened = True
                return
            cap.release()
            self._temp_path.unlink(missing_ok=True)
            self._temp_path = None

        # Index embedded JPEG/APV frames (SOI 0xFFD8FF ... EOI 0xFFD9) using zero-copy mmap
        try:
            self._fh = self.file_path.open("rb")
            self._mm = mmap.mmap(self._fh.fileno(), 0, access=mmap.ACCESS_READ)
            # Parse optional APV header FPS hint: e.g., b"APV" followed by uint16/float fps or ASCII "FPS=60"
            if raw_head.startswith(b"APV"):
                import re as _re
                m_fps = _re.search(rb"FPS[=:](\d+(?:\.\d+)?)", raw_head[:256], _re.IGNORECASE)
                if m_fps:
                    parsed_fps = float(m_fps.group(1))
                    if 1.0 <= parsed_fps <= 240.0:
                        self._fps = parsed_fps
            pos = 0
            limit = len(self._mm)
            while pos < limit - 4:
                soi = self._mm.find(b"\xff\xd8\xff", pos)
                if soi < 0:
                    break
                eoi = self._mm.find(b"\xff\xd9", soi + 3)
                if eoi < 0:
                    break
                end_pos = eoi + 2
                if end_pos - soi >= 128:
                    self._frame_spans.append((soi, end_pos))
                pos = end_pos
            if self._frame_spans:
                self._opened = True
            else:
                self.release()
        except Exception:
            self.release()

    def isOpened(self) -> bool:
        if self._delegate_cap is not None:
            return bool(self._delegate_cap.isOpened())
        return self._opened and len(self._frame_spans) > 0

    def get(self, prop_id: int) -> float:
        if self._delegate_cap is not None:
            val = float(self._delegate_cap.get(prop_id))
            if prop_id == cv2.CAP_PROP_FPS and (not math.isfinite(val) or val <= 0 or val > 240.0):
                return self._fps
            return val
        if prop_id == cv2.CAP_PROP_FPS:
            return self._fps
        if prop_id == cv2.CAP_PROP_FRAME_COUNT:
            return float(len(self._frame_spans))
        if prop_id == cv2.CAP_PROP_POS_FRAMES:
            return float(self._pos_frame)
        if prop_id == cv2.CAP_PROP_POS_MSEC:
            return (self._pos_frame / self._fps) * 1000.0
        return 0.0

    def set(self, prop_id: int, value: float) -> bool:
        if self._delegate_cap is not None:
            return bool(self._delegate_cap.set(prop_id, value))
        if prop_id == cv2.CAP_PROP_POS_FRAMES:
            idx = max(0, min(len(self._frame_spans), int(round(value))))
            self._pos_frame = idx
            return True
        return False

    def read(self) -> tuple[bool, Any]:
        if self._delegate_cap is not None:
            ok, frm = self._delegate_cap.read()
            if ok:
                self._pos_frame += 1
            return ok, frm
        if not self._opened or self._mm is None or self._pos_frame >= len(self._frame_spans):
            return False, None
        while self._pos_frame < len(self._frame_spans):
            s_idx, e_idx = self._frame_spans[self._pos_frame]
            self._pos_frame += 1
            buf = np.frombuffer(self._mm[s_idx:e_idx], dtype=np.uint8)
            frame = cv2.imdecode(buf, cv2.IMREAD_COLOR)
            if frame is not None:
                return True, frame
        return False, None

    def release(self) -> None:
        self._opened = False
        if self._delegate_cap is not None:
            try:
                self._delegate_cap.release()
            except Exception:
                pass
            self._delegate_cap = None
        if self._mm is not None:
            try:
                self._mm.close()
            except Exception:
                pass
            self._mm = None
        if self._fh is not None:
            try:
                self._fh.close()
            except Exception:
                pass
            self._fh = None
        if self._temp_path is not None:
            self._temp_path.unlink(missing_ok=True)
            self._temp_path = None


def open_video_capture_optimized(src_path: Path | str):
    """Open standard or .apv video files with APVStreamCapture header/frame parser and buffered FFMPEG backend."""
    p = Path(src_path)
    if p.suffix.lower() == ".apv" and p.is_file():
        apv_cap = APVStreamCapture(p)
        if apv_cap.isOpened():
            return apv_cap
        apv_cap.release()

    cap = cv2.VideoCapture(str(p), cv2.CAP_FFMPEG) if hasattr(cv2, "CAP_FFMPEG") else cv2.VideoCapture(str(p))
    if not cap.isOpened():
        cap.release()
        cap = cv2.VideoCapture(str(p))
    if cap.isOpened():
        try:
            if hasattr(cv2, "CAP_PROP_BUFFERSIZE"):
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 4)
        except Exception:
            pass
        return cap
    cap.release()
    return APVStreamCapture(p)


PROTECTED_FILENAMES = {
    "preservation_manifest.json",
    "package_integrity.json",
    "VERIFICATION.json",
    "dual_config.json",
    "config_and_types.py",
    "fpv_dataset_builder.py",
    "geometry_validator.py",
    "yolo26n_trainer_and_infer.py",
    "main_cli.py",
    "quick_label_fpv.py",
    "yolo26n_fpv_parking_module.py",
}

SENSITIVE_QUERY_KEYS = {"password", "pass", "pwd", "token", "access_token", "api_key", "apikey", "secret", "auth"}
CSV_DANGEROUS_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_source_url(source: Any) -> str:
    """Mask RTSP/HTTP credentials and sensitive query tokens so secrets never leak to UI/logs/CSV."""
    if source is None:
        return ""
    raw = str(source).strip()
    if not raw:
        return ""
    if "://" not in raw:
        return re.sub(r"([a-zA-Z0-9_.+-]+):([^/@\s]+)@", r"***:***@", raw)
    try:
        parts = urlsplit(raw)
        netloc = parts.netloc
        if "@" in netloc:
            userinfo, hostinfo = netloc.rsplit("@", 1)
            if ":" in userinfo:
                netloc = f"***:***@{hostinfo}"
            else:
                netloc = f"***@{hostinfo}"
        query = parts.query
        if query:
            cleaned_params = []
            for k, v in parse_qsl(query, keep_blank_values=True):
                if k.lower() in SENSITIVE_QUERY_KEYS:
                    cleaned_params.append((k, "***"))
                else:
                    cleaned_params.append((k, v))
            query = urlencode(cleaned_params)
        return urlunsplit((parts.scheme, netloc, parts.path, query, parts.fragment))
    except Exception:
        return re.sub(r"://([^/@\s]+):([^/@\s]+)@", r"://***:***@", raw)


def validate_safe_source_path(
    source: Any,
    allowed_roots: Optional[List[Path]] = None,
    allow_rtsp: bool = True,
    allow_camera_index: bool = False,
) -> Tuple[str, str]:
    """Validate camera/video/image input source and prevent arbitrary file read or path traversal.

    Returns `(source_type, normalized_source)` where `source_type` is one of:
    - `'stream_url'`
    - `'camera_index'`
    - `'file'`
    """
    if isinstance(source, int):
        if not allow_camera_index or source < 0:
            raise ValueError("Camera index is not permitted or invalid")
        return "camera_index", str(source)

    if not isinstance(source, (str, Path)):
        raise ValueError("Source must be a string path, URL, or Path")

    raw = str(source).strip()
    if not raw:
        raise ValueError("Source cannot be empty")

    if isinstance(source, str) and raw.isdigit():
        if not allow_camera_index:
            raise ValueError("Numeric camera index is disabled for this route")
        return "camera_index", raw

    if "://" in raw:
        parts = urlsplit(raw)
        scheme = parts.scheme.lower()
        if scheme in ("usb", "uvc", "webcam", "cam", "v4l2", "dshow"):
            if not allow_camera_index:
                raise ValueError("External USB/UVC camera index is disabled for this route")
            host_or_path = (parts.netloc or parts.path.lstrip("/")).strip()
            idx_str = host_or_path.split("/")[0] if host_or_path else "0"
            if not idx_str.isdigit():
                idx_str = "0"
            return "camera_index", idx_str
        if any(ch in raw for ch in ("\r", "\n", "\x00")):
            raise ValueError("Control characters (CRLF/NUL) are forbidden in source URL")
        if scheme in ("rtsp", "rtsps", "http", "https", "udp", "ws", "wss"):
            if not allow_rtsp:
                raise ValueError("Network stream URLs are not allowed for this operation")
            if not parts.hostname:
                raise ValueError("Stream URL is missing a valid hostname")
            host_lower = parts.hostname.strip().lower()
            blocked_hosts = {"169.254.169.254", "metadata.google.internal", "100.100.100.200", "0.0.0.0", "::", "[::]"}
            if host_lower in blocked_hosts or host_lower.startswith("169.254."):
                raise PermissionError(f"SSRF Protection: Access to link-local or metadata host '{host_lower}' is forbidden")
            return "stream_url", raw
        raise ValueError(f"Unsupported URL scheme: {scheme}")

    path_obj = Path(raw)
    if ".." in path_obj.parts:
        raise PermissionError("Path traversal ('..') is not allowed in source path")

    resolved = path_obj.expanduser().resolve()
    if resolved.name in PROTECTED_FILENAMES or resolved.suffix.lower() == ".pt":
        raise PermissionError("Access to system, config, or model weight files as media source is forbidden")

    if allowed_roots:
        normalized_roots = [Path(r).expanduser().resolve() for r in allowed_roots]
        if not any(resolved == root or root in resolved.parents for root in normalized_roots):
            raise PermissionError("Source file is outside the allowed media directories")

    if not resolved.is_file():
        raise FileNotFoundError(f"Media source file does not exist: {resolved.name}")

    if resolved.suffix.lower() not in ALLOWED_MEDIA_SUFFIXES:
        raise ValueError(f"Unsupported media file extension: {resolved.suffix}")

    return "file", str(resolved)






def evaluate_parking_scene_guard(frame_bgr: np.ndarray) -> Dict[str, Any]:
    """Verify whether a camera frame is a valid parking lot scene vs indoor/portrait/non-parking scene."""
    validate_frame(frame_bgr)
    small = cv2.resize(frame_bgr, (240, 135), interpolation=cv2.INTER_AREA)
    h, w = small.shape[:2]
    total = float(h * w)
    B = small[:, :, 0].astype(np.float32)
    G = small[:, :, 1].astype(np.float32)
    R = small[:, :, 2].astype(np.float32)
    maxC = np.maximum(np.maximum(R, G), B)
    minC = np.minimum(np.minimum(R, G), B)
    sat = np.where(maxC > 0, (maxC - minC) / maxC, 0.0)

    is_concrete = (sat < 0.16) & (maxC >= 110) & (maxC <= 212) & (np.abs(R - G) <= 16) & (np.abs(G - B) <= 20)
    concrete_ratio = float(np.count_nonzero(is_concrete)) / total

    is_skin = (R > 95) & (G > 40) & (B > 20) & (R > G + 12) & (G > B) & (sat >= 0.18) & (sat <= 0.68)
    skin_ratio = float(np.count_nonzero(is_skin)) / total

    is_overbright = (maxC > 228) & (sat < 0.12)
    overbright_ratio = float(np.count_nonzero(is_overbright)) / total

    is_green = (G > R * 1.12) & (G > B * 1.15) & (sat > 0.20) & (G > 45)
    green_ratio = float(np.count_nonzero(is_green)) / total

    gray = 0.299 * R + 0.587 * G + 0.114 * B
    gx = np.abs(gray[:, 2:] - gray[:, :-2])
    gy = np.abs(gray[2:, :] - gray[:-2, :])
    strong_edge = (gx[1:-1, :] > 24) | (gy[:, 1:-1] > 24)
    paint_edges = float(np.count_nonzero(strong_edge & is_concrete[1:-1, 1:-1])) / total

    is_indoor_or_person = (skin_ratio >= 0.048) or (overbright_ratio >= 0.12 and green_ratio < 0.05) or (concrete_ratio < 0.20)
    is_parking = bool(not is_indoor_or_person and concrete_ratio >= 0.22 and paint_edges >= 0.005)
    return {
        "is_parking_lot": is_parking,
        "concrete_ratio": round(concrete_ratio, 4),
        "skin_ratio": round(skin_ratio, 4),
        "overbright_ratio": round(overbright_ratio, 4),
        "paint_edge_ratio": round(paint_edges, 4),
    }


def probe_external_cameras(max_index: int = 4) -> List[Dict[str, Any]]:
    """Return external/discrete camera slots including CanMV K230 Mini UVC/CSI, HDMI Capture Cards, and RTSP/IP presets."""
    devices: List[Dict[str, Any]] = []
    for idx in range(max(1, min(8, int(max_index)))):
        label = (
            f"CanMV K230 Mini / Camera USB UVC #{idx}"
            if idx in (0, 1)
            else f"Camera Rời USB / UVC Capture #{idx}"
        )
        devices.append({
            "camera_id": f"usb_cam_{idx}",
            "index": idx,
            "source": f"usb://{idx}",
            "name": label,
            "type": "k230_uvc" if idx in (0, 1) else "usb_uvc",
            "recommended_fps": 60,
            "resolution": "640x360" if idx == 1 else "1280x720",
        })
    return devices


def open_camera_capture_low_latency(
    raw_source: str,
    width: int = 1280,
    height: int = 720,
    target_fps: int = 60,
):
    """Open a local USB/UVC/CanMV-K230 camera or RTSP/HTTP stream with MJPG fourcc and 1-frame buffer."""
    source_type, norm_src = validate_safe_source_path(
        raw_source,
        allow_rtsp=True,
        allow_camera_index=True,
    )
    if source_type == "camera_index":
        cam_idx = int(norm_src)
        cap = None
        if os.name == "nt" and hasattr(cv2, "CAP_DSHOW"):
            cap = cv2.VideoCapture(cam_idx, cv2.CAP_DSHOW)
        elif hasattr(cv2, "CAP_V4L2"):
            cap = cv2.VideoCapture(cam_idx, cv2.CAP_V4L2)
        if cap is None or not cap.isOpened():
            if cap is not None:
                cap.release()
            cap = cv2.VideoCapture(cam_idx)
        if cap.isOpened():
            try:
                if hasattr(cv2, "CAP_PROP_BUFFERSIZE"):
                    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, float(width))
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, float(height))
                cap.set(cv2.CAP_PROP_FPS, float(target_fps))
            except Exception:
                pass
        return cap
    if source_type == "stream_url":
        os.environ.setdefault(
            "OPENCV_FFMPEG_CAPTURE_OPTIONS",
            "rtsp_transport;tcp|fflags;nobuffer|flags;low_delay|max_delay;50000",
        )
        cap = cv2.VideoCapture(norm_src, cv2.CAP_FFMPEG) if hasattr(cv2, "CAP_FFMPEG") else cv2.VideoCapture(norm_src)
        if cap.isOpened() and hasattr(cv2, "CAP_PROP_BUFFERSIZE"):
            try:
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            except Exception:
                pass
        return cap
    return open_video_capture_optimized(norm_src)


def check_permission(user_context: Optional[Dict[str, Any]], action: str) -> None:
    """Enforce authentication and role-based access control without breaking existing web auth."""
    if not user_context or not bool(user_context.get("authenticated", False)):
        raise PermissionError("Yêu cầu đăng nhập trước khi truy cập tính năng AI Camera / Review.")

    admin_only_actions = {
        "update_config",
        "change_weights",
        "reload_models",
        "control_stream",
        "manage_cameras",
        "control_system",
    }
    if action in admin_only_actions:
        role = str(user_context.get("role", "")).strip().lower()
        is_admin = bool(user_context.get("is_admin", False)) or role in ("admin", "administrator", "superuser")
        if not is_admin:
            raise PermissionError("Từ chối điều khiển: Tài khoản Viewer chỉ có quyền xem. Chỉ tài khoản Admin mới được phép điều khiển hệ thống hoặc thay đổi cấu hình.")


def sanitize_csv_cell(value: Any) -> str:
    """Prevent CSV formula injection in Excel/LibreOffice when exporting strings."""
    if value is None:
        return ""
    text = str(value)
    if text and text[0] in CSV_DANGEROUS_PREFIXES:
        return "'" + text
    return text


def is_packet_valid_for_display(
    packet: Dict[str, Any],
    expected_stream_id: Optional[str] = None,
    last_frame_id: Optional[int] = None,
) -> bool:
    """Verify packet schema, stream_id, and monotonically increasing frame_id."""
    if not isinstance(packet, dict) or packet.get("schema") != "dsmart.dual.review.v1":
        return False
    if expected_stream_id is not None and packet.get("stream_id") != expected_stream_id:
        return False
    frame_id = packet.get("frame_id")
    if type(frame_id) is not int or frame_id < 0:
        return False
    if last_frame_id is not None and frame_id <= last_frame_id:
        return False
    return True


def format_review_packet_for_ui(packet: Dict[str, Any]) -> Dict[str, Any]:
    """Transform `dsmart.dual.review.v1` into an honest Vietnamese UI view-model.

    Strictly preserves review-only semantics:
    - Never fabricates `free_confirmed` or `occupied_confirmed`.
    - Explicitly flags `slot_mode == 'geometry'` as `'Ô đỗ: hình học, chưa dùng YOLO'`.
    - Marks ambiguous vehicle-slot overlaps as `'Cần kiểm tra'`.
    - Distinguishes branch errors (`None` -> `'Lỗi nhánh'`) from `0`.
    """
    if not isinstance(packet, dict) or packet.get("schema") != "dsmart.dual.review.v1":
        raise ValueError("Invalid dsmart.dual.review.v1 packet")

    health = packet.get("health", {})
    slot_health = health.get("slots", {})
    car_health = health.get("vehicles", {})
    counts = packet.get("counts", {})
    status = packet.get("status", "error")

    slot_mode = slot_health.get("mode", "yolo")
    slot_status = slot_health.get("status", "error")
    car_status = car_health.get("status", "error")

    if slot_mode == "geometry":
        slot_mode_label = "Ô đỗ: hình học, chưa dùng YOLO"
        slot_yolo_active = False
    else:
        slot_mode_label = "Ô đỗ: YOLO corner/line + hình học"
        slot_yolo_active = slot_status == "ok"

    if status == "ok":
        status_label = "Hoạt động bình thường (Review)"
    elif status == "degraded":
        if slot_status == "error" and car_status == "ok":
            status_label = "Suy giảm: Nhánh ô đỗ lỗi (vẫn giữ kết quả nhận diện xe)"
        elif car_status == "error" and slot_status == "ok":
            status_label = "Suy giảm: Nhánh xe lỗi (vẫn giữ kết quả nhận diện ô đỗ)"
        else:
            status_label = "Suy giảm một phần (Degraded)"
    else:
        status_label = "Lỗi cả 2 nhánh (Xe + Ô đỗ)"

    vehicles_count = counts.get("vehicles")
    visible_slots_count = counts.get("visible_slots")

    vehicles_display = str(vehicles_count) if vehicles_count is not None else "Lỗi nhánh"
    visible_slots_display = str(visible_slots_count) if visible_slots_count is not None else "Lỗi nhánh"

    formatted_slots = []
    ambiguous_count = 0
    candidate_overlap_count = 0

    for slot in packet.get("slots", []):
        evidence = slot.get("occupancy_evidence", "unknown")
        ambiguous = bool(slot.get("association_ambiguous", False))
        out_of_bounds = bool(slot.get("out_of_bounds", False))
        if ambiguous:
            ambiguous_count += 1
        if evidence == "vehicle_overlap_candidate":
            candidate_overlap_count += 1
            evidence_label = "Gợi ý giao nhau (chưa xác nhận đỗ)"
        elif evidence == "no_vehicle_detected":
            evidence_label = "Chưa thấy xe trong khung (chưa xác nhận trống)"
        else:
            evidence_label = "Chưa xác nhận"

        badges = ["Chưa xác nhận"]
        if ambiguous:
            badges.append("Cần kiểm tra")
        if out_of_bounds:
            badges.append("Vượt biên khung hình")

        formatted_slots.append({
            "slot_index": slot.get("slot_index"),
            "occupancy": "unknown",
            "occupancy_label": "Chưa xác nhận",
            "occupancy_evidence": evidence,
            "occupancy_evidence_label": evidence_label,
            "association_ambiguous": ambiguous,
            "needs_inspection": ambiguous,
            "inspection_badge": "Cần kiểm tra" if ambiguous else None,
            "out_of_bounds": out_of_bounds,
            "badges": badges,
            "polygon_xy": slot.get("polygon_xy", []),
            "vehicle_matches": slot.get("vehicle_matches", []),
        })

    return {
        "schema": "dsmart.dual.review.v1",
        "stream_id": packet.get("stream_id"),
        "frame_id": packet.get("frame_id"),
        "timestamp_ms": packet.get("timestamp_ms"),
        "dimensions": {"width": packet.get("width"), "height": packet.get("height")},
        "status": status,
        "status_label": status_label,
        "mode_banner": "CHẾ ĐỘ REVIEW XE + Ô ĐỖ (CHƯA KÍCH HOẠT CẢNH BÁO TỰ ĐỘNG)",
        "slot_mode": slot_mode,
        "slot_mode_banner": slot_mode_label,
        "slot_yolo_active": slot_yolo_active,
        "alerting_enabled": False,
        "alerts": [],
        "cards": {
            "vehicles": {
                "value": vehicles_count,
                "display": vehicles_display,
                "branch_status": car_status,
                "error": car_health.get("error"),
            },
            "visible_slots": {
                "value": visible_slots_count,
                "display": visible_slots_display,
                "branch_status": slot_status,
                "error": slot_health.get("error"),
            },
            "occupied_confirmed": {
                "value": None,
                "display": "Chưa xác nhận",
                "note": "Chế độ review không tự kết luận xe đỗ hợp lệ hay vi phạm",
            },
            "free_confirmed": {
                "value": None,
                "display": "Chưa xác nhận",
                "note": "Không lấy số ô trừ số xe; chưa bật cảnh báo ô trống tự động",
            },
            "candidate_overlaps": {
                "value": candidate_overlap_count if slot_status == "ok" and car_status == "ok" else None,
                "display": str(candidate_overlap_count) if slot_status == "ok" and car_status == "ok" else "Chưa xác nhận",
                "note": "Số ô có gợi ý giao nhau hình học trong khung hiện tại",
            },
            "ambiguous_slots": {
                "value": ambiguous_count if slot_status == "ok" and car_status == "ok" else None,
                "display": f"{ambiguous_count} (Cần kiểm tra)" if ambiguous_count > 0 else "0",
            },
        },
        "health": copy.deepcopy(health),
        "warnings": list(packet.get("warnings", [])),
        "total_latency_ms": packet.get("total_latency_ms"),
        "vehicles": copy.deepcopy(packet.get("vehicles", [])),
        "slots": formatted_slots,
        "raw_packet": packet,
    }


def export_synchronized_bundle(
    frame_bgr: np.ndarray,
    result: Dict[str, Any],
    out_dir: Path | str,
    source_label: str = "",
    config_snapshot: Optional[Dict[str, Any]] = None,
) -> Dict[str, str]:
    """Export synchronized overlay JPEG, diagnostic JSON, and UTF-8-BOM Excel-safe CSV for the exact frame."""
    validate_frame(frame_bgr)
    if not isinstance(result, dict) or result.get("schema") != "dsmart.dual.review.v1":
        raise ValueError("Result must be a valid dsmart.dual.review.v1 dictionary")
    if frame_bgr.shape[:2] != (result.get("height"), result.get("width")):
        raise ValueError("Frame dimensions do not match result packet dimensions")

    target_dir = Path(out_dir).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    overlay_bgr = render_overlay(frame_bgr, result)
    ok, encoded_jpg = cv2.imencode(".jpg", overlay_bgr)
    if not ok:
        raise RuntimeError("Failed to encode synchronized overlay JPEG")

    frame_id = result["frame_id"]
    stream_id_safe = re.sub(r"[^a-zA-Z0-9_.-]+", "_", str(result.get("stream_id", "review")))
    prefix = f"{stream_id_safe}_frame_{frame_id:06d}"

    jpg_path = target_dir / f"{prefix}.jpg"
    json_path = target_dir / f"{prefix}.json"
    csv_path = target_dir / f"{prefix}.csv"

    encoded_jpg.tofile(str(jpg_path))

    sanitized_source = sanitize_source_url(source_label)
    safe_cfg = None
    if config_snapshot is not None:
        safe_cfg = copy.deepcopy(config_snapshot)
        if "source" in safe_cfg:
            safe_cfg["source"] = sanitize_source_url(safe_cfg["source"])

    diagnostic_payload = {
        "export_schema": "dsmart.dual.export.v1",
        "source_sanitized": sanitized_source,
        "config_snapshot": safe_cfg,
        "ui_summary": format_review_packet_for_ui(result)["cards"],
        "result": result,
    }
    json_path.write_text(
        json.dumps(diagnostic_payload, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )

    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "stream_id",
            "frame_id",
            "timestamp_ms",
            "source",
            "status",
            "slot_mode",
            "item_type",
            "item_index",
            "occupancy",
            "occupancy_label",
            "occupancy_evidence",
            "association_ambiguous",
            "inspection_note",
            "confidence_or_vertices",
            "coordinates",
        ])
        slot_mode = result.get("health", {}).get("slots", {}).get("mode", "yolo")
        writer.writerow([
            sanitize_csv_cell(result.get("stream_id")),
            result.get("frame_id"),
            result.get("timestamp_ms"),
            sanitize_csv_cell(sanitized_source),
            sanitize_csv_cell(result.get("status")),
            sanitize_csv_cell(slot_mode),
            "summary",
            "",
            "unknown",
            "Chưa xác nhận",
            sanitize_csv_cell(
                f"vehicles={result['counts']['vehicles']}; visible_slots={result['counts']['visible_slots']}; "
                f"occupied_confirmed=None; free_confirmed=None"
            ),
            "",
            "Chế độ review (không tự động báo trống/vi phạm)",
            "",
            f"{result.get('width')}x{result.get('height')}",
        ])
        for v in result.get("vehicles", []):
            writer.writerow([
                sanitize_csv_cell(result.get("stream_id")),
                result.get("frame_id"),
                result.get("timestamp_ms"),
                sanitize_csv_cell(sanitized_source),
                sanitize_csv_cell(result.get("status")),
                sanitize_csv_cell(slot_mode),
                "vehicle",
                v.get("vehicle_index"),
                "unknown",
                "Chưa xác nhận",
                "detected_car",
                "",
                "",
                round(float(v.get("confidence", 0.0)), 4),
                sanitize_csv_cell(json.dumps(v.get("bbox_xyxy", []))),
            ])
        for s in result.get("slots", []):
            ambiguous = bool(s.get("association_ambiguous", False))
            writer.writerow([
                sanitize_csv_cell(result.get("stream_id")),
                result.get("frame_id"),
                result.get("timestamp_ms"),
                sanitize_csv_cell(sanitized_source),
                sanitize_csv_cell(result.get("status")),
                sanitize_csv_cell(slot_mode),
                "slot",
                s.get("slot_index"),
                "unknown",
                "Chưa xác nhận",
                sanitize_csv_cell(s.get("occupancy_evidence", "unknown")),
                "True" if ambiguous else "False",
                "Cần kiểm tra" if ambiguous else "",
                s.get("source_result", {}).get("num_vertices", 4),
                sanitize_csv_cell(json.dumps(s.get("polygon_xy", []))),
            ])

    return {
        "jpeg_path": str(jpg_path),
        "json_path": str(json_path),
        "csv_path": str(csv_path),
    }


class TransactionalConfigManager:
    """Atomic configuration & model weight manager with pre-commit validation and automatic rollback."""

    def __init__(
        self,
        config_path: Path | str = ROOT / "dual_config.json",
        pipeline_Builder: Optional[Callable[[Dict[str, Any]], DualParkingPipeline]] = None,
    ):
        self.config_path = Path(config_path).resolve()
        self.pipeline_builder = pipeline_Builder or create_pipeline
        self._lock = threading.Lock()

    def load_config(self) -> Dict[str, Any]:
        return read_config(self.config_path)

    def validate_candidate_config(
        self,
        candidate: Dict[str, Any],
        require_ready_slot_yolo: bool = False,
    ) -> Tuple[DualParkingPipeline, Dict[str, Any]]:
        """Validate candidate configuration and weights before replacing active config or pipeline."""
        slot_mode = candidate.get("slot_mode", "yolo")
        if slot_mode not in ("yolo", "geometry"):
            raise ValueError("slot_mode phải là 'yolo' hoặc 'geometry'")

        slot_conf = float(candidate.get("slot_conf", 0.30))
        car_conf = float(candidate.get("car_conf", 0.35))
        car_imgsz = int(candidate.get("car_imgsz", 640))

        if not (math.isfinite(slot_conf) and 0.0 < slot_conf < 1.0):
            raise ValueError("slot_conf phải nằm trong khoảng (0, 1)")
        if not (math.isfinite(car_conf) and 0.0 < car_conf < 1.0):
            raise ValueError("car_conf phải nằm trong khoảng (0, 1)")
        if car_imgsz < 32 or car_imgsz % 32 != 0:
            raise ValueError("car_imgsz phải là bội số dương của 32")

        car_weights_raw = candidate.get("car_weights")
        if not car_weights_raw:
            raise ValueError("Thiếu đường dẫn car_weights")
        car_weights_path = Path(car_weights_raw).expanduser()
        if not car_weights_path.is_absolute():
            car_weights_path = (self.config_path.parent / car_weights_path).resolve()
        else:
            car_weights_path = car_weights_path.resolve()

        if not car_weights_path.is_file() and car_weights_path.name == "car-baseline-85cc33d3868c.pt":
            _w_cands = [
                self.config_path.parent / "weights/car-baseline-85cc33d3868c.pt",
                self.config_path.parent.parent / "weights/car-baseline-85cc33d3868c.pt",
                Path.cwd() / "weights/car-baseline-85cc33d3868c.pt",
                Path.cwd() / "2_MODELS/weights/car-baseline-85cc33d3868c.pt",
                Path(__file__).resolve().parent / "weights/car-baseline-85cc33d3868c.pt",
                Path(__file__).resolve().parent.parent / "weights/car-baseline-85cc33d3868c.pt",
            ]
            for _c in _w_cands:
                if _c.is_file():
                    car_weights_path = _c.resolve()
                    break

        if not car_weights_path.is_file():
            raise FileNotFoundError(f"Không tìm thấy car_weights: {car_weights_path}")
        if file_sha256(car_weights_path) != CAR_SHA256:
            raise ValueError("SHA256 của car_weights không khớp bản gốc (85cc33d3868c...); từ chối nạp model xe khác.")

        slot_weights_raw = candidate.get("slot_weights")
        slot_weights_resolved = None
        if slot_mode == "yolo":
            if slot_weights_raw:
                sw_path = Path(slot_weights_raw).expanduser()
                sw_path = (sw_path if sw_path.is_absolute() else (self.config_path.parent / sw_path)).resolve()
                if not sw_path.is_file():
                    raise FileNotFoundError(f"Không tìm thấy slot_weights: {sw_path}")
                if file_sha256(sw_path) == CAR_SHA256:
                    raise ValueError(
                        "Không được chọn model xe (car-baseline-85cc33d3868c.pt) làm slot_weights! "
                        "Nhánh ô đỗ cần model detect 3 lớp {0: corner, 1: horizontal_line, 2: vertical_line}."
                    )
                slot_weights_resolved = str(sw_path)
            elif require_ready_slot_yolo:
                raise ValueError("Chế độ slot_mode='yolo' yêu cầu đường dẫn slot_weights hợp lệ.")

        normalized_cfg = {
            "car_weights": str(car_weights_path),
            "car_conf": car_conf,
            "car_imgsz": car_imgsz,
            "slot_mode": slot_mode,
            "slot_weights": slot_weights_resolved if slot_mode == "yolo" else None,
            "slot_conf": slot_conf,
            "device": str(candidate.get("device", "0")),
        }

        pipeline = self.pipeline_builder(normalized_cfg)
        health = readiness(pipeline)
        if require_ready_slot_yolo and health.get("slots", {}).get("status") != "ready":
            err = health.get("slots", {}).get("error", "Slot model failed readiness check")
            raise ValueError(f"Kiểm tra model ô đỗ thất bại: {err}")
        if health.get("vehicles", {}).get("status") == "error":
            err = str(health["vehicles"].get("error", ""))
            if "No module named 'ultralytics'" not in err:
                raise ValueError(f"Kiểm tra model xe thất bại: {err}")

        return pipeline, health

    def update_config(
        self,
        updates: Dict[str, Any],
        user_context: Optional[Dict[str, Any]] = None,
        require_ready_slot_yolo: bool = False,
    ) -> Dict[str, Any]:
        """Transactionally validate and persist config updates; roll back on any validation error."""
        check_permission(user_context, "update_config")
        with self._lock:
            previous_raw = self.config_path.read_text(encoding="utf-8-sig")
            previous_cfg = json.loads(previous_raw)
            candidate_cfg = copy.deepcopy(previous_cfg)
            candidate_cfg.update(updates)

            _, health = self.validate_candidate_config(
                candidate_cfg,
                require_ready_slot_yolo=require_ready_slot_yolo,
            )

            if Path(candidate_cfg["car_weights"]).resolve() == CAR_WEIGHT.resolve():
                if (self.config_path.parent / "../2_MODELS/weights/car-baseline-85cc33d3868c.pt").is_file():
                    candidate_cfg["car_weights"] = "../2_MODELS/weights/car-baseline-85cc33d3868c.pt"
                elif (self.config_path.parent / "weights/car-baseline-85cc33d3868c.pt").is_file():
                    candidate_cfg["car_weights"] = "weights/car-baseline-85cc33d3868c.pt"

            fd, tmp_path = tempfile.mkstemp(dir=self.config_path.parent, prefix="dual-cfg-", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(candidate_cfg, f, ensure_ascii=False, indent=2)
                os.replace(tmp_path, self.config_path)
            except Exception:
                if Path(tmp_path).exists():
                    Path(tmp_path).unlink()
                self.config_path.write_text(previous_raw, encoding="utf-8")
                raise

            return {
                "status": "updated",
                "config": read_config(self.config_path),
                "health": health,
            }


class WebDualStreamManager:
    """Thread-safe stream & review worker manager for D-SMART-PARK-WEB.

    Supports:
    - Live stream mode (`mode='live'`): bounded 1-frame slot, drops older waiting frame when busy,
      records `dropped_frames`, and pairs every overlay JPEG with its exact `dsmart.dual.review.v1` JSON.
    - Offline video/image review (`mode='offline'`): sequential processing by video timestamp,
      `seek()` and `switch_source()` with new `stream_id` generation and stale-frame cancellation.
    - Clean `stop()` and `on_user_logout()` resource teardown even during startup.
    """

    def __init__(
        self,
        config_path: Path | str = ROOT / "dual_config.json",
        pipeline: Optional[DualParkingPipeline] = None,
        pipeline_factory: Optional[Callable[[Dict[str, Any]], DualParkingPipeline]] = None,
    ):
        self.config_path = Path(config_path).resolve()
        self._pipeline_factory = pipeline_factory or create_pipeline
        self._pipeline = pipeline
        self._state_lock = threading.RLock()
        self._live_cond = threading.Condition(self._state_lock)

        self._state = "stopped"
        self._mode = "live"
        self._epoch = 0
        self._stream_id = "idle"
        self._source_sanitized = ""
        self._stop_requested = False
        self._worker_busy = False

        self._pending_live_item: Optional[Tuple[int, np.ndarray, int, float, str]] = None
        self._worker_thread: Optional[threading.Thread] = None
        self._active_cap: Optional[cv2.VideoCapture] = None

        self._dropped_frames = 0
        self._processed_frames = 0
        self._error_frames = 0
        self._degraded_frames = 0
        self._last_emitted_frame_id: Optional[int] = None
        self._latest_frame_bgr: Optional[np.ndarray] = None
        self._latest_overlay_bgr: Optional[np.ndarray] = None
        self._latest_overlay_jpeg: Optional[bytes] = None
        self._latest_packet: Optional[Dict[str, Any]] = None
        self._latest_ui_packet: Optional[Dict[str, Any]] = None
        self._latencies_ms: List[float] = []
        self._target_fps: int = 30
        self._frame_wall_times: List[float] = []
        self._ai_enabled: bool = True
        self._auto_scene_guard: bool = True

    def _new_stream_id(self, prefix: str = "stream") -> str:
        self._epoch += 1
        return f"{prefix}-{self._epoch}-{uuid.uuid4().hex[:8]}"

    def ensure_pipeline(self) -> DualParkingPipeline:
        with self._state_lock:
            if self._pipeline is None:
                cfg = read_config(self.config_path)
                self._pipeline = self._pipeline_factory(cfg)
            return self._pipeline

    def get_models_status(self) -> Dict[str, Any]:
        pipeline = self.ensure_pipeline()
        cfg = read_config(self.config_path)
        health = readiness(pipeline)
        return {
            "health": health,
            "slot_mode": cfg.get("slot_mode", "yolo"),
            "slot_mode_banner": (
                "Ô đỗ: hình học, chưa dùng YOLO"
                if cfg.get("slot_mode") == "geometry"
                else "Ô đỗ: YOLO corner/line + hình học"
            ),
            "car_sha256_expected": CAR_SHA256,
            "stream_status": self.get_stream_telemetry(),
        }

    def get_stream_telemetry(self) -> Dict[str, Any]:
        with self._state_lock:
            avg_latency = (
                round(sum(self._latencies_ms) / len(self._latencies_ms), 3)
                if self._latencies_ms
                else None
            )
            approx_fps = (
                round(1000.0 / avg_latency, 2)
                if avg_latency and avg_latency > 0
                else None
            )
            return {
                "state": self._state,
                "mode": self._mode,
                "stream_id": self._stream_id,
                "epoch": self._epoch,
                "source": self._source_sanitized,
                "processed_frames": self._processed_frames,
                "dropped_frames": self._dropped_frames,
                "error_frames": self._error_frames,
                "degraded_frames": self._degraded_frames,
                "last_frame_id": self._last_emitted_frame_id,
                "avg_latency_ms": avg_latency,
                "approx_inference_fps": approx_fps,
                "target_fps": self._target_fps,
            }

    def set_ai_mode(self, ai_enabled: bool = True, auto_scene_guard: bool = True) -> Dict[str, Any]:
        """Enable/disable AI inference manually or toggle Auto-AI Scene Guard."""
        with self._state_lock:
            self._ai_enabled = bool(ai_enabled)
            self._auto_scene_guard = bool(auto_scene_guard)
            return {
                "status": "ok",
                "ai_enabled": self._ai_enabled,
                "auto_scene_guard": self._auto_scene_guard,
            }

    def set_target_fps(self, target_fps: int) -> Dict[str, Any]:
        """Set target stream FPS (1..120) for live/external camera pacing."""
        fps_val = max(1, min(120, int(target_fps)))
        with self._state_lock:
            self._target_fps = fps_val
            return {"status": "ok", "target_fps": self._target_fps, "frame_interval_ms": round(1000.0 / self._target_fps, 2)}

    def start_live_session(
        self,
        source_label: str = "camera://live",
        user_context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Start or reuse a live stream session with a single background worker and 1-frame drop buffer."""
        if user_context is not None:
            check_permission(user_context, "view_stream")

        with self._live_cond:
            if self._state in ("starting", "running") and self._mode == "live":
                return {
                    "status": "already_running",
                    "stream_id": self._stream_id,
                    "source": self._source_sanitized,
                }

            self._stop_locked()
            self._state = "starting"
            self._mode = "live"
            self._stop_requested = False
            self._stream_id = self._new_stream_id("live")
            self._source_sanitized = sanitize_source_url(source_label)
            self._reset_counters_locked()
            current_epoch = self._epoch

        pipeline = self.ensure_pipeline()

        with self._live_cond:
            if self._stop_requested or self._epoch != current_epoch:
                self._state = "stopped"
                return {"status": "cancelled_during_startup", "stream_id": self._stream_id}

            self._state = "running"
            worker = threading.Thread(
                target=self._live_worker_loop,
                args=(pipeline, current_epoch),
                name=f"dsmart-live-worker-{current_epoch}",
                daemon=True,
            )
            self._worker_thread = worker
            worker.start()
            return {
                "status": "started",
                "stream_id": self._stream_id,
                "source": self._source_sanitized,
            }

    def _reset_counters_locked(self) -> None:
        self._pending_live_item = None
        self._worker_busy = False
        self._dropped_frames = 0
        self._processed_frames = 0
        self._error_frames = 0
        self._degraded_frames = 0
        self._last_emitted_frame_id = None
        self._latest_frame_bgr = None
        self._latest_overlay_bgr = None
        self._latest_overlay_jpeg = None
        self._latest_packet = None
        self._latest_ui_packet = None
        self._latencies_ms = []

    def submit_live_frame(
        self,
        frame_bgr: np.ndarray,
        frame_id: int,
        timestamp_ms: float,
    ) -> Dict[str, Any]:
        """Submit a live camera frame to the 1-frame bounded slot."""
        validate_frame(frame_bgr)
        if type(frame_id) is not int or frame_id < 0:
            raise ValueError("frame_id must be a non-negative integer")
        if not isinstance(timestamp_ms, (int, float)) or not math.isfinite(timestamp_ms) or timestamp_ms < 0:
            raise ValueError("timestamp_ms must be finite and non-negative")

        with self._live_cond:
            if self._state != "running" or self._mode != "live":
                raise RuntimeError("Live session is not running")
            if self._last_emitted_frame_id is not None and frame_id <= self._last_emitted_frame_id:
                return {
                    "queued": False,
                    "reason": "stale_frame_id",
                    "dropped_frames": self._dropped_frames,
                    "stream_id": self._stream_id,
                }
            if self._pending_live_item is not None:
                prev_fid = self._pending_live_item[2]
                if frame_id <= prev_fid:
                    return {
                        "queued": False,
                        "reason": "stale_frame_id",
                        "dropped_frames": self._dropped_frames,
                        "stream_id": self._stream_id,
                    }
                self._dropped_frames += 1

            self._pending_live_item = (
                self._epoch,
                frame_bgr.copy(),
                frame_id,
                float(timestamp_ms),
                self._stream_id,
            )
            self._live_cond.notify_all()
            return {
                "queued": True,
                "dropped_frames": self._dropped_frames,
                "stream_id": self._stream_id,
            }

    def _live_worker_loop(self, pipeline: DualParkingPipeline, worker_epoch: int) -> None:
        while True:
            with self._live_cond:
                while (
                    not self._stop_requested
                    and self._epoch == worker_epoch
                    and self._pending_live_item is None
                ):
                    self._live_cond.wait(timeout=0.1)

                if self._stop_requested or self._epoch != worker_epoch:
                    self._worker_busy = False
                    self._live_cond.notify_all()
                    break

                item = self._pending_live_item
                self._pending_live_item = None
                self._worker_busy = True

            if item is None:
                with self._live_cond:
                    self._worker_busy = False
                    self._live_cond.notify_all()
                continue

            item_epoch, frame_bgr, frame_id, timestamp_ms, stream_id = item
            if item_epoch != worker_epoch:
                with self._live_cond:
                    self._worker_busy = False
                    self._live_cond.notify_all()
                continue

            try:
                result = pipeline.process_frame(frame_bgr, frame_id, timestamp_ms, stream_id=stream_id)
                overlay_bgr = render_overlay(frame_bgr, result)
                ok, encoded = cv2.imencode(".jpg", overlay_bgr)
                jpeg_bytes = encoded.tobytes() if ok else b""
                ui_packet = format_review_packet_for_ui(result)

                with self._live_cond:
                    if not (self._stop_requested or self._epoch != worker_epoch or stream_id != self._stream_id):
                        if self._last_emitted_frame_id is None or frame_id > self._last_emitted_frame_id:
                            self._record_committed_frame_locked(frame_bgr, overlay_bgr, jpeg_bytes, result, ui_packet)
            finally:
                with self._live_cond:
                    self._worker_busy = False
                    self._live_cond.notify_all()

    def _record_committed_frame_locked(
        self,
        frame_bgr: np.ndarray,
        overlay_bgr: np.ndarray,
        jpeg_bytes: bytes,
        result: Dict[str, Any],
        ui_packet: Dict[str, Any],
    ) -> None:
        self._last_emitted_frame_id = result["frame_id"]
        self._processed_frames += 1
        if result["status"] == "error":
            self._error_frames += 1
        elif result["status"] == "degraded":
            self._degraded_frames += 1
        self._latest_frame_bgr = frame_bgr
        self._latest_overlay_bgr = overlay_bgr
        self._latest_overlay_jpeg = jpeg_bytes
        self._latest_packet = result
        self._latest_ui_packet = ui_packet
        latency = float(result.get("total_latency_ms", 0.0))
        self._latencies_ms.append(latency)
        if len(self._latencies_ms) > 100:
            self._latencies_ms.pop(0)
        self._live_cond.notify_all()

    def wait_for_live_idle(self, timeout: float = 5.0) -> bool:
        """Wait until both the pending slot is empty AND in-flight inference finishes."""
        deadline = time.monotonic() + timeout
        with self._live_cond:
            while self._pending_live_item is not None or self._worker_busy:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._live_cond.wait(timeout=min(0.05, remaining))
        return True

    def switch_source(
        self,
        new_source_label: str,
        mode: str = "live",
        user_context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Switch camera/video source, incrementing epoch/stream_id and flushing stale frames."""
        if user_context is not None:
            check_permission(user_context, "view_stream")
        with self._live_cond:
            self._pending_live_item = None
            self._mode = mode
            self._stream_id = self._new_stream_id(mode)
            self._source_sanitized = sanitize_source_url(new_source_label)
            self._reset_counters_locked()
            self._live_cond.notify_all()
            return {
                "status": "switched",
                "stream_id": self._stream_id,
                "epoch": self._epoch,
                "source": self._source_sanitized,
            }

    def seek_offline(self, target_frame_id: int = 0) -> Dict[str, Any]:
        """Reset stream_id and frame ordering state on video seek so stale frames are rejected."""
        if type(target_frame_id) is not int or target_frame_id < 0:
            raise ValueError("target_frame_id must be a non-negative integer")
        with self._live_cond:
            self._pending_live_item = None
            self._stream_id = self._new_stream_id("seek")
            self._last_emitted_frame_id = target_frame_id - 1 if target_frame_id > 0 else None
            self._latest_packet = None
            self._latest_ui_packet = None
            self._live_cond.notify_all()
            return {
                "status": "seeked",
                "stream_id": self._stream_id,
                "epoch": self._epoch,
                "start_from_frame_id": target_frame_id,
            }

    def process_offline_frame(
        self,
        frame_bgr: np.ndarray,
        frame_id: int,
        timestamp_ms: float,
        expected_stream_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Process a single offline video/image frame synchronously with stream_id & frame_id guards."""
        pipeline = self.ensure_pipeline()
        with self._state_lock:
            if self._stream_id == "idle":
                self._mode = "offline"
                self._state = "running"
                self._stream_id = self._new_stream_id("offline")
            active_stream_id = self._stream_id
            if expected_stream_id is not None and expected_stream_id != active_stream_id:
                raise RuntimeError("Stale stream_id rejected after seek or source switch")
            if self._last_emitted_frame_id is not None and frame_id <= self._last_emitted_frame_id:
                raise ValueError(f"Out-of-order frame_id {frame_id} <= {self._last_emitted_frame_id} rejected")

        result = pipeline.process_frame(frame_bgr, frame_id, timestamp_ms, stream_id=active_stream_id)
        overlay_bgr = render_overlay(frame_bgr, result)
        ok, encoded = cv2.imencode(".jpg", overlay_bgr)
        jpeg_bytes = encoded.tobytes() if ok else b""
        ui_packet = format_review_packet_for_ui(result)

        with self._live_cond:
            if active_stream_id != self._stream_id:
                raise RuntimeError("Frame discarded because stream_id changed during inference")
            if self._last_emitted_frame_id is not None and frame_id <= self._last_emitted_frame_id:
                raise ValueError("Out-of-order frame discarded after inference")
            self._record_committed_frame_locked(frame_bgr, overlay_bgr, jpeg_bytes, result, ui_packet)
            return ui_packet

    def run_offline_video_review(
        self,
        source_path: Path | str,
        out_dir: Path | str,
        stride: int = 1,
        max_frames: int = 0,
        start_frame: int = 0,
        allowed_roots: Optional[List[Path]] = None,
        user_context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Run sequential offline video/image review with safe path checks and seek support."""
        if user_context is not None:
            check_permission(user_context, "review_video")

        _, validated_path = validate_safe_source_path(
            source_path,
            allowed_roots=allowed_roots,
            allow_rtsp=False,
            allow_camera_index=False,
        )
        src = Path(validated_path)
        if stride < 1 or max_frames < 0 or start_frame < 0:
            raise ValueError("stride >= 1, max_frames >= 0, start_frame >= 0 required")

        out = Path(out_dir).resolve()
        out.mkdir(parents=True, exist_ok=False)

        self.ensure_pipeline()
        with self._live_cond:
            self._stop_locked()
            self._mode = "offline"
            self._state = "running"
            self._stop_requested = False
            self._stream_id = self._new_stream_id("review")
            self._source_sanitized = sanitize_source_url(src.name)
            self._reset_counters_locked()
            run_stream_id = self._stream_id
            run_epoch = self._epoch

        if src.suffix.lower() in (".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"):
            image = cv2.imdecode(np.fromfile(str(src), dtype=np.uint8), cv2.IMREAD_COLOR)
            if image is None:
                raise ValueError("Cannot decode image")
            ui_pkt = self.process_offline_frame(image, 0, 0.0, expected_stream_id=run_stream_id)
            bundle = export_synchronized_bundle(
                image,
                ui_pkt["raw_packet"],
                out,
                source_label=src.name,
            )
            return {
                "mode": "image",
                "stream_id": run_stream_id,
                "frames_processed": 1,
                "status": ui_pkt["status"],
                "ui_packet": ui_pkt,
                "exports": bundle,
                "output": str(out),
            }

        cap = open_video_capture_optimized(src)
        writer = None
        processed = 0
        read_count = 0
        errors = 0
        degraded = 0
        finished = False

        with self._live_cond:
            self._active_cap = cap

        try:
            if not cap.isOpened():
                raise RuntimeError("Cannot open video file")
            fps = float(cap.get(cv2.CAP_PROP_FPS))
            if (not math.isfinite(fps) or fps <= 0 or fps > 240.0) and src.suffix.lower() in (".apv", ".264", ".h264", ".hevc", ".ts"):
                fps = 30.0
            if not math.isfinite(fps) or fps <= 0:
                raise ValueError("Video FPS unavailable; cannot assign reliable frame timestamps")

            if start_frame > 0:
                cap.set(cv2.CAP_PROP_POS_FRAMES, float(start_frame))
                read_count = start_frame

            with (out / "results.jsonl").open("w", encoding="utf-8") as log:
                while True:
                    with self._live_cond:
                        if self._stop_requested or self._epoch != run_epoch:
                            break
                    ok, frame = cap.read()
                    if not ok:
                        finished = True
                        break
                    fid = read_count
                    read_count += 1
                    if (fid - start_frame) % stride != 0:
                        continue
                    timestamp = float(cap.get(cv2.CAP_PROP_POS_MSEC))
                    if not math.isfinite(timestamp) or timestamp < 0 or (fid > 0 and timestamp == 0):
                        timestamp = fid / fps * 1000.0

                    ui_pkt = self.process_offline_frame(
                        frame,
                        fid,
                        timestamp,
                        expected_stream_id=run_stream_id,
                    )
                    raw_res = ui_pkt["raw_packet"]
                    if writer is None:
                        writer = cv2.VideoWriter(
                            str(out / "review.mp4"),
                            cv2.VideoWriter_fourcc(*"mp4v"),
                            fps / stride,
                            (frame.shape[1], frame.shape[0]),
                        )
                        if not writer.isOpened():
                            raise RuntimeError("MP4 encoder unavailable; no successful video export")
                    writer.write(self._latest_overlay_bgr)
                    log.write(json.dumps(raw_res, ensure_ascii=False, allow_nan=False) + "\n")
                    log.flush()
                    processed += 1
                    errors += int(raw_res["status"] == "error")
                    degraded += int(raw_res["status"] == "degraded")
                    if max_frames and processed >= max_frames:
                        break

            if not processed:
                raise ValueError("No video frames decoded")

            report = {
                "schema": "dsmart.dual.report.v1",
                "stream_id": run_stream_id,
                "source": sanitize_source_url(src.name),
                "frames_processed": processed,
                "source_frames_read": read_count,
                "start_frame": start_frame,
                "stride": stride,
                "source_fps": fps,
                "error_frames": errors,
                "degraded_frames": degraded,
                "read_to_end": finished,
                "occupancy_confirmed": False,
                "alerts_enabled": False,
                "output": str(out),
                "timing_note": "CAP_PROP_POS_MSEC when available; frame/fps fallback. MP4 export uses constant FPS.",
            }
            (out / "report.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False),
                encoding="utf-8",
            )
            return report
        finally:
            cap.release()
            if writer is not None:
                writer.release()
            with self._live_cond:
                if self._active_cap is cap:
                    self._active_cap = None
                if self._epoch == run_epoch:
                    self._state = "stopped"

    def get_latest_synchronized_packet(self) -> Optional[Dict[str, Any]]:
        """Return the latest committed frame's UI packet and JPEG bytes atomically."""
        with self._state_lock:
            if self._latest_packet is None or self._latest_ui_packet is None:
                return None
            return {
                "stream_id": self._stream_id,
                "frame_id": self._last_emitted_frame_id,
                "ui_packet": copy.deepcopy(self._latest_ui_packet),
                "raw_packet": copy.deepcopy(self._latest_packet),
                "jpeg_bytes": self._latest_overlay_jpeg,
                "telemetry": self.get_stream_telemetry(),
            }

    def export_latest_frame_bundle(
        self,
        out_dir: Path | str,
        user_context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, str]:
        """Export the currently displayed frame's JPEG + JSON + UTF-8-BOM CSV atomically."""
        if user_context is not None:
            check_permission(user_context, "export_report")
        with self._state_lock:
            if self._latest_frame_bgr is None or self._latest_packet is None:
                raise RuntimeError("Chưa có frame nào được phân tích để xuất báo cáo.")
            frame_copy = self._latest_frame_bgr.copy()
            packet_copy = copy.deepcopy(self._latest_packet)
            source_label = self._source_sanitized
            cfg_snapshot = read_config(self.config_path)
        return export_synchronized_bundle(
            frame_copy,
            packet_copy,
            out_dir=out_dir,
            source_label=source_label,
            config_snapshot=cfg_snapshot,
        )

    def _stop_locked(self) -> None:
        self._stop_requested = True
        self._pending_live_item = None
        self._state = "stopping"
        if self._active_cap is not None:
            try:
                self._active_cap.release()
            except Exception:
                pass
            self._active_cap = None
        self._live_cond.notify_all()

    def stop(self, timeout: float = 2.0) -> Dict[str, Any]:
        """Cleanly stop any active worker or video capture, even if called during startup."""
        with self._live_cond:
            self._stop_locked()
            worker = self._worker_thread
            self._worker_thread = None

        if worker is not None and worker.is_alive() and worker is not threading.current_thread():
            worker.join(timeout=timeout)

        with self._live_cond:
            self._state = "stopped"
            self._worker_busy = False
            return {
                "status": "stopped",
                "stream_id": self._stream_id,
                "processed_frames": self._processed_frames,
                "dropped_frames": self._dropped_frames,
            }

    def on_user_logout(self) -> Dict[str, Any]:
        """Hook to call on user logout or session expiry to release camera/worker immediately."""
        res = self.stop()
        with self._live_cond:
            self._latest_frame_bgr = None
            self._latest_overlay_bgr = None
            self._latest_overlay_jpeg = None
            self._latest_packet = None
            self._latest_ui_packet = None
        res["session_cleared"] = True
        return res
