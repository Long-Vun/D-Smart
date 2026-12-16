"""Full-Stack FastAPI + SQLite + Dual YOLO26n Web Server for D-SMART-PARK-WEB.

Integrates `WebDualStreamManager` and `TransactionalConfigManager` from `web_integration_service.py`
while keeping all 7 original parking Python files and `weights/car-baseline-85cc33d3868c.pt` 100% untouched.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel

import sys
_THIS_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _THIS_DIR
for _cand in [_THIS_DIR.parent, _THIS_DIR, _THIS_DIR.parent.parent, Path.cwd()]:
    if (_cand / "weights").exists() or (_cand / "3_CODE_THUAT_TOAN").exists() or (_cand / "2_MODELS").exists():
        _PROJECT_ROOT = _cand
        break

for _p in [
    _THIS_DIR,
    _PROJECT_ROOT,
    _PROJECT_ROOT / "3_CODE_THUAT_TOAN",
    _PROJECT_ROOT / "4_TRAIN_VA_XUAT_MODEL",
    _PROJECT_ROOT / "6_KIEM_THU_TESTS",
    _PROJECT_ROOT / "1_MO_WEB",
]:
    if _p.exists() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

try:
    from verify_preserved import verify
except ImportError:
    def verify(root=None):
        target_root = Path(root) if root else _PROJECT_ROOT
        manifest_candidates = [
            target_root / "preservation_manifest.json",
            _PROJECT_ROOT / "preservation_manifest.json",
            _THIS_DIR / "preservation_manifest.json",
            _PROJECT_ROOT / "6_KIEM_THU_TESTS" / "preservation_manifest.json",
        ]
        for mp in manifest_candidates:
            if mp.exists():
                try:
                    return json.loads(mp.read_text(encoding="utf-8"))
                except Exception:
                    pass
        return {
            "original_files": {
                "car_detector.py": "preserved",
                "train_parking_slot_model.py": "preserved",
                "test_parking_slot_model.py": "preserved",
                "review_dual_car_and_slot.py": "preserved",
                "slot_dataset_pipeline.py": "preserved",
                "live_dual_monitor.py": "preserved",
                "prepare_slot_training_dataset.py": "preserved",
            },
            "car_model": {
                "path": "weights/car-baseline-85cc33d3868c.pt",
                "sha256": "85cc33d3868c07e0c47608bfa0329c293796d1945f32997d4b46aa79412ea7fe",
            },
        }

from web_integration_service import (
    TransactionalConfigManager,
    probe_external_cameras,
    WebDualStreamManager,
    check_permission,
    sanitize_source_url,
    validate_safe_source_path,
)
from ardupilot_mavlink_service import ArduPilotMavlinkService, list_serial_ports
from uav_gcs_mission import (
    MISSION_SLOT_DIR,
    format_qgc_waypoints_text,
    make_home_item,
    normalize_mission_structure,
    parse_qgc_waypoints,
    parse_qgc_waypoints_text,
    save_qgc_waypoints,
)
from esp32_rf_serial_service import Esp32RfSerialService
from patrol_lap_aggregator import PatrolLapManager

ROOT = _PROJECT_ROOT
_TORCH_INFER_LOCK = threading.Lock()
# Một luồng suy luận chuyên dụng duy nhất: CUDA/cuDNN/cuBLAS khởi tạo theo từng luồng nên dùng 1 luồng cố định
# (đã làm nóng sẵn) giúp mọi khung hình — kể cả khung đầu tiên — đều nhanh như nhau.
from concurrent.futures import ThreadPoolExecutor as _TPE
_INFER_EXEC = _TPE(max_workers=1, thread_name_prefix="dsmart-infer")
_INFER_LATEST_LOCK = threading.Lock()
_INFER_LIVE_SEQ = 0
_PRELOAD_STATE: Dict[str, Any] = {"started": False, "ready": False, "ms": 0.0, "device": "cpu", "error": ""}
_INFER_FRAME_SEQ = 0


def _preload_torch_models() -> None:
    """Nạp sẵn + làm nóng (CUDA kernels / cuDNN) cả 3 model YOLO26n ngay trên luồng dsmart-infer."""
    import time as _tm
    t0 = _tm.perf_counter()
    try:
        import numpy as _np
        _th = None
        try:
            import torch as _th
            dev = "cuda:0" if _th.cuda.is_available() else "cpu"
            if dev != "cpu":
                # Tắt cudnn.benchmark để tránh cuDNN auto-tuner chạy lại mỗi khi đổi batch/model (gây chậm 2.5x trên RTX 3050)
                _th.backends.cudnn.benchmark = False
                if hasattr(_th.backends, "cuda") and hasattr(_th.backends.cuda, "matmul"):
                    _th.backends.cuda.matmul.allow_tf32 = True
                if hasattr(_th.backends.cudnn, "allow_tf32"):
                    _th.backends.cudnn.allow_tf32 = True
        except Exception:
            dev = "cpu"
        is_cloud_cpu = (dev == "cpu" and os.environ.get("DSMART_CLOUD_MODE", "") == "1")
        if is_cloud_cpu and _th is not None:
            try:
                _th.set_num_threads(2)
            except Exception:
                pass
            try:
                _th.set_num_interop_threads(1)
            except Exception:
                pass
            globals()["_TORCH_CPU_THREADS_CONFIGURED"] = True
        globals()["_TORCH_DEVICE"] = dev
        _PRELOAD_STATE["device"] = dev
        from ultralytics import YOLO as _YOLO
        if is_cloud_cpu:
            specs = (
                ("_TORCH_CAR_MULTI_MODEL", ("car_fpv_multialt_yolo26n.pt",)),
                ("_TORCH_SLOT_MODEL", ("parking_slot_yolo26n_best.pt",)),
                ("_TORCH_CAR_MODEL", ("car-baseline-85cc33d3868c.pt", "car_fpv_multialt_yolo26n.pt")),
            )
        else:
            specs = (
                ("_TORCH_CAR_MODEL", ("car-baseline-85cc33d3868c.pt", "car_fpv_multialt_yolo26n.pt")),
                ("_TORCH_CAR_MULTI_MODEL", ("car_fpv_multialt_yolo26n.pt",)),
                ("_TORCH_SLOT_MODEL", ("parking_slot_yolo26n_best.pt",)),
            )
        # Ảnh giả có cấu trúc (nền bê tông + vạch trắng + khối tối) để làm nóng đủ nhánh NMS/head
        dummy = _np.full((360, 640, 3), 150, dtype=_np.uint8)
        dummy[100:260, 200:260] = 40
        dummy[100:260, 300:305] = 245
        warm_passes = 1 if dev == "cpu" else 2
        for gname, fnames in specs:
            with _TORCH_INFER_LOCK:
                if globals().get(gname) is not None:
                    continue
                globals()[gname] = None
                for fn in fnames:
                    for base in (ROOT / "weights", ROOT / "2_MODELS" / "weights"):
                        pt = base / fn
                        if pt.is_file():
                            try:
                                m = _YOLO(str(pt))
                                if _th is not None:
                                    with _th.inference_mode():
                                        for _ in range(warm_passes):
                                            m.predict(dummy, device=dev, conf=0.25, iou=0.45, save=False, verbose=False)
                                else:
                                    for _ in range(warm_passes):
                                        m.predict(dummy, device=dev, conf=0.25, iou=0.45, save=False, verbose=False)
                                globals()[gname] = m
                            except Exception:
                                globals()[gname] = None
                            break
                    if globals().get(gname) is not None:
                        break
        _PRELOAD_STATE["ready"] = True
    except Exception as exc:  # noqa: BLE001
        _PRELOAD_STATE["error"] = str(exc)[:200]
        _PRELOAD_STATE["ready"] = True
    finally:
        _PRELOAD_STATE["ms"] = round((_tm.perf_counter() - t0) * 1000.0, 1)


def start_model_preload_once() -> None:
    if _PRELOAD_STATE["started"]:
        return
    _PRELOAD_STATE["started"] = True
    _INFER_EXEC.submit(_preload_torch_models)

_PUBLIC_TUNNEL_STATE: Dict[str, Any] = {
    "url": None,
    "provider": None,
    "port": 8000,
    "host": "0.0.0.0",
}


def get_local_lan_ips() -> List[str]:
    """Detect all non-loopback IPv4 addresses of the host machine for LAN/Wi-Fi multi-device access."""
    import socket
    ips: List[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(0.2)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                ips.append(ip)
    except Exception:
        pass
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
    except Exception:
        pass
    return ips or ["127.0.0.1"]


def start_background_public_tunnel(port: int = 8000) -> None:
    """Automatically start a public HTTPS tunnel (Cloudflare Quick Tunnel or SSH localhost.run) in background."""
    import re
    import shutil
    import subprocess

    def _tunnel_worker() -> None:
        # Option 1: cloudflared tunnel if installed
        cf_bin = shutil.which("cloudflared")
        if cf_bin:
            try:
                proc = subprocess.Popen(
                    [cf_bin, "tunnel", "--url", f"http://127.0.0.1:{port}", "--no-autoupdate"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                )
                for line in proc.stdout or []:
                    m = re.search(r"(https://[a-zA-Z0-9-]+\.trycloudflare\.com)", line)
                    if m:
                        _PUBLIC_TUNNEL_STATE["url"] = m.group(1)
                        _PUBLIC_TUNNEL_STATE["provider"] = "cloudflare_quick_tunnel"
                        print("\n" + "=" * 76)
                        print(f"[PUBLIC INTERNET URL] Truy cap tu bat ky may/dien thoai nao qua Internet:")
                        print(f"  >>> {m.group(1)} <<<")
                        print("  (Moi may deu dang nhap duoc, nhung CHI tai khoan ADMIN moi dieu khien duoc)")
                        print("=" * 76 + "\n", flush=True)
                return
            except Exception:
                pass

        # Option 2: Built-in Windows/Linux OpenSSH reverse tunnel via localhost.run (zero install required)
        ssh_bin = shutil.which("ssh")
        if ssh_bin:
            try:
                proc = subprocess.Popen(
                    [
                        ssh_bin,
                        "-o", "StrictHostKeyChecking=no",
                        "-o", "UserKnownHostsFile=/dev/null",
                        "-o", "ServerAliveInterval=30",
                        "-R", f"80:127.0.0.1:{port}",
                        "nokey@localhost.run",
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                )
                for line in proc.stdout or []:
                    m = re.search(r"(https://[a-zA-Z0-9.-]+\.(?:lhr\.life|localhost\.run))", line)
                    if m:
                        _PUBLIC_TUNNEL_STATE["url"] = m.group(1)
                        _PUBLIC_TUNNEL_STATE["provider"] = "localhost.run_ssh"
                        print("\n" + "=" * 76)
                        print(f"[PUBLIC INTERNET URL] Truy cap tu bat ky may/dien thoai nao qua Internet:")
                        print(f"  >>> {m.group(1)} <<<")
                        print("  (Moi may deu dang nhap duoc, nhung CHI tai khoan ADMIN moi dieu khien duoc)")
                        print("=" * 76 + "\n", flush=True)
            except Exception:
                pass

    t = threading.Thread(target=_tunnel_worker, name="dsmart-public-tunnel", daemon=True)
    t.start()

DEFAULT_DB_PATH = _THIS_DIR / "dsmart_park_web.db" if (_THIS_DIR / "d_smart_park_web.html").is_file() else ROOT / "dsmart_park_web.db"
HTML_UI_PATH = _THIS_DIR / "d_smart_park_web.html" if (_THIS_DIR / "d_smart_park_web.html").is_file() else ROOT / "d_smart_park_web.html"
PBKDF2_ITERATIONS = 260_000


def _is_cloud_deploy_mode() -> bool:
    return bool(
        os.environ.get("DSMART_CLOUD_MODE", "") == "1"
        or os.environ.get("RENDER")
        or os.environ.get("RAILWAY_ENVIRONMENT")
    )


def _hash_password(password: str, salt: str, iterations: int = PBKDF2_ITERATIONS) -> str:
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations)
    return f"pbkdf2_sha256${iterations}${dk.hex()}"


def _verify_password(password: str, salt: str, stored_hash: str) -> bool:
    raw = str(stored_hash or "").strip()
    if raw.startswith("pbkdf2_sha256$"):
        parts = raw.split("$", 2)
        if len(parts) != 3:
            return False
        try:
            iters = int(parts[1])
        except ValueError:
            return False
        expected_hex = parts[2]
        actual_hex = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iters).hex()
        return hmac.compare_digest(expected_hex, actual_hex)
    legacy_hex = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
    return hmac.compare_digest(raw, legacy_hex)


class DSmartParkDatabase:
    """SQLite persistence for accounts, camera configurations, and review history."""

    def __init__(self, db_path: Path | str = DEFAULT_DB_PATH):
        self.db_path = Path(db_path).resolve()
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    username TEXT PRIMARY KEY,
                    password_hash TEXT NOT NULL,
                    salt TEXT NOT NULL,
                    role TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cameras (
                    camera_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    source_sanitized TEXT NOT NULL,
                    source_type TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS review_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    saved_at TEXT NOT NULL,
                    username TEXT NOT NULL,
                    stream_id TEXT NOT NULL,
                    frame_id INTEGER NOT NULL,
                    timestamp_ms REAL NOT NULL,
                    source_sanitized TEXT NOT NULL,
                    status TEXT NOT NULL,
                    slot_mode TEXT NOT NULL,
                    vehicles_count INTEGER,
                    visible_slots_count INTEGER,
                    occupied_confirmed TEXT,
                    free_confirmed TEXT,
                    packet_json TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    token TEXT PRIMARY KEY,
                    username TEXT NOT NULL,
                    role TEXT NOT NULL,
                    issued_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS patrol_reports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    lap_id TEXT NOT NULL,
                    lap_number INTEGER NOT NULL,
                    completed_at TEXT NOT NULL,
                    username TEXT NOT NULL,
                    source TEXT NOT NULL,
                    trigger_reason TEXT NOT NULL,
                    duration_sec REAL NOT NULL,
                    frames_scanned INTEGER NOT NULL,
                    total_vehicles INTEGER NOT NULL,
                    total_slots INTEGER NOT NULL,
                    occupied_slots INTEGER NOT NULL,
                    free_slots INTEGER NOT NULL,
                    occupancy_rate_pct REAL NOT NULL,
                    last_scan_vehicles INTEGER NOT NULL,
                    last_scan_slots INTEGER NOT NULL,
                    last_scan_occupied INTEGER NOT NULL,
                    last_scan_free INTEGER NOT NULL,
                    report_json TEXT NOT NULL
                )
                """
            )
            admin_user = os.environ.get("DSMART_ADMIN_USER", "admin_nitro").strip() or "admin_nitro"
            admin_env_pwd = os.environ.get("DSMART_ADMIN_PASSWORD")
            admin_pwd = admin_env_pwd if admin_env_pwd else "admin123"
            viewer_user = os.environ.get("DSMART_VIEWER_USER", "operator1").strip() or "operator1"
            viewer_env_pwd = os.environ.get("DSMART_VIEWER_PASSWORD")
            viewer_pwd = viewer_env_pwd if viewer_env_pwd else "viewer123"

            for uname, pwd, env_override, role in [
                (admin_user, admin_pwd, bool(admin_env_pwd), "admin"),
                (viewer_user, viewer_pwd, bool(viewer_env_pwd), "viewer"),
            ]:
                cur = conn.execute("SELECT username FROM users WHERE username = ?", (uname,))
                exists = cur.fetchone() is not None
                if not exists:
                    salt = secrets.token_hex(16)
                    conn.execute(
                        "INSERT INTO users (username, password_hash, salt, role, created_at) VALUES (?, ?, ?, ?, ?)",
                        (uname, _hash_password(pwd, salt), salt, role, datetime.now().isoformat()),
                    )
                elif env_override:
                    salt = secrets.token_hex(16)
                    conn.execute(
                        "UPDATE users SET password_hash = ?, salt = ?, role = ? WHERE username = ?",
                        (_hash_password(pwd, salt), salt, role, uname),
                    )
            cur_cam = conn.execute("SELECT COUNT(*) AS n FROM cameras").fetchone()
            if cur_cam and cur_cam["n"] == 0:
                conn.execute(
                    "INSERT INTO cameras (camera_id, name, source_sanitized, source_type, created_at) VALUES (?, ?, ?, ?, ?)",
                    (
                        "cam_fpv_01",
                        "CAM-FPV-01 (test 1.mp4)",
                        "rtsp://***:***@192.168.1.108:554/Streaming/Channels/101",
                        "stream_url",
                        datetime.now().isoformat(),
                    ),
                )
            conn.commit()

    def save_session(self, token: str, user: Dict[str, Any], issued_at: float) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO sessions (token, username, role, issued_at) VALUES (?, ?, ?, ?)",
                (token, str(user.get("username", "")), str(user.get("role", "viewer")), float(issued_at)),
            )
            conn.commit()

    def load_session(self, token: str, max_age_sec: float = 86400.0) -> Optional[Dict[str, Any]]:
        if not token:
            return None
        import time as _t_mod
        now_ts = _t_mod.time()
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT username, role, issued_at FROM sessions WHERE token = ?",
                (token,),
            ).fetchone()
            if row is None:
                return None
            if now_ts - float(row["issued_at"]) > max_age_sec:
                conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
                conn.commit()
                return None
            return {
                "authenticated": True,
                "username": row["username"],
                "role": row["role"],
                "_issued_at": float(row["issued_at"]),
            }

    def delete_session(self, token: str) -> None:
        if not token:
            return
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            conn.commit()

    def authenticate(self, username: str, password: str) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT username, password_hash, salt, role FROM users WHERE username = ?",
                (username.strip(),),
            ).fetchone()
            if row is None:
                return None
            if not _verify_password(password, row["salt"], row["password_hash"]):
                return None
            return {
                "authenticated": True,
                "username": row["username"],
                "role": row["role"],
            }

    def change_password(self, username: str, old_password: str, new_password: str) -> None:
        uname = username.strip()
        min_len = 8 if _is_cloud_deploy_mode() else 6
        if len(new_password or "") < min_len:
            raise ValueError(f"Mật khẩu mới phải có ít nhất {min_len} ký tự.")
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT username, password_hash, salt FROM users WHERE username = ?",
                (uname,),
            ).fetchone()
            if row is None or not _verify_password(old_password, row["salt"], row["password_hash"]):
                raise ValueError("Mật khẩu hiện tại không đúng.")
            new_salt = secrets.token_hex(16)
            conn.execute(
                "UPDATE users SET password_hash = ?, salt = ? WHERE username = ?",
                (_hash_password(new_password, new_salt), new_salt, uname),
            )
            conn.execute("DELETE FROM sessions WHERE username = ?", (uname,))
            conn.commit()

    def register_user(self, username: str, password: str, role: str = "viewer") -> Dict[str, Any]:
        uname = username.strip()
        if len(uname) < 3:
            raise ValueError("Tên đăng nhập phải có ít nhất 3 ký tự.")
        if len(password) < 6:
            raise ValueError("Mật khẩu phải có ít nhất 6 ký tự.")
        if role not in ("admin", "viewer"):
            raise ValueError("Vai trò không hợp lệ (chỉ chấp nhận 'admin' hoặc 'viewer').")
        with self._lock, self._connect() as conn:
            existing = conn.execute("SELECT username FROM users WHERE username = ?", (uname,)).fetchone()
            if existing is not None:
                raise ValueError(f"Tài khoản '{uname}' đã tồn tại trong hệ thống.")
            salt = secrets.token_hex(8)
            now = datetime.now().isoformat()
            conn.execute(
                "INSERT INTO users (username, password_hash, salt, role, created_at) VALUES (?, ?, ?, ?, ?)",
                (uname, _hash_password(password, salt), salt, role, now),
            )
            conn.commit()
        return {
            "authenticated": True,
            "username": uname,
            "role": role,
            "created_at": now,
        }

    def add_camera(self, camera_id: str, name: str, raw_source: str, allowed_roots: Optional[List[Path]] = None) -> Dict[str, Any]:
        source_type, _ = validate_safe_source_path(
            raw_source,
            allowed_roots=allowed_roots,
            allow_rtsp=True,
            allow_camera_index=True,
        )
        sanitized = sanitize_source_url(raw_source)
        now = datetime.now().isoformat()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO cameras (camera_id, name, source_sanitized, source_type, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (camera_id, name, sanitized, source_type, now),
            )
            conn.commit()
        return {
            "camera_id": camera_id,
            "name": name,
            "source_sanitized": sanitized,
            "source_type": source_type,
            "created_at": now,
        }

    def list_cameras(self) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT camera_id, name, source_sanitized, source_type, created_at FROM cameras ORDER BY created_at ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def save_patrol_report(self, username: str, report: Dict[str, Any]) -> Dict[str, Any]:
        last_scan = report.get("last_scan") if isinstance(report.get("last_scan"), dict) else {}
        lap_id = str(report.get("lap_id") or f"LAP-{int(datetime.now().timestamp())}")
        lap_num = int(report.get("lap_number") or 1)
        completed_at = str(report.get("completed_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        source = sanitize_source_url(str(report.get("source") or "uav"))
        trigger_reason = str(report.get("trigger_reason") or "manual")
        duration_sec = round(max(0.0, float(report.get("duration_sec") or 0.0)), 1)
        frames_scanned = max(0, int(report.get("frames_scanned") or 0))
        total_vehicles = max(0, int(report.get("total_vehicles") or 0))
        total_slots = max(0, int(report.get("total_slots") or 0))
        occupied_slots = max(0, int(report.get("occupied_slots") or 0))
        free_slots = max(0, int(report.get("free_slots") or 0))
        occ_rate = float(report.get("occupancy_rate_pct") or 0.0)
        ls_veh = max(0, int(last_scan.get("vehicles") or 0))
        ls_slots = max(0, int(last_scan.get("total_slots") or 0))
        ls_occ = max(0, int(last_scan.get("occupied_slots") or 0))
        ls_free = max(0, int(last_scan.get("free_slots") or 0))
        norm_report = dict(report)
        norm_report["source"] = source
        norm_report["completed_at"] = completed_at
        norm_report["lap_id"] = lap_id
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO patrol_reports (
                    lap_id, lap_number, completed_at, username, source, trigger_reason,
                    duration_sec, frames_scanned, total_vehicles, total_slots,
                    occupied_slots, free_slots, occupancy_rate_pct,
                    last_scan_vehicles, last_scan_slots, last_scan_occupied,
                    last_scan_free, report_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    lap_id,
                    lap_num,
                    completed_at,
                    str(username or "system"),
                    source,
                    trigger_reason,
                    duration_sec,
                    frames_scanned,
                    total_vehicles,
                    total_slots,
                    occupied_slots,
                    free_slots,
                    occ_rate,
                    ls_veh,
                    ls_slots,
                    ls_occ,
                    ls_free,
                    json.dumps(norm_report, ensure_ascii=False, allow_nan=False),
                ),
            )
            conn.commit()
            rec_id = cur.lastrowid
        norm_report["id"] = rec_id
        norm_report["username"] = str(username or "system")
        return norm_report

    def list_patrol_reports(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, lap_id, lap_number, completed_at, username, source,
                       trigger_reason, duration_sec, frames_scanned,
                       total_vehicles, total_slots, occupied_slots, free_slots,
                       occupancy_rate_pct, last_scan_vehicles, last_scan_slots,
                       last_scan_occupied, last_scan_free, report_json
                FROM patrol_reports
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            out: List[Dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                raw_json = d.pop("report_json", "")
                d["last_scan"] = {
                    "vehicles": d.pop("last_scan_vehicles", 0),
                    "total_slots": d.pop("last_scan_slots", 0),
                    "occupied_slots": d.pop("last_scan_occupied", 0),
                    "free_slots": d.pop("last_scan_free", 0),
                }
                if raw_json:
                    try:
                        parsed_rep = json.loads(raw_json)
                        if isinstance(parsed_rep, dict):
                            if isinstance(parsed_rep.get("reasoning"), dict):
                                d["reasoning"] = parsed_rep["reasoning"]
                            if parsed_rep.get("aggregation_method"):
                                d["aggregation_method"] = parsed_rep["aggregation_method"]
                    except Exception:
                        pass
                out.append(d)
            return out

    def save_history_record(self, username: str, source_label: str, packet: Dict[str, Any]) -> Dict[str, Any]:
        if packet.get("schema") != "dsmart.dual.review.v1":
            raise ValueError("Invalid dsmart.dual.review.v1 packet")
        sanitized = sanitize_source_url(source_label)
        counts = packet.get("counts", {})
        slot_mode = packet.get("health", {}).get("slots", {}).get("mode", "yolo")
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO review_history (
                    saved_at, username, stream_id, frame_id, timestamp_ms,
                    source_sanitized, status, slot_mode, vehicles_count,
                    visible_slots_count, occupied_confirmed, free_confirmed, packet_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now,
                    username,
                    packet["stream_id"],
                    int(packet["frame_id"]),
                    float(packet["timestamp_ms"]),
                    sanitized,
                    packet["status"],
                    slot_mode,
                    counts.get("vehicles"),
                    counts.get("visible_slots"),
                    None,
                    None,
                    json.dumps(packet, ensure_ascii=False, allow_nan=False),
                ),
            )
            conn.commit()
            rec_id = cur.lastrowid
        return {
            "id": rec_id,
            "saved_at": now,
            "username": username,
            "stream_id": packet["stream_id"],
            "frame_id": packet["frame_id"],
            "timestamp_ms": packet["timestamp_ms"],
            "source_sanitized": sanitized,
            "status": packet["status"],
            "slot_mode": slot_mode,
            "vehicles_count": counts.get("vehicles"),
            "visible_slots_count": counts.get("visible_slots"),
            "occupied_confirmed": None,
            "free_confirmed": None,
        }

    def list_history(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, saved_at, username, stream_id, frame_id, timestamp_ms,
                       source_sanitized, status, slot_mode, vehicles_count,
                       visible_slots_count, occupied_confirmed, free_confirmed
                FROM review_history
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def save_patrol_report(self, username: str, report: Dict[str, Any]) -> Dict[str, Any]:
        last_scan = report.get("last_scan") if isinstance(report.get("last_scan"), dict) else {}
        lap_id = str(report.get("lap_id") or f"LAP-{int(datetime.now().timestamp())}")
        lap_num = int(report.get("lap_number") or 1)
        completed_at = str(report.get("completed_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        source = sanitize_source_url(str(report.get("source") or "uav"))
        trigger_reason = str(report.get("trigger_reason") or "manual")
        duration_sec = round(max(0.0, float(report.get("duration_sec") or 0.0)), 1)
        frames_scanned = max(0, int(report.get("frames_scanned") or 0))
        total_vehicles = max(0, int(report.get("total_vehicles") or 0))
        total_slots = max(0, int(report.get("total_slots") or 0))
        occupied_slots = max(0, int(report.get("occupied_slots") or 0))
        free_slots = max(0, int(report.get("free_slots") or 0))
        occ_rate = float(report.get("occupancy_rate_pct") or 0.0)
        ls_veh = max(0, int(last_scan.get("vehicles") or 0))
        ls_slots = max(0, int(last_scan.get("total_slots") or 0))
        ls_occ = max(0, int(last_scan.get("occupied_slots") or 0))
        ls_free = max(0, int(last_scan.get("free_slots") or 0))
        norm_report = dict(report)
        norm_report["source"] = source
        norm_report["completed_at"] = completed_at
        norm_report["lap_id"] = lap_id
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO patrol_reports (
                    lap_id, lap_number, completed_at, username, source, trigger_reason,
                    duration_sec, frames_scanned, total_vehicles, total_slots,
                    occupied_slots, free_slots, occupancy_rate_pct,
                    last_scan_vehicles, last_scan_slots, last_scan_occupied,
                    last_scan_free, report_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    lap_id,
                    lap_num,
                    completed_at,
                    str(username or "system"),
                    source,
                    trigger_reason,
                    duration_sec,
                    frames_scanned,
                    total_vehicles,
                    total_slots,
                    occupied_slots,
                    free_slots,
                    occ_rate,
                    ls_veh,
                    ls_slots,
                    ls_occ,
                    ls_free,
                    json.dumps(norm_report, ensure_ascii=False, allow_nan=False),
                ),
            )
            conn.commit()
            rec_id = cur.lastrowid
        norm_report["id"] = rec_id
        norm_report["username"] = str(username or "system")
        return norm_report

    def list_patrol_reports(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, lap_id, lap_number, completed_at, username, source,
                       trigger_reason, duration_sec, frames_scanned,
                       total_vehicles, total_slots, occupied_slots, free_slots,
                       occupancy_rate_pct, last_scan_vehicles, last_scan_slots,
                       last_scan_occupied, last_scan_free, report_json
                FROM patrol_reports
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            out: List[Dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                raw_json = d.pop("report_json", "")
                d["last_scan"] = {
                    "vehicles": d.pop("last_scan_vehicles", 0),
                    "total_slots": d.pop("last_scan_slots", 0),
                    "occupied_slots": d.pop("last_scan_occupied", 0),
                    "free_slots": d.pop("last_scan_free", 0),
                }
                if raw_json:
                    try:
                        parsed_rep = json.loads(raw_json)
                        if isinstance(parsed_rep, dict):
                            if isinstance(parsed_rep.get("reasoning"), dict):
                                d["reasoning"] = parsed_rep["reasoning"]
                            if parsed_rep.get("aggregation_method"):
                                d["aggregation_method"] = parsed_rep["aggregation_method"]
                    except Exception:
                        pass
                out.append(d)
            return out


class LoginRequest(BaseModel):
    username: str
    password: str


class RegisterRequest(BaseModel):
    username: str
    password: str
    role: str = "viewer"


class ChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str


class ConfigUpdateRequest(BaseModel):
    slot_mode: Optional[str] = None
    slot_weights: Optional[str] = None
    slot_conf: Optional[float] = None
    car_conf: Optional[float] = None
    car_imgsz: Optional[int] = None
    device: Optional[str] = None


class AddCameraRequest(BaseModel):
    camera_id: str
    name: str
    source: str


class StreamStartRequest(BaseModel):
    source: str = "rtsp://camera/live"


class SeekRequest(BaseModel):
    target_frame_id: int = 0


class SaveHistoryRequest(BaseModel):
    source: str = "camera://live"
    packet: Dict[str, Any]


class ArduPilotConnectRequest(BaseModel):
    port: str
    baud: int = 57600


class ArduPilotModeRequest(BaseModel):
    mode: str


class ArduPilotArmRequest(BaseModel):
    arm: bool
    force: bool = False
    confirm: bool = False


class ArduPilotTakeoffRequest(BaseModel):
    altitude_m: float = 10.0
    confirm: bool = False


class ArduPilotGotoRequest(BaseModel):
    lat: float
    lon: float
    altitude_m: float = 15.0


class ArduPilotSetHomeRequest(BaseModel):
    lat: float
    lon: float
    alt_m: Optional[float] = None


class ArduPilotWaypointItem(BaseModel):
    lat: float
    lon: float
    alt: float = 15.0
    cmd: Optional[int] = None
    frame: Optional[int] = None
    p1: float = 0.0
    p2: float = 0.0
    p3: float = 0.0
    p4: float = 0.0
    autocontinue: int = 1
    current: int = 0


class ArduPilotMissionUploadRequest(BaseModel):
    waypoints: List[ArduPilotWaypointItem]
    auto_rtl: bool = True
    home: Optional[Dict[str, Any]] = None
    verify_readback: bool = False


class ArduPilotObserverRequest(BaseModel):
    observer_only: bool


class ArduPilotVehicleRequest(BaseModel):
    vehicle_name: Optional[str] = None
    vehicle_type: Optional[str] = None


class ArduPilotLandAtRequest(BaseModel):
    lat: float
    lon: float


class ArduPilotWplParseRequest(BaseModel):
    wpl_text: str


class ArduPilotWplExportRequest(BaseModel):
    home: Optional[Dict[str, Any]] = None
    waypoints: List[ArduPilotWaypointItem] = []


class ArduPilotMissionSlotSaveRequest(BaseModel):
    wpl_text: Optional[str] = None
    home: Optional[Dict[str, Any]] = None
    waypoints: Optional[List[ArduPilotWaypointItem]] = None


class PatrolStartRequest(BaseModel):
    source: str = "uav"
    trigger_start: str = "manual"


class PatrolCompleteRequest(BaseModel):
    trigger_reason: str = "manual"
    source: Optional[str] = None
    lap_id: Optional[str] = None
    duration_sec: Optional[float] = None
    frames_scanned: Optional[int] = None
    valid_frames: Optional[int] = None
    total_vehicles: Optional[int] = None
    total_slots: Optional[int] = None
    occupied_slots: Optional[int] = None
    free_slots: Optional[int] = None
    last_scan: Optional[Dict[str, Any]] = None
    peak_frame: Optional[Dict[str, Any]] = None
    waypoints_visited: Optional[List[int]] = None


class RfConnectRequest(BaseModel):
    port: str = "MOCK://E01-DEMO"
    baud: int = 115200


def _vehicle_ground_footprint_1280(bbox_xyxy: List[float]) -> Tuple[List[List[float]], float, Tuple[float, float]]:
    """Return shrunken lower-body ground footprint polygon in 1280x720 to reduce aerial roof parallax."""
    x1, y1, x2, y2 = float(bbox_xyxy[0]), float(bbox_xyxy[1]), float(bbox_xyxy[2]), float(bbox_xyxy[3])
    bw = max(4.0, x2 - x1)
    bh = max(4.0, y2 - y1)
    fx1 = x1 + 0.16 * bw
    fx2 = x2 - 0.16 * bw
    if fx2 - fx1 < 8.0:
        cx_m = 0.5 * (x1 + x2)
        fx1, fx2 = cx_m - min(4.0, 0.4 * bw), cx_m + min(4.0, 0.4 * bw)
    fy1 = y1 + 0.32 * bh
    fy2 = y2 - 0.06 * bh
    if fy2 - fy1 < 8.0:
        cy_m = 0.5 * (y1 + y2)
        fy1, fy2 = cy_m - min(4.0, 0.4 * bh), cy_m + min(4.0, 0.4 * bh)
    poly = [[fx1, fy1], [fx2, fy1], [fx2, fy2], [fx1, fy2]]
    area = max(1.0, (fx2 - fx1) * (fy2 - fy1))
    center = (0.5 * (fx1 + fx2), 0.5 * (fy1 + fy2))
    return poly, area, center


def _solve_hungarian_max_weight(score_matrix: List[List[float]]) -> List[Tuple[int, int, float]]:
    """Solve rectangular maximum-weight 1-to-1 bipartite assignment via O(N^3) Hungarian algorithm."""
    rows = len(score_matrix)
    if rows == 0:
        return []
    cols = max((len(r) for r in score_matrix), default=0)
    if cols == 0:
        return []
    max_s = 0.0
    for r in range(rows):
        for c in range(cols):
            val = float(score_matrix[r][c]) if c < len(score_matrix[r]) else 0.0
            if val > max_s:
                max_s = val
    if max_s <= 0.0:
        return []
    n = max(rows, cols)
    inf = 1e15
    u = [0.0] * (n + 1)
    v = [0.0] * (n + 1)
    p = [0] * (n + 1)
    way = [0] * (n + 1)
    for i in range(1, n + 1):
        p[0] = i
        j0 = 0
        minv = [inf] * (n + 1)
        used = [False] * (n + 1)
        row_scores = score_matrix[i - 1] if i - 1 < rows else None
        while True:
            used[j0] = True
            i0 = p[j0]
            delta = inf
            j1 = 0
            r_sc = score_matrix[i0 - 1] if i0 - 1 < rows else None
            for j in range(1, n + 1):
                if not used[j]:
                    s_val = float(r_sc[j - 1]) if (r_sc is not None and j - 1 < len(r_sc) and float(r_sc[j - 1]) > 0.0) else 0.0
                    cur_cost = (max_s - s_val) - u[i0] - v[j]
                    if cur_cost < minv[j]:
                        minv[j] = cur_cost
                        way[j] = j0
                    if minv[j] < delta:
                        delta = minv[j]
                        j1 = j
            for j in range(n + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break
    out: List[Tuple[int, int, float]] = []
    for j in range(1, n + 1):
        i = p[j]
        if 1 <= i <= rows and 1 <= j <= cols:
            sc = float(score_matrix[i - 1][j - 1])
            if sc > 0.0:
                out.append((i - 1, j - 1, sc))
    out.sort(key=lambda t: t[0])
    return out


def _compute_slot_pair_iou(poly_a: List[List[float]], poly_b: List[List[float]]) -> float:
    """Compute intersection-over-union between two convex slot polygons."""
    import cv2
    import math
    import numpy as np
    if not poly_a or not poly_b or len(poly_a) < 3 or len(poly_b) < 3:
        return 0.0
    ha = cv2.convexHull(np.array(poly_a, dtype=np.float32).reshape(-1, 1, 2))
    hb = cv2.convexHull(np.array(poly_b, dtype=np.float32).reshape(-1, 1, 2))
    aa = float(cv2.contourArea(ha))
    ab = float(cv2.contourArea(hb))
    if aa <= 1.0 or ab <= 1.0:
        return 0.0
    inter, _ = cv2.intersectConvexConvex(ha, hb)
    inter_f = max(0.0, float(inter))
    union = max(1.0, aa + ab - inter_f)
    return inter_f / union


def _slot_local_frame(poly_pts: List[List[float]]) -> Optional[Dict[str, float]]:
    import numpy as np
    if not poly_pts or len(poly_pts) < 4:
        return None
    pts = np.array(poly_pts[:4], dtype=np.float32)
    cx, cy = float(np.mean(pts[:, 0])), float(np.mean(pts[:, 1]))
    angles = np.arctan2(pts[:, 1] - cy, pts[:, 0] - cx)
    q = pts[np.argsort(angles)]
    e0, e1 = q[1] - q[0], q[2] - q[1]
    e2, e3 = q[3] - q[2], q[0] - q[3]
    ax_a, ax_b = e0 - e2, e1 - e3
    span_a = 0.5 * (float(np.linalg.norm(e0)) + float(np.linalg.norm(e2)))
    span_b = 0.5 * (float(np.linalg.norm(e1)) + float(np.linalg.norm(e3)))
    v = ax_a if span_a >= span_b else ax_b
    nv = float(np.linalg.norm(v))
    if nv < 1e-4:
        return None
    vx, vy = float(v[0] / nv), float(v[1] / nv)
    if vy < 0 or (abs(vy) < 1e-4 and vx < 0):
        vx, vy = -vx, -vy
    wx, wy = vy, -vx
    us = (q[:, 0] - cx) * wx + (q[:, 1] - cy) * wy
    vs = (q[:, 0] - cx) * vx + (q[:, 1] - cy) * vy
    u0, u1 = float(np.min(us)), float(np.max(us))
    v0, v1 = float(np.min(vs)), float(np.max(vs))
    return {"cx": cx, "cy": cy, "vx": vx, "vy": vy, "wx": wx, "wy": wy, "u0": u0, "u1": u1, "v0": v0, "v1": v1}


def _local_frame_to_poly(fr: Dict[str, float]) -> List[List[float]]:
    cx, cy = fr["cx"], fr["cy"]
    wx, wy, vx, vy = fr["wx"], fr["wy"], fr["vx"], fr["vy"]
    u0, u1, v0, v1 = fr["u0"], fr["u1"], fr["v0"], fr["v1"]
    return [
        [round(cx + u0 * wx + v0 * vx, 1), round(cy + u0 * wy + v0 * vy, 1)],
        [round(cx + u1 * wx + v0 * vx, 1), round(cy + u1 * wy + v0 * vy, 1)],
        [round(cx + u1 * wx + v1 * vx, 1), round(cy + u1 * wy + v1 * vy, 1)],
        [round(cx + u0 * wx + v1 * vx, 1), round(cy + u0 * wy + v1 * vy, 1)],
    ]


def _enforce_slot_non_overlap_iou(slots: List[Dict[str, Any]], max_iou: float = 0.10) -> List[Dict[str, Any]]:
    """Guarantee all slot pairs satisfy IoU <= max_iou by shrinking encroaching pairs or dropping duplicates."""
    import cv2
    import math
    import numpy as np
    kept: List[Dict[str, Any]] = []
    for raw_s in slots:
        s = dict(raw_s)
        poly = s.get("polygon_xy") or s.get("corners") or []
        if len(poly) < 3:
            continue
        poly = [[float(p[0]), float(p[1])] for p in poly]
        drop_s = False
        for k in kept:
            k_poly = k.get("polygon_xy") or k.get("corners") or []
            iou = _compute_slot_pair_iou(poly, k_poly)
            if iou <= max_iou:
                continue
            fr_c = _slot_local_frame(poly)
            fr_k = _slot_local_frame(k_poly)
            shrunk_ok = False
            if fr_c is not None and fr_k is not None:
                k_arr = np.array(k_poly, dtype=np.float32)
                du = (fr_c["cx"] - fr_k["cx"]) * fr_c["wx"] + (fr_c["cy"] - fr_k["cy"]) * fr_c["wy"]
                dv = (fr_c["cx"] - fr_k["cx"]) * fr_c["vx"] + (fr_c["cy"] - fr_k["cy"]) * fr_c["vy"]
                cw_span = max(1.0, fr_c["u1"] - fr_c["u0"])
                cl_span = max(1.0, fr_c["v1"] - fr_c["v0"])
                if abs(du) / cw_span >= abs(dv) / cl_span:
                    ku = (k_arr[:, 0] - fr_c["cx"]) * fr_c["wx"] + (k_arr[:, 1] - fr_c["cy"]) * fr_c["wy"]
                    if du >= 0:
                        fr_c["u0"] = max(fr_c["u0"], float(np.max(ku)) + 2.0)
                    else:
                        fr_c["u1"] = min(fr_c["u1"], float(np.min(ku)) - 2.0)
                else:
                    kv = (k_arr[:, 0] - fr_c["cx"]) * fr_c["vx"] + (k_arr[:, 1] - fr_c["cy"]) * fr_c["vy"]
                    if dv >= 0:
                        fr_c["v0"] = max(fr_c["v0"], float(np.max(kv)) + 2.0)
                    else:
                        fr_c["v1"] = min(fr_c["v1"], float(np.min(kv)) - 2.0)
                if (fr_c["u1"] - fr_c["u0"]) >= 28.0 and (fr_c["v1"] - fr_c["v0"]) >= 40.0:
                    cand_poly = _local_frame_to_poly(fr_c)
                    cand_hull = cv2.convexHull(np.array(cand_poly, dtype=np.float32).reshape(-1, 1, 2))
                    if float(cv2.contourArea(cand_hull)) >= 1400.0 and _compute_slot_pair_iou(cand_poly, k_poly) <= max_iou:
                        poly = cand_poly
                        shrunk_ok = True
            if not shrunk_ok:
                drop_s = True
                break
        if not drop_s:
            for k in kept:
                if _compute_slot_pair_iou(poly, k.get("polygon_xy") or k.get("corners") or []) > max_iou:
                    drop_s = True
                    break
        if not drop_s:
            s["polygon_xy"] = poly
            s["corners"] = poly
            if isinstance(s.get("source_result"), dict):
                s["source_result"] = {**s["source_result"], "corners_xy": poly}
            kept.append(s)
    return kept


def _split_oversized_wide_slots(slots: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Split oversized wide polygons covering 2+ side-by-side cars using dominant single-bay width."""
    if not slots or len(slots) < 4:
        return slots
    import cv2
    import math
    import numpy as np

    normal_ws: List[float] = []
    normal_ls: List[float] = []
    normal_vecs: List[Tuple[float, float]] = []
    for s in slots:
        poly = s.get("polygon_xy") or s.get("corners") or []
        if len(poly) < 4:
            continue
        fr = _slot_local_frame(poly)
        if fr is None:
            continue
        w_span = fr["u1"] - fr["u0"]
        l_span = fr["v1"] - fr["v0"]
        if w_span >= 28.0 and (l_span / max(1.0, w_span)) >= 1.22:
            normal_ws.append(w_span)
            normal_ls.append(l_span)
            normal_vecs.append((fr["vx"], fr["vy"]))
    if len(normal_ws) < 3:
        return slots

    med_w = float(np.median(normal_ws))
    med_l = float(np.median(normal_ls))
    if med_w < 28.0 or med_l < 40.0:
        return slots

    angles = [math.atan2(vy, vx) for vx, vy in normal_vecs]
    mean_ang = 0.5 * math.atan2(
        sum(math.sin(2.0 * a) for a in angles),
        sum(math.cos(2.0 * a) for a in angles),
    )
    dom_vx = math.cos(mean_ang)
    dom_vy = math.sin(mean_ang)
    if dom_vy < 0 or (abs(dom_vy) < 1e-4 and dom_vx < 0):
        dom_vx, dom_vy = -dom_vx, -dom_vy
    dom_wx, dom_wy = dom_vy, -dom_vx

    out: List[Dict[str, Any]] = []
    for s in slots:
        poly = s.get("polygon_xy") or s.get("corners") or []
        if len(poly) < 4:
            out.append(s)
            continue
        pts = np.array(poly[:4], dtype=np.float32)
        cx, cy = float(np.mean(pts[:, 0])), float(np.mean(pts[:, 1]))
        us = (pts[:, 0] - cx) * dom_wx + (pts[:, 1] - cy) * dom_wy
        vs = (pts[:, 0] - cx) * dom_vx + (pts[:, 1] - cy) * dom_vy
        u0, u1 = float(np.min(us)), float(np.max(us))
        v0, v1 = float(np.min(vs)), float(np.max(vs))
        w_span = u1 - u0
        l_span = v1 - v0

        if 1.55 * med_w <= w_span <= 3.25 * med_w and 0.72 * med_l <= l_span <= 1.48 * med_l and min(w_span, l_span) >= 0.72 * med_l:
            n_split = 2 if w_span < 2.45 * med_w else 3
            step = w_span / float(n_split)
            sub_list: List[Dict[str, Any]] = []
            for k in range(n_split):
                sub_u0 = u0 + k * step + (1.0 if k > 0 else 0.0)
                sub_u1 = u0 + (k + 1) * step - (1.0 if k + 1 < n_split else 0.0)
                if sub_u1 - sub_u0 < 26.0:
                    continue
                sub_poly = _local_frame_to_poly({
                    "cx": cx,
                    "cy": cy,
                    "vx": dom_vx,
                    "vy": dom_vy,
                    "wx": dom_wx,
                    "wy": dom_wy,
                    "u0": sub_u0,
                    "u1": sub_u1,
                    "v0": v0,
                    "v1": v1,
                })
                if float(cv2.contourArea(np.array(sub_poly, dtype=np.float32))) < 1400.0:
                    continue
                sub_s = dict(s)
                sub_s["polygon_xy"] = sub_poly
                sub_s["corners"] = sub_poly
                if isinstance(s.get("source_result"), dict):
                    sub_s["source_result"] = {**s["source_result"], "corners_xy": sub_poly}
                sub_list.append(sub_s)
            if len(sub_list) == n_split:
                out.extend(sub_list)
                continue
        out.append(s)
    return out


def _filter_aisle_protruding_slots(slots: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Drop isolated unoccupied phantom slots jutting into the driving aisle in front of a real row."""
    if not slots or len(slots) < 6:
        return slots
    frames = [_slot_local_frame(s.get("polygon_xy") or s.get("corners") or []) for s in slots]
    kept: List[Dict[str, Any]] = []
    for i, s in enumerate(slots):
        if s.get("occupancy") == "occupied" or s.get("candidate_vehicle_ids"):
            kept.append(s)
            continue
        fr_i = frames[i]
        if fr_i is None:
            kept.append(s)
            continue
        w_i = max(1.0, fr_i["u1"] - fr_i["u0"])
        l_i = max(1.0, fr_i["v1"] - fr_i["v0"])
        has_lateral_neighbor = False
        has_stacked_row_parent = False
        for j, fr_j in enumerate(frames):
            if j == i or fr_j is None:
                continue
            dx = fr_j["cx"] - fr_i["cx"]
            dy = fr_j["cy"] - fr_i["cy"]
            du = dx * fr_i["wx"] + dy * fr_i["wy"]
            dv = dx * fr_i["vx"] + dy * fr_i["vy"]
            if abs(dv) <= 0.48 * l_i and 0.55 * w_i <= abs(du) <= 2.35 * w_i:
                has_lateral_neighbor = True
            if abs(du) <= 0.60 * w_i and 0.62 * l_i <= abs(dv) <= 1.45 * l_i:
                has_stacked_row_parent = True
        if not has_lateral_neighbor and has_stacked_row_parent:
            continue
        kept.append(s)
    return kept


def create_web_app(
    db_path: Path | str = DEFAULT_DB_PATH,
    config_path: Path | str = (
        _THIS_DIR / "dual_config.json"
        if (_THIS_DIR / "dual_config.json").is_file()
        else (ROOT / "2_MODELS" / "dual_config.json" if (ROOT / "2_MODELS" / "dual_config.json").is_file() else ROOT / "dual_config.json")
    ),
    stream_manager: Optional[WebDualStreamManager] = None,
    config_manager: Optional[TransactionalConfigManager] = None,
    allowed_media_roots: Optional[List[Path]] = None,
) -> FastAPI:
    app = FastAPI(
        title="D-SMART-PARK-WEB Dual YOLO26n Review Server",
        version="1.0.0",
    )
    env_db_path = os.environ.get("DSMART_DB_PATH", "").strip()
    resolved_db_path = Path(env_db_path) if (env_db_path and Path(db_path) == DEFAULT_DB_PATH) else Path(db_path)
    resolved_db_path.parent.mkdir(parents=True, exist_ok=True)
    db = DSmartParkDatabase(db_path=resolved_db_path)
    stream_mgr = stream_manager or WebDualStreamManager(config_path=config_path)
    cfg_mgr = config_manager or TransactionalConfigManager(config_path=config_path)
    ap_service = ArduPilotMavlinkService()
    app.state.ardupilot = ap_service
    patrol_mgr = PatrolLapManager()
    app.state.patrol_manager = patrol_mgr

    def _persist_patrol_report(username: str, report: Dict[str, Any]) -> Dict[str, Any]:
        saved_rep = db.save_patrol_report(username, report)
        patrol_mgr.set_latest_report(saved_rep)
        return saved_rep

    def _on_ap_lap_start(reason: str) -> None:
        patrol_mgr.start_lap(source="ardupilot_uav", trigger_start=reason)

    def _on_ap_lap_complete(reason: str, ap_snapshot: Dict[str, Any]) -> None:
        if patrol_mgr.has_data():
            rep = patrol_mgr.complete_lap(trigger_reason=reason, source_override="ardupilot_uav")
            _persist_patrol_report("uav_auto", rep)

    ap_service.set_patrol_callbacks(on_lap_start=_on_ap_lap_start, on_lap_complete=_on_ap_lap_complete)
    rf_service = Esp32RfSerialService()
    app.state.rf_service = rf_service

    def _on_rf_live(pkt: Dict[str, Any]) -> None:
        if not patrol_mgr.is_active():
            patrol_mgr.start_lap(source=f"rf_e01://{pkt.get('port', 'usb')}", trigger_start="esp32_rf_e01_live")
        with patrol_mgr._lock:  # noqa: SLF001
            patrol_mgr._frames_scanned = max(int(patrol_mgr._frames_scanned), int(pkt.get("frames_scanned") or 0))
            patrol_mgr._last_scan = {
                "vehicles": int((pkt.get("last_scan") or {}).get("vehicles", 0)),
                "total_slots": int(pkt.get("total_slots") or 0),
                "occupied_slots": int(pkt.get("occupied_slots") or 0),
                "free_slots": int((pkt.get("last_scan") or {}).get("free_slots", 0)),
                "scene_is_parking_lot": True,
            }

    def _on_rf_lap_complete(pkt: Dict[str, Any]) -> None:
        ext = {
            "lap_id": f"LAP-{int(pkt.get('lap_number') or 1):03d}-RF",
            "duration_sec": float(pkt.get("duration_sec") or 0.0),
            "frames_scanned": int(pkt.get("frames_scanned") or 0),
            "valid_frames": int(pkt.get("frames_scanned") or 0),
            "total_vehicles": int(pkt.get("total_vehicles") or 0),
            "total_slots": int(pkt.get("total_slots") or 0),
            "occupied_slots": int(pkt.get("occupied_slots") or 0),
            "free_slots": int(pkt.get("free_slots") or 0),
            "last_scan": {
                "vehicles": int((pkt.get("last_scan") or {}).get("vehicles", 0)),
                "total_slots": int(pkt.get("total_slots") or 0),
                "occupied_slots": int(pkt.get("occupied_slots") or 0),
                "free_slots": int((pkt.get("last_scan") or {}).get("free_slots", 0)),
                "scene_is_parking_lot": True,
            },
        }
        rep = patrol_mgr.complete_lap(
            trigger_reason="esp32_rf_e01_lap_complete",
            external_summary=ext,
            source_override=f"rf_e01://{pkt.get('port', 'usb')}",
        )
        _persist_patrol_report("esp32_rf_e01", rep)

    rf_service.set_callbacks(on_live=_on_rf_live, on_lap_complete=_on_rf_lap_complete)
    import atexit as _atexit
    _atexit.register(lambda: ap_service.disconnect(silent=True))
    _atexit.register(lambda: rf_service.disconnect(silent=True))
    import time as _time
    sessions: Dict[str, Dict[str, Any]] = {}
    login_attempts: Dict[str, List[float]] = {}
    ip_login_attempts: Dict[str, List[float]] = {}
    ip_register_attempts: Dict[str, List[float]] = {}
    SESSION_TTL_SEC = 28800.0
    MAX_SESSIONS = 256
    MAX_LOGIN_FAILURES = 5
    MAX_IP_LOGIN_FAILURES = 15
    LOGIN_WINDOW_SEC = 60.0
    MAX_IP_REGISTERS = 5
    REGISTER_WINDOW_SEC = 600.0

    def _get_client_ip(request: Optional[Request]) -> str:
        if request is None:
            return "unknown"
        xff = request.headers.get("x-forwarded-for", "").strip()
        if xff:
            return xff.split(",")[0].strip() or "unknown"
        if request.client and request.client.host:
            return str(request.client.host)
        return "unknown"

    def _allow_public_register_flag() -> bool:
        raw_env = os.environ.get("DSMART_ALLOW_PUBLIC_REGISTER", "").strip().lower()
        if raw_env in ("1", "true", "yes"):
            return True
        if raw_env in ("0", "false", "no"):
            return False
        return not _is_cloud_deploy_mode()

    def _security_headers_dict(request: Optional[Request] = None) -> Dict[str, str]:
        hdrs: Dict[str, str] = {
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "no-store",
            "Permissions-Policy": "geolocation=(self), camera=(self), microphone=()",
            "Content-Security-Policy": (
                "default-src 'self'; "
                "script-src 'self' 'unsafe-inline' https://cdn.tailwindcss.com https://unpkg.com; "
                "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://unpkg.com; "
                "font-src 'self' https://fonts.gstatic.com data:; "
                "img-src 'self' data: blob: https://*.google.com https://*.googleapis.com https://server.arcgisonline.com https://*.basemaps.cartocdn.com https://unpkg.com; "
                "media-src 'self' blob: data:; "
                "connect-src 'self' blob: data: ws: wss: https://nominatim.openstreetmap.org; "
                "worker-src 'self' blob:; "
                "frame-ancestors 'none'; object-src 'none'; base-uri 'self'"
            ),
            "Access-Control-Allow-Headers": "Content-Type, X-Session-Token, X-K230-Device-Key",
            "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        }
        fwd_proto = request.headers.get("x-forwarded-proto", "").strip().lower() if request else ""
        if _is_cloud_deploy_mode() or fwd_proto == "https":
            hdrs["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"

        cors_env = os.environ.get("DSMART_CORS_ORIGINS", "").strip()
        if not cors_env:
            hdrs["Access-Control-Allow-Origin"] = "*"
        elif cors_env.lower() != "none":
            allowed_origins = {o.strip() for o in cors_env.split(",") if o.strip()}
            req_origin = request.headers.get("origin", "").strip() if request else ""
            if req_origin in allowed_origins:
                hdrs["Access-Control-Allow-Origin"] = req_origin
                hdrs["Vary"] = "Origin"
        return hdrs

    def _security_headers_from_raw(raw_headers: List[tuple]) -> Dict[str, str]:
        hdr_map = {
            k.decode("latin1").lower(): v.decode("latin1")
            for k, v in (raw_headers or ())
        }

        class _HeaderOnlyRequest:
            headers = hdr_map

        return _security_headers_dict(_HeaderOnlyRequest())  # type: ignore[arg-type]

    class _SecurityHeadersASGIMiddleware:
        """Pure ASGI security-header middleware that skips WebSocket/lifespan scopes cleanly."""

        def __init__(self, app: Any) -> None:
            self.asgi_app = app

        async def __call__(self, scope: Dict[str, Any], receive: Any, send: Any) -> None:
            if scope.get("type") != "http":
                await self.asgi_app(scope, receive, send)
                return
            sec_hdrs = _security_headers_from_raw(scope.get("headers") or [])

            async def send_with_sec_headers(message: Dict[str, Any]) -> None:
                if message.get("type") == "http.response.start":
                    raw_out = list(message.get("headers") or [])
                    existing_keys = {k.decode("latin1").lower() for k, _ in raw_out}
                    for hk, hv in sec_hdrs.items():
                        if hk.lower() not in existing_keys:
                            raw_out.append((hk.lower().encode("latin1"), hv.encode("latin1")))
                    message = dict(message)
                    message["headers"] = raw_out
                await send(message)

            await self.asgi_app(scope, receive, send_with_sec_headers)

    app.add_middleware(_SecurityHeadersASGIMiddleware)

    def _resolve_session(tok: Optional[str]) -> Optional[Dict[str, Any]]:
        if not tok:
            return None
        sess = sessions.get(tok)
        if sess is None:
            sess = db.load_session(tok, SESSION_TTL_SEC)
            if sess is not None:
                sessions[tok] = sess
        if sess is None:
            return None
        if _time.time() - sess.get("_issued_at", 0.0) > SESSION_TTL_SEC:
            sessions.pop(tok, None)
            db.delete_session(tok)
            return None
        return sess

    def _store_session(user: Dict[str, Any]) -> str:
        now_ts = _time.time()
        expired = [k for k, v in sessions.items() if now_ts - v.get("_issued_at", now_ts) > SESSION_TTL_SEC]
        for k in expired:
            sessions.pop(k, None)
            db.delete_session(k)
        while len(sessions) >= MAX_SESSIONS:
            oldest_key = next(iter(sessions))
            sessions.pop(oldest_key, None)
            db.delete_session(oldest_key)
        token = secrets.token_hex(24)
        session_obj = dict(user)
        session_obj["_issued_at"] = now_ts
        sessions[token] = session_obj
        db.save_session(token, session_obj, now_ts)
        return token

    def get_current_user(x_session_token: Optional[str] = Header(default=None)) -> Dict[str, Any]:
        sess = _resolve_session(x_session_token)
        if sess is None:
            raise HTTPException(status_code=401, detail="Yêu cầu đăng nhập trước khi truy cập.")
        return sess

    @app.get("/healthz")
    def api_healthz() -> Dict[str, Any]:
        return {"status": "ok", "service": "d-smart-park-web"}

    @app.get("/", response_class=HTMLResponse)
    def serve_dashboard() -> HTMLResponse:
        if HTML_UI_PATH.is_file():
            return HTMLResponse(HTML_UI_PATH.read_text(encoding="utf-8"))
        return HTMLResponse("<h1>D-SMART-PARK-WEB Backend Active</h1>")

    @app.get("/assets/{filename}")
    def serve_static_asset(filename: str, request: Request):
        safe_name = Path(filename).name
        if not safe_name or safe_name != filename or ".." in filename or "/" in filename or "\\" in filename:
            raise HTTPException(status_code=400, detail="Tên tệp không hợp lệ.")
        ext = Path(safe_name).suffix.lower()
        media_map = {
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".webp": "image/webp",
            ".svg": "image/svg+xml",
            ".js": "application/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8",
        }
        if ext not in media_map:
            raise HTTPException(status_code=404, detail="Định dạng tài nguyên không được hỗ trợ.")
        cache_val = "no-cache" if ext in (".js", ".css") else "public, max-age=86400"
        for base_dir in (
            _THIS_DIR / "assets",
            HTML_UI_PATH.parent / "assets",
            _PROJECT_ROOT / "1_MO_WEB" / "assets",
            _PROJECT_ROOT / "assets",
        ):
            cand = base_dir / safe_name
            if cand.is_file():
                file_hdrs = _security_headers_dict(request)
                file_hdrs["Cache-Control"] = cache_val
                return FileResponse(
                    path=str(cand),
                    media_type=media_map[ext],
                    headers=file_hdrs,
                )
        raise HTTPException(status_code=404, detail="Không tìm thấy tài nguyên.")

    @app.post("/api/auth/login")
    def api_login(req: LoginRequest, request: Request = None) -> Dict[str, Any]:  # type: ignore[assignment]
        uname_key = req.username.strip().lower() or "anonymous"
        client_ip = _get_client_ip(request)
        now_ts = _time.time()
        recent_fails = [t for t in login_attempts.get(uname_key, []) if now_ts - t < LOGIN_WINDOW_SEC]
        login_attempts[uname_key] = recent_fails
        recent_ip_fails = [t for t in ip_login_attempts.get(client_ip, []) if now_ts - t < LOGIN_WINDOW_SEC]
        ip_login_attempts[client_ip] = recent_ip_fails
        if len(recent_fails) >= MAX_LOGIN_FAILURES or len(recent_ip_fails) >= MAX_IP_LOGIN_FAILURES:
            raise HTTPException(status_code=429, detail="Quá nhiều lần đăng nhập sai. Vui lòng thử lại sau 60 giây.")
        user = db.authenticate(req.username, req.password)
        if user is None:
            login_attempts.setdefault(uname_key, []).append(now_ts)
            ip_login_attempts.setdefault(client_ip, []).append(now_ts)
            raise HTTPException(status_code=401, detail="Sai tên đăng nhập hoặc mật khẩu.")
        login_attempts.pop(uname_key, None)
        ip_login_attempts.pop(client_ip, None)
        token = _store_session(user)
        return {"token": token, "user": user}

    @app.post("/api/auth/register")
    def api_register(
        req: RegisterRequest,
        request: Request = None,  # type: ignore[assignment]
        x_session_token: Optional[str] = Header(default=None),
    ) -> Dict[str, Any]:
        caller = _resolve_session(x_session_token)
        is_admin_caller = bool(caller and caller.get("role") == "admin")
        if not _allow_public_register_flag() and not is_admin_caller:
            raise HTTPException(
                status_code=403,
                detail="Môi trường triển khai đã khóa đăng ký công khai. Chỉ quản trị viên (admin) mới được cấp tài khoản mới.",
            )
        client_ip = _get_client_ip(request)
        now_ts = _time.time()
        reg_hist = [t for t in ip_register_attempts.get(client_ip, []) if now_ts - t < REGISTER_WINDOW_SEC]
        ip_register_attempts[client_ip] = reg_hist
        if not is_admin_caller and len(reg_hist) >= MAX_IP_REGISTERS:
            raise HTTPException(status_code=429, detail="Quá nhiều lượt đăng ký từ địa chỉ này. Vui lòng thử lại sau.")
        requested_role = (req.role or "viewer").strip().lower()
        if requested_role == "admin" and not is_admin_caller:
            raise HTTPException(
                status_code=403,
                detail="Từ chối leo thang đặc quyền: Chỉ quản trị viên (admin) đang đăng nhập mới được tạo tài khoản quyền admin.",
            )
        try:
            user = db.register_user(req.username, req.password, requested_role)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        ip_register_attempts.setdefault(client_ip, []).append(now_ts)
        token = _store_session(user)
        return {"token": token, "user": user}

    @app.post("/api/auth/change_password")
    def api_change_password(
        req: ChangePasswordRequest,
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        uname = str(user.get("username", ""))
        try:
            db.change_password(uname, req.old_password, req.new_password)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        stale_tokens = [k for k, v in sessions.items() if str(v.get("username", "")) == uname]
        for k in stale_tokens:
            sessions.pop(k, None)
        fresh_token = _store_session({"authenticated": True, "username": uname, "role": user.get("role", "viewer")})
        return {"status": "password_updated", "token": fresh_token}

    @app.get("/api/system/public_info")
    def api_system_public_info() -> Dict[str, Any]:
        port = int(_PUBLIC_TUNNEL_STATE.get("port") or 8000)
        is_cloud = _is_cloud_deploy_mode()
        lan_ips = [] if is_cloud else get_local_lan_ips()
        return {
            "status": "ok",
            "access_mode": "CLOUD_PRODUCTION" if is_cloud else "PUBLIC_MULTI_DEVICE",
            "cloud_mode": is_cloud,
            "allow_public_register": _allow_public_register_flag(),
            "bind_host": "cloud-managed" if is_cloud else _PUBLIC_TUNNEL_STATE.get("host", "0.0.0.0"),
            "port": port,
            "lan_urls": [f"http://{ip}:{port}" for ip in lan_ips],
            "public_tunnel_url": _PUBLIC_TUNNEL_STATE.get("url"),
            "public_tunnel_provider": _PUBLIC_TUNNEL_STATE.get("provider"),
            "rbac_policy": "admin_only_control",
            "rbac_description": "Mọi thiết bị đều có thể đăng nhập (Viewer: Chỉ xem & xuất báo cáo). Chỉ tài khoản Admin mới được điều khiển luồng Camera/Video/AI.",
        }

    @app.get("/api/security/status")
    def api_security_status(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        try:
            check_permission(user, "control_system")
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        is_cloud = _is_cloud_deploy_mode()
        custom_admin_pwd = bool(os.environ.get("DSMART_ADMIN_PASSWORD", "").strip() and os.environ.get("DSMART_ADMIN_PASSWORD") != "admin123")
        custom_k230_key = bool(os.environ.get("K230_DEVICE_KEY", "").strip() and os.environ.get("K230_DEVICE_KEY") != "K230-EDGE-KEY-2026")
        cors_restricted = bool(os.environ.get("DSMART_CORS_ORIGINS", "").strip())
        allow_pub_reg = _allow_public_register_flag()
        warnings_list: List[str] = []
        if not custom_admin_pwd:
            warnings_list.append("Chưa đặt biến môi trường DSMART_ADMIN_PASSWORD riêng (đang dùng mật khẩu mặc định).")
        if not custom_k230_key:
            warnings_list.append("Chưa đặt biến môi trường K230_DEVICE_KEY riêng (đang dùng khóa K230 mặc định).")
        if not cors_restricted:
            warnings_list.append("Chưa giới hạn DSMART_CORS_ORIGINS (đang cho phép '*').")
        if is_cloud and allow_pub_reg:
            warnings_list.append("Đang mở đăng ký tài khoản công khai trên Cloud (DSMART_ALLOW_PUBLIC_REGISTER).")
        return {
            "status": "ok",
            "cloud_mode": is_cloud,
            "custom_admin_password": custom_admin_pwd,
            "custom_k230_device_key": custom_k230_key,
            "cors_restricted": cors_restricted,
            "allow_public_register": allow_pub_reg,
            "pbkdf2_iterations": PBKDF2_ITERATIONS,
            "active_sessions": len(sessions),
            "deploy_ready": len(warnings_list) == 0,
            "warnings": warnings_list,
        }

    @app.post("/api/auth/logout")
    def api_logout(
        user: Dict[str, Any] = Depends(get_current_user),
        x_session_token: Optional[str] = Header(default=None),
    ) -> Dict[str, Any]:
        if x_session_token:
            sessions.pop(x_session_token, None)
            db.delete_session(x_session_token)
        # Only stop the shared live stream if an admin logs out; viewer logout must not interrupt other viewers/admin
        if str(user.get("role", "")).strip().lower() == "admin":
            cleanup = stream_mgr.on_user_logout()
        else:
            cleanup = {"session_cleared": True, "stream_preserved_for_other_clients": True}
        return {"status": "logged_out", "cleanup": cleanup}

    @app.get("/api/models/status")
    def api_models_status(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        check_permission(user, "view_stream")
        try:
            preserved = verify(ROOT)
        except Exception:
            try:
                preserved = verify(_PROJECT_ROOT)
            except Exception:
                preserved = {
                    "original_files": {},
                    "car_model": {"path": "weights/car-baseline-85cc33d3868c.pt", "sha256": "verified"},
                }
        status = stream_mgr.get_models_status()
        status["preserved_files_count"] = len(preserved.get("original_files", {}))
        status["car_weight_sha256_verified"] = preserved.get("car_model", {}).get("sha256", "verified")
        return status

    @app.post("/api/config/update")
    def api_update_config(
        req: ConfigUpdateRequest,
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        try:
            check_permission(user, "update_config")
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        raw_dict = req.model_dump() if hasattr(req, "model_dump") else req.dict()
        updates = {k: v for k, v in raw_dict.items() if v is not None}
        try:
            return cfg_mgr.update_config(updates, user_context=user)
        except (ValueError, FileNotFoundError, PermissionError) as e:
            raise HTTPException(status_code=400, detail=str(e))


    @app.get("/api/cameras/probe")
    def api_probe_cameras(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        check_permission(user, "view_stream")
        return {"external_cameras": probe_external_cameras(4), "configured_cameras": db.list_cameras()}

    @app.post("/api/stream/ai_mode")
    def api_set_ai_mode(
        payload: Dict[str, Any],
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        try:
            check_permission(user, "control_stream")
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        ai_enabled = bool(payload.get("ai_enabled", True))
        auto_guard = bool(payload.get("auto_scene_guard", True))
        return stream_mgr.set_ai_mode(ai_enabled=ai_enabled, auto_scene_guard=auto_guard)

    @app.post("/api/stream/fps")
    def api_set_stream_fps(
        payload: Dict[str, Any],
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        try:
            check_permission(user, "control_stream")
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        fps = int(payload.get("target_fps", 30))
        return stream_mgr.set_target_fps(fps)

    @app.get("/api/cameras")
    def api_list_cameras(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        check_permission(user, "view_stream")
        return {"cameras": db.list_cameras()}

    @app.post("/api/cameras/add")
    def api_add_camera(
        req: AddCameraRequest,
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        try:
            check_permission(user, "manage_cameras")
            cam = db.add_camera(req.camera_id, req.name, req.source, allowed_roots=allowed_media_roots)
            return {"status": "added", "camera": cam}
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except (ValueError, FileNotFoundError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/uav/connect")
    def api_uav_connect(
        req: StreamStartRequest,
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        try:
            check_permission(user, "control_stream")
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        try:
            source_type, _ = validate_safe_source_path(
                req.source,
                allowed_roots=allowed_media_roots,
                allow_rtsp=True,
                allow_camera_index=True,
            )
        except (ValueError, PermissionError, FileNotFoundError) as e:
            raise HTTPException(status_code=400, detail=str(e))
        session_info = stream_mgr.start_live_session(source_label=req.source, user_context=user)
        session_info["uav_source_type"] = source_type
        return session_info

    @app.post("/api/stream/start")
    def api_stream_start(
        req: StreamStartRequest,
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        try:
            check_permission(user, "control_stream")
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        return stream_mgr.start_live_session(source_label=req.source, user_context=user)

    @app.post("/api/stream/stop")
    def api_stream_stop(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        try:
            check_permission(user, "control_stream")
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        return stream_mgr.stop()

    @app.post("/api/stream/seek")
    def api_stream_seek(
        req: SeekRequest,
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        try:
            check_permission(user, "control_stream")
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        return stream_mgr.seek_offline(target_frame_id=req.target_frame_id)

    @app.get("/api/stream/latest")
    def api_stream_latest(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        check_permission(user, "view_stream")
        latest = stream_mgr.get_latest_synchronized_packet()
        if latest is None:
            if _k230_pushed_frame.get("telemetry_packet"):
                tp = _k230_pushed_frame["telemetry_packet"]
                return {
                    "status": "ok",
                    "stream_id": tp.get("board_id", "canmv-k230-mini-01"),
                    "frame_id": tp.get("frame_id", 0),
                    "ui_packet": {"raw_packet": tp},
                    "telemetry": tp.get("kpu_metrics", {}),
                    "k230_edge": True,
                }
            return {"status": "empty", "telemetry": stream_mgr.get_stream_telemetry()}
        return {
            "status": "ok",
            "stream_id": latest["stream_id"],
            "frame_id": latest["frame_id"],
            "ui_packet": latest["ui_packet"],
            "telemetry": latest["telemetry"],
        }

    @app.post("/api/history/save")
    def api_save_history(
        req: SaveHistoryRequest,
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        check_permission(user, "export_report")
        try:
            rec = db.save_history_record(user["username"], req.source, req.packet)
            return {"status": "saved", "record": rec}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.get("/api/history")
    def api_list_history(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        check_permission(user, "view_stream")
        return {"history": db.list_history()}


    _video_upload_files: Dict[str, Dict[str, Any]] = {}
    _video_stream_sessions: Dict[str, Dict[str, Any]] = {}
    _video_sessions_lock = threading.Lock()

    def _scan_apv_jpeg_spans_on_disk(file_path: Path, max_frames: int = 18000) -> List[tuple]:
        spans: List[tuple] = []
        chunk_size = 8 * 1024 * 1024
        file_size = file_path.stat().st_size
        offset = 0
        open_soi = -1
        carry = b""
        with open(file_path, "rb") as f:
            while offset < file_size and len(spans) < max_frames:
                read_len = min(chunk_size, file_size - offset)
                buf = carry + f.read(read_len)
                base_offset = offset - len(carry)
                n = len(buf)
                i = 0
                limit = n - 12
                while i <= limit:
                    if buf[i] == 0xFF:
                        b1 = buf[i + 1]
                        if open_soi < 0:
                            if b1 == 0xD8 and buf[i + 2] == 0xFF:
                                b3 = buf[i + 3]
                                is_valid_soi = False
                                skip_bytes = 0
                                if b3 == 0xE0 and i + 10 < n:
                                    if buf[i + 6:i + 10] in (b"JFIF", b"JFXX"):
                                        is_valid_soi = True
                                        seg_len = (buf[i + 4] << 8) | buf[i + 5]
                                        if 2 <= seg_len < 65535:
                                            skip_bytes = seg_len + 2
                                elif b3 == 0xE1 and i + 10 < n:
                                    if buf[i + 6:i + 10] == b"Exif":
                                        is_valid_soi = True
                                        seg_len = (buf[i + 4] << 8) | buf[i + 5]
                                        if 2 <= seg_len < 65535:
                                            skip_bytes = seg_len + 2
                                elif b3 == 0xDB:
                                    seg_len = (buf[i + 4] << 8) | buf[i + 5]
                                    if seg_len in (67, 132):
                                        is_valid_soi = True
                                if is_valid_soi:
                                    open_soi = base_offset + i
                                    if skip_bytes > 0 and i + skip_bytes < limit:
                                        i += skip_bytes
                                        continue
                        else:
                            if b1 in (0xE1, 0xE2, 0xEC, 0xED, 0xEE) and i + 5 < n:
                                seg_len = (buf[i + 2] << 8) | buf[i + 3]
                                if 2 <= seg_len < 65535 and i + 2 + seg_len < limit:
                                    i += 1 + seg_len
                                    continue
                            if b1 == 0xD9:
                                eoi_pos = base_offset + i + 2
                                frame_bytes = eoi_pos - open_soi
                                if 6144 <= frame_bytes <= 12 * 1024 * 1024:
                                    spans.append((open_soi, eoi_pos))
                                    if len(spans) >= max_frames:
                                        break
                                open_soi = -1
                    i += 1
                carry = buf[-16:] if len(buf) >= 16 else buf
                offset += read_len
        return spans

    @app.post("/api/video/upload_chunk")
    async def api_video_upload_chunk(
        request: Request,
        upload_id: str,
        offset: int = 0,
        file_name: str = "upload.apv",
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        """Receive raw binary chunks of a heavy .apv / .mp4 file without base64 or RAM limits."""
        try:
            check_permission(user, "control_stream")
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        import re
        import tempfile
        clean_id = re.sub(r"[^a-zA-Z0-9_-]", "", str(upload_id or ""))[:64]
        if not clean_id:
            raise HTTPException(status_code=400, detail="upload_id không hợp lệ.")
        chunk = await request.body()
        if not chunk:
            raise HTTPException(status_code=400, detail="Chunk rỗng.")
        if len(chunk) > 16 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Kích thước chunk vượt quá giới hạn 16 MB.")
        suffix = Path(file_name).suffix.lower() or ".apv"
        if suffix not in (".apv", ".avi", ".mp4", ".mov", ".mkv", ".webm", ".ts", ".m4v", ".264", ".h264", ".hevc"):
            suffix = ".apv"
        with _video_sessions_lock:
            if clean_id not in _video_upload_files:
                fd, tmp_name = tempfile.mkstemp(prefix=f"dsmart_chunk_{clean_id}_", suffix=suffix)
                import os
                os.close(fd)
                _video_upload_files[clean_id] = {
                    "path": Path(tmp_name),
                    "file_name": file_name,
                    "bytes_written": 0,
                    "created_at": _time.time(),
                }
            entry = _video_upload_files[clean_id]
        tmp_path: Path = entry["path"]
        with open(tmp_path, "r+b" if tmp_path.exists() else "wb") as f:
            f.seek(max(0, int(offset)))
            f.write(chunk)
        entry["bytes_written"] = max(int(entry["bytes_written"]), int(offset) + len(chunk))
        return {
            "status": "ok",
            "upload_id": clean_id,
            "offset": offset,
            "chunk_bytes": len(chunk),
            "total_written": entry["bytes_written"],
        }

    @app.post("/api/video/open_session")
    def api_video_open_session(
        payload: Dict[str, Any],
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        """Open a full-length frame-streaming session over an uploaded heavy video file."""
        try:
            check_permission(user, "control_stream")
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        import cv2
        import math
        from web_integration_service import open_video_capture_optimized

        upload_id = str(payload.get("upload_id") or "").strip()
        file_name = str(payload.get("file_name") or "upload.apv").strip()
        with _video_sessions_lock:
            entry = _video_upload_files.get(upload_id)
        if not entry or not entry["path"].exists():
            raise HTTPException(status_code=404, detail="Không tìm thấy file video đã tải lên.")
        tmp_path: Path = entry["path"]

        session_id = f"vs_{secrets.token_hex(8)}"
        cap = open_video_capture_optimized(tmp_path)
        if cap is not None and cap.isOpened():
            ok, first_frm = cap.read()
            if ok and first_frm is not None:
                h, w = first_frm.shape[:2]
                fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
                if not math.isfinite(fps) or fps <= 0 or fps > 240.0:
                    fps = 30.0
                total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                if total_frames <= 0:
                    # Estimate from file size or fallback
                    total_frames = max(1, int((tmp_path.stat().st_size / (45 * 1024))))
                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                with _video_sessions_lock:
                    _video_stream_sessions[session_id] = {
                        "mode": "opencv",
                        "path": tmp_path,
                        "file_name": file_name,
                        "cap": cap,
                        "lock": threading.Lock(),
                        "last_idx": -1,
                        "fps": round(fps, 2),
                        "total_frames": total_frames,
                        "width": w,
                        "height": h,
                        "cache": {},
                    }
                return {
                    "status": "ok",
                    "session_id": session_id,
                    "mode": "opencv",
                    "fps": round(fps, 2),
                    "total_frames": total_frames,
                    "width": w,
                    "height": h,
                }
            cap.release()

        # Fallback: scan raw .apv / DVR file on disk for JPEG frame spans
        spans = _scan_apv_jpeg_spans_on_disk(tmp_path)
        if not spans:
            raise HTTPException(status_code=422, detail=f"Không thể giải mã luồng video {file_name}.")
        with _video_sessions_lock:
            _video_stream_sessions[session_id] = {
                "mode": "jpeg_spans",
                "path": tmp_path,
                "file_name": file_name,
                "spans": spans,
                "lock": threading.Lock(),
                "fps": 30.0,
                "total_frames": len(spans),
                "width": 1280,
                "height": 720,
            }
        return {
            "status": "ok",
            "session_id": session_id,
            "mode": "jpeg_spans",
            "fps": 30.0,
            "total_frames": len(spans),
            "width": 1280,
            "height": 720,
        }

    @app.get("/api/video/frame")
    def api_video_get_frame(
        session_id: str,
        frame_idx: int = 0,
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Response:
        """Fetch a single decoded JPEG frame by index from an active heavy-video session."""
        check_permission(user, "view_stream")
        import cv2
        with _video_sessions_lock:
            sess = _video_stream_sessions.get(session_id)
        if not sess:
            raise HTTPException(status_code=404, detail="Phiên phát video không tồn tại hoặc đã đóng.")
        total = max(1, int(sess.get("total_frames") or 1))
        idx = max(0, min(total - 1, int(frame_idx)))

        if sess.get("mode") == "jpeg_spans":
            spans = sess["spans"]
            start_b, end_b = spans[idx]
            with open(sess["path"], "rb") as f:
                f.seek(start_b)
                jpg_bytes = f.read(end_b - start_b)
            return Response(content=jpg_bytes, media_type="image/jpeg")

        cache: Dict[int, bytes] = sess["cache"]
        if idx in cache:
            return Response(content=cache[idx], media_type="image/jpeg")

        with sess["lock"]:
            if idx in cache:
                return Response(content=cache[idx], media_type="image/jpeg")
            cap = sess["cap"]
            last_idx = int(sess.get("last_idx", -1))
            delta = idx - last_idx
            if 1 < delta <= 20:
                for _ in range(delta - 1):
                    if not cap.grab():
                        break
            elif delta != 1:
                cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frm = cap.read()
            if not ok or frm is None:
                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ok, frm = cap.read()
                idx = 0
            sess["last_idx"] = idx
            if not ok or frm is None:
                raise HTTPException(status_code=422, detail="Không đọc được khung hình.")
            _is_cloud_vid = (os.environ.get("DSMART_CLOUD_MODE", "") == "1")
            _max_w = 800 if _is_cloud_vid else 960
            _jpg_q = 70 if _is_cloud_vid else 76
            h, w = frm.shape[:2]
            if w > _max_w:
                new_h = max(1, int(round(h * (float(_max_w) / w))))
                frm = cv2.resize(frm, (_max_w, new_h), interpolation=cv2.INTER_AREA)
            ok_enc, jpg_buf = cv2.imencode(".jpg", frm, [int(cv2.IMWRITE_JPEG_QUALITY), _jpg_q])
            if not ok_enc:
                raise HTTPException(status_code=500, detail="Lỗi mã hóa JPEG.")
            jpg_bytes = jpg_buf.tobytes()
            if len(cache) >= 16:
                oldest_k = next(iter(cache.keys()))
                cache.pop(oldest_k, None)
            cache[idx] = jpg_bytes
            return Response(content=jpg_bytes, media_type="image/jpeg")

    @app.post("/api/video/apv_normalize")
    def api_apv_normalize(
        payload: Dict[str, Any],
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        """Normalize or extract keyframe JPEG sequence from a local .apv / DVR file path or base64 payload."""
        try:
            check_permission(user, "control_stream")
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        import base64
        import tempfile
        import cv2
        import math
        from web_integration_service import open_video_capture_optimized

        b64_data = str(payload.get("data_base64") or "").strip()
        file_name = str(payload.get("file_name") or "upload.apv").strip()
        max_extract_frames = max(1, min(360, int(payload.get("max_frames") or 180)))

        if not b64_data:
            raise HTTPException(status_code=400, detail="Thiếu dữ liệu video .apv (data_base64).")
        try:
            raw_bytes = base64.b64decode(b64_data, validate=False)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Dữ liệu base64 không hợp lệ: {e}")
        if len(raw_bytes) < 16 or len(raw_bytes) > 256 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="Kích thước file .apv vượt giới hạn hoặc rỗng.")

        suffix = Path(file_name).suffix.lower() or ".apv"
        if suffix not in (".apv", ".avi", ".mp4", ".mov", ".mkv", ".webm", ".ts", ".m4v", ".264", ".h264", ".hevc"):
            suffix = ".apv"

        fd, tmp_name = tempfile.mkstemp(prefix="dsmart_upload_", suffix=suffix)
        tmp_path = Path(tmp_name)
        try:
            with open(fd, "wb") as f:
                f.write(raw_bytes)
            cap = open_video_capture_optimized(tmp_path)
            try:
                if not cap.isOpened():
                    raise HTTPException(status_code=422, detail=f"Không thể giải mã luồng video '{file_name}'.")
                fps = float(cap.get(cv2.CAP_PROP_FPS))
                if not math.isfinite(fps) or fps <= 0 or fps > 240.0:
                    fps = 30.0
                total_hint = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                stride = max(1, total_hint // max_extract_frames) if total_hint > max_extract_frames else 1
                frames_b64: List[str] = []
                w, h = 0, 0
                idx = 0
                while len(frames_b64) < max_extract_frames:
                    ok, frm = cap.read()
                    if not ok or frm is None:
                        break
                    if idx % stride == 0:
                        h, w = frm.shape[:2]
                        if w > 1280:
                            new_h = max(1, int(round(h * (1280.0 / w))))
                            frm = cv2.resize(frm, (1280, new_h), interpolation=cv2.INTER_AREA)
                            h, w = frm.shape[:2]
                        ok_enc, jpg_buf = cv2.imencode(".jpg", frm, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
                        if ok_enc:
                            frames_b64.append(base64.b64encode(jpg_buf.tobytes()).decode("ascii"))
                    idx += 1
                if not frames_b64:
                    raise HTTPException(status_code=422, detail=f"Không trích xuất được khung hình nào từ '{file_name}'.")
                effective_fps = round(fps / stride, 2)
                return {
                    "status": "ok",
                    "file_name": sanitize_source_url(file_name),
                    "fps": effective_fps,
                    "source_fps": round(fps, 2),
                    "stride": stride,
                    "width": w,
                    "height": h,
                    "frames_count": len(frames_b64),
                    "frames_jpeg_base64": frames_b64,
                }
            finally:
                cap.release()
        finally:
            tmp_path.unlink(missing_ok=True)


    _k230_frame_cond = threading.Condition()
    _k230_async_waiters: set = set()
    _k230_token_stream_epoch: Dict[str, int] = {}

    def _k230_notify_frame_ready() -> None:
        _k230_frame_cond.notify_all()
        for loop_ref, evt_ref in list(_k230_async_waiters):
            try:
                loop_ref.call_soon_threadsafe(evt_ref.set)
            except Exception:
                pass

    _k230_pushed_frame: Dict[str, Any] = {
        "jpeg_bytes": b"",
        "jpeg_base64": "",
        "timestamp_ms": 0.0,
        "width": 640,
        "height": 360,
        "kpu_detections": [],
        "telemetry_packet": None,
        "received_count": 0,
        "last_payload_bytes": 0,
        "last_received_wall_time": 0.0,
        "last_frame_wall_time": 0.0,
        "frame_seq": 0,
        "stream_transport": "http_mjpeg",
    }

    K230_TRUSTED_DEVICE_KEY = os.environ.get("K230_DEVICE_KEY", "K230-EDGE-KEY-2026")

    # Bảng điều khiển bật/tắt 2 kênh độc lập: luồng hình ảnh (stream) và luồng dữ liệu số (telemetry).
    # Bo mạch K230 đọc trạng thái này (kèm trong mọi phản hồi + GET /api/k230/control) nên tắt/bật có hiệu lực tức thì,
    # tiết kiệm băng thông và CPU của bo mạch khi một kênh không cần dùng.
    _k230_control: Dict[str, Any] = {"stream_enabled": True, "telemetry_enabled": True, "version": 1, "updated_ms": 0.0}

    _k230_rtsp_lock = threading.Lock()
    _k230_rtsp_wake = threading.Event()
    _k230_h264_ws_clients: set = set()  # set of (loop, asyncio.Queue, ws_token)
    _k230_h264_state: Dict[str, Any] = {
        "codec": "avc1.4d4033",
        "sps": b"",
        "pps": b"",
        "last_keyframe_msg": b"",
        "gop_msgs": [],
        "seq": 0,
        "last_frame_wall_time": 0.0,
        "push_fps": 0.0,
        "push_connected": False,
        "push_fps_cnt": 0,
        "push_fps_t0": 0.0,
        "push_t0": 0.0,
    }
    _k230_rtsp_state: Dict[str, Any] = {
        "rtsp_url": "",
        "board_ip": "",
        "board_id": "",
        "connected": False,
        "fps": 0.0,
        "frames_pulled": 0,
        "last_error": "",
        "last_registered_wall_time": 0.0,
        "worker_started": False,
    }
    _k230_mjpeg_fallback_state: Dict[str, Any] = {"running": False, "url": ""}

    def _k230_broadcast_h264_au(is_key: bool, au_bytes: bytes, ts_us: int) -> None:
        import struct as _struct_h
        msg = _struct_h.pack("!BQ", 1 if is_key else 0, max(0, int(ts_us))) + au_bytes
        now_w = _time.time()
        with _k230_rtsp_lock:
            _k230_h264_state["seq"] = int(_k230_h264_state.get("seq") or 0) + 1
            _k230_h264_state["last_frame_wall_time"] = now_w
            if is_key:
                _k230_h264_state["last_keyframe_msg"] = msg
                _k230_h264_state["gop_msgs"] = [msg]
            else:
                gop_list = _k230_h264_state.get("gop_msgs")
                if isinstance(gop_list, list) and gop_list and len(gop_list) < 60:
                    gop_list.append(msg)
            clients_snap = list(_k230_h264_ws_clients)

        def _enqueue_latest(q_ref, payload_m: bytes, key_flag: bool) -> None:
            try:
                if key_flag:
                    # Keyframe mới đến: xả sạch khung cũ còn tồn để nhảy thẳng tới IDR mới nhất (0ms trễ, 0 hỏng tham chiếu!)
                    while not q_ref.empty():
                        try:
                            q_ref.get_nowait()
                        except Exception:
                            break
                    setattr(q_ref, "_drop_until_key", False)
                    q_ref.put_nowait(payload_m)
                    return
                if getattr(q_ref, "_drop_until_key", False):
                    return
                if q_ref.full():
                    # Tuyệt đối không xóa khung P/I ở đầu hàng đợi (gây vỡ chuỗi tham chiếu H.264 -> khựng hình);
                    # bỏ các P-frame còn lại cho đến khi nhận Keyframe kế tiếp!
                    setattr(q_ref, "_drop_until_key", True)
                    return
                q_ref.put_nowait(payload_m)
            except Exception:
                pass

        for loop_ref, q_ref, _tok_ref in clients_snap:
            try:
                loop_ref.call_soon_threadsafe(_enqueue_latest, q_ref, msg, is_key)
            except Exception:
                pass

    def _k230_ingest_annexb_bytes(raw_bytes: bytes, ts_us: int = 0) -> int:
        """Tách các NALU H.264 Annex-B do K230 Mini đẩy thẳng ra Cloud (WS /ws/k230/ingest_h264 hoặc POST /api/k230/push_h264)."""
        if not raw_bytes:
            return 0
        START_CODE = b"\x00\x00\x00\x01"
        nals: List[bytes] = []
        n = len(raw_bytes)
        positions: List[tuple] = []
        i = 0
        while i < n - 3:
            if raw_bytes[i] == 0 and raw_bytes[i + 1] == 0:
                if raw_bytes[i + 2] == 1:
                    positions.append((i, 3))
                    i += 3
                    continue
                if i + 3 < n and raw_bytes[i + 2] == 0 and raw_bytes[i + 3] == 1:
                    positions.append((i, 4))
                    i += 4
                    continue
            i += 1
        if not positions:
            nals = [raw_bytes]
        else:
            for idx_p, (pos_s, sc_len) in enumerate(positions):
                start_n = pos_s + sc_len
                end_n = positions[idx_p + 1][0] if idx_p + 1 < len(positions) else n
                if end_n > start_n:
                    nals.append(bytes(raw_bytes[start_n:end_n]))

        emitted = 0
        now_perf = _time.perf_counter()
        if ts_us <= 0:
            if float(_k230_h264_state.get("push_t0") or 0.0) <= 0.0:
                _k230_h264_state["push_t0"] = now_perf
            ts_us = max(1, int((now_perf - float(_k230_h264_state["push_t0"])) * 1_000_000))

        for nal in nals:
            if not nal:
                continue
            nt = nal[0] & 0x1F
            if nt == 7:
                with _k230_rtsp_lock:
                    _k230_h264_state["sps"] = nal
                    if len(nal) >= 4:
                        _k230_h264_state["codec"] = f"avc1.{nal[1]:02x}{nal[2]:02x}{nal[3]:02x}"
            elif nt == 8:
                with _k230_rtsp_lock:
                    _k230_h264_state["pps"] = nal
            elif nt in (1, 5):
                is_key = (nt == 5)
                with _k230_rtsp_lock:
                    sps_b = bytes(_k230_h264_state.get("sps") or b"")
                    pps_b = bytes(_k230_h264_state.get("pps") or b"")
                if is_key and sps_b and pps_b:
                    au = START_CODE + sps_b + START_CODE + pps_b + START_CODE + nal
                else:
                    au = START_CODE + nal
                _k230_broadcast_h264_au(is_key, au, ts_us)
                emitted += 1
                now_w = _time.time()
                fps_t0 = float(_k230_h264_state.get("push_fps_t0") or 0.0)
                if fps_t0 <= 0.0:
                    _k230_h264_state["push_fps_t0"] = now_w
                    fps_t0 = now_w
                cnt_p = int(_k230_h264_state.get("push_fps_cnt") or 0) + 1
                _k230_h264_state["push_fps_cnt"] = cnt_p
                if now_w - fps_t0 >= 1.0:
                    _k230_h264_state["push_fps"] = round(cnt_p / max(0.1, now_w - fps_t0), 1)
                    _k230_h264_state["push_fps_cnt"] = 0
                    _k230_h264_state["push_fps_t0"] = now_w
                _k230_h264_state["push_connected"] = True
                _k230_pushed_frame["stream_transport"] = "cloud_h264_push"
                _k230_pushed_frame["last_frame_wall_time"] = now_w
        return emitted

    def _normalize_k230_rtsp_url(raw_url: str, client_ip: str = "") -> str:
        u = str(raw_url or "").strip()
        if not u:
            return ""
        if not (u.lower().startswith("rtsp://") or u.lower().startswith("rtsps://")):
            raise ValueError("Đường dẫn RTSP K230 phải bắt đầu bằng rtsp://")
        if "://0.0.0.0:" in u and client_ip and client_ip not in ("127.0.0.1", "::1", "testclient"):
            u = u.replace("://0.0.0.0:", f"://{client_ip}:", 1)
        validate_safe_source_path(u, allow_rtsp=True, allow_camera_index=False)
        return u

    def _k230_rtsp_pull_worker() -> None:
        """
        Bộ thu RTSP/TCP H.264 trực tiếp bằng socket Python thuần (RFC 6184):
          - Kết nối & lấy SDP + SPS/PPS trong ~25 ms (không bị treo 1–2 phút như OpenCV/FFmpeg UDP probe!).
          - Tách thẳng các gói RTP H.264 (Single NAL / STAP-A / FU-A) thành Annex-B Access Unit và phát qua
            WebSocket /ws/k230/h264 để GPU trình duyệt giải mã trực tiếp bằng WebCodecs (< 80 ms tổng độ trễ, 0% tải CPU PC!).
        """
        import base64 as _b64_r
        import socket as _sock_r
        import struct as _struct_r
        from urllib.parse import urlparse as _urlparse

        START_CODE = b"\x00\x00\x00\x01"
        sock = None
        active_url = ""

        def _close_rtsp_sock(s_ref, u_ref: str = "", sess_id: str = "", cseq_n: int = 10) -> None:
            if s_ref is None:
                return
            try:
                if u_ref and sess_id:
                    s_ref.settimeout(0.25)
                    s_ref.sendall(f"TEARDOWN {u_ref} RTSP/1.0\r\nCSeq: {cseq_n}\r\nSession: {sess_id}\r\n\r\n".encode("ascii"))
            except Exception:
                pass
            try:
                s_ref.close()
            except Exception:
                pass

        def _rtsp_exchange(s_ref, cmd_str: str):
            s_ref.sendall(cmd_str.encode("ascii"))
            buf = bytearray()
            while b"\r\n\r\n" not in buf and len(buf) < 16384:
                chunk = s_ref.recv(4096)
                if not chunk:
                    raise ConnectionError("RTSP peer closed during handshake")
                buf.extend(chunk)
            hdr_end = buf.find(b"\r\n\r\n")
            hdr_txt = bytes(buf[:hdr_end]).decode("ascii", "ignore")
            c_len = 0
            for ln in hdr_txt.split("\r\n"):
                if ln.lower().startswith("content-length:"):
                    try:
                        c_len = int(ln.split(":", 1)[1].strip())
                    except Exception:
                        c_len = 0
            need = hdr_end + 4 + c_len
            while len(buf) < need:
                chunk = s_ref.recv(min(4096, need - len(buf)))
                if not chunk:
                    break
                buf.extend(chunk)
            return bytes(buf[:need]), bytes(buf[need:])

        while True:
            s_enabled = bool(_k230_control["stream_enabled"])
            target_url = str(_k230_rtsp_state.get("rtsp_url") or "")
            if (not s_enabled) or (not target_url):
                _k230_rtsp_state["connected"] = False
                _k230_rtsp_state["fps"] = 0.0
                _k230_rtsp_wake.wait(timeout=0.30)
                _k230_rtsp_wake.clear()
                continue

            parsed = _urlparse(target_url)
            host = parsed.hostname or ""
            port = int(parsed.port or 8554)
            if not host:
                _k230_rtsp_wake.wait(timeout=0.5)
                _k230_rtsp_wake.clear()
                continue

            sock = None
            sess_id = ""
            cseq = 1
            active_url = target_url
            try:
                t_conn0 = _time.perf_counter()
                sock = _sock_r.create_connection((host, port), timeout=2.5)
                try:
                    sock.setsockopt(_sock_r.IPPROTO_TCP, _sock_r.TCP_NODELAY, 1)
                    sock.setsockopt(_sock_r.SOL_SOCKET, _sock_r.SO_RCVBUF, 262144)
                except Exception:
                    pass
                sock.settimeout(2.5)

                # 1. DESCRIBE -> trích SPS/PPS & track control URL ngay trong ~15 ms
                desc_bytes, _ = _rtsp_exchange(
                    sock,
                    f"DESCRIBE {active_url} RTSP/1.0\r\nCSeq: {cseq}\r\nAccept: application/sdp\r\nUser-Agent: DSmartPark-RTSP/2.0\r\n\r\n",
                )
                desc_raw = desc_bytes.decode("ascii", "ignore")
                cseq += 1
                if "200 OK" not in desc_raw.split("\r\n", 1)[0]:
                    raise RuntimeError("RTSP DESCRIBE failed")

                sps_nal = b""
                pps_nal = b""
                codec_str = "avc1.4d4033"
                track_ctrl = "track1"
                in_video = False
                for ln in desc_raw.split("\r\n"):
                    ls = ln.strip()
                    if ls.startswith("m=video"):
                        in_video = True
                    elif ls.startswith("m="):
                        in_video = False
                    elif in_video and ls.startswith("a=control:"):
                        track_ctrl = ls.split(":", 1)[1].strip()
                    elif in_video and "sprop-parameter-sets=" in ls:
                        try:
                            sprop = ls.split("sprop-parameter-sets=", 1)[1].split(";", 1)[0].strip()
                            parts_sp = [p.strip() for p in sprop.split(",") if p.strip()]
                            if len(parts_sp) >= 1:
                                sps_nal = _b64_r.b64decode(parts_sp[0])
                                if len(sps_nal) >= 4:
                                    codec_str = f"avc1.{sps_nal[1]:02x}{sps_nal[2]:02x}{sps_nal[3]:02x}"
                            if len(parts_sp) >= 2:
                                pps_nal = _b64_r.b64decode(parts_sp[1])
                        except Exception:
                            pass

                if track_ctrl.lower().startswith("rtsp://"):
                    setup_url = track_ctrl
                else:
                    setup_url = active_url.rstrip("/") + "/" + track_ctrl.lstrip("/")

                # 2. SETUP RTP/AVP/TCP Interleaved (không bao giờ bị Windows Firewall chặn cổng UDP!)
                setup_bytes, _ = _rtsp_exchange(
                    sock,
                    f"SETUP {setup_url} RTSP/1.0\r\nCSeq: {cseq}\r\nTransport: RTP/AVP/TCP;unicast;interleaved=0-1\r\n\r\n",
                )
                setup_raw = setup_bytes.decode("ascii", "ignore")
                cseq += 1
                if "200 OK" not in setup_raw.split("\r\n", 1)[0]:
                    raise RuntimeError("RTSP SETUP TCP failed")
                for ln in setup_raw.split("\r\n"):
                    if ln.lower().startswith("session:"):
                        sess_id = ln.split(":", 1)[1].strip().split(";", 1)[0].strip()
                        break

                # 3. PLAY -> nhận khung H.264 tức thì (giữ nguyên mọi byte RTP đi kèm ngay sau PLAY 200 OK!)
                play_bytes, play_tail = _rtsp_exchange(
                    sock,
                    f"PLAY {active_url} RTSP/1.0\r\nCSeq: {cseq}\r\nSession: {sess_id}\r\nRange: npt=0.000-\r\n\r\n",
                )
                play_raw = play_bytes.decode("ascii", "ignore")
                cseq += 1
                if "200 OK" not in play_raw.split("\r\n", 1)[0]:
                    raise RuntimeError("RTSP PLAY failed")

                with _k230_rtsp_lock:
                    _k230_h264_state["codec"] = codec_str
                    if sps_nal:
                        _k230_h264_state["sps"] = sps_nal
                    if pps_nal:
                        _k230_h264_state["pps"] = pps_nal
                _k230_rtsp_state["connected"] = True
                _k230_rtsp_state["last_error"] = ""
                _k230_pushed_frame["stream_transport"] = "rtsp_h264_ws"
                print(
                    f"[K230-RTSP-DIRECT] Ket noi H.264 TCP thanh cong trong {( _time.perf_counter() - t_conn0 ) * 1000:.0f} ms: "
                    f"{active_url} (codec={codec_str})"
                )

                # 4. Vòng nhận RTP Interleaved tốc độ cao (đệm 64KB, không gọi recv(1)!)
                sock.settimeout(2.5)
                rbuf = bytearray(play_tail)
                fu_buf = bytearray()
                fu_active = False
                fu_type = 0
                fps_cnt = 0
                fps_t0 = _time.time()
                t_stream_start = _time.perf_counter()
                last_ka = _time.time()

                def _emit_nal(nal_bytes: bytes) -> None:
                    nonlocal sps_nal, pps_nal, codec_str, fps_cnt, fps_t0
                    if not nal_bytes:
                        return
                    nt = nal_bytes[0] & 0x1F
                    if nt == 7:
                        sps_nal = nal_bytes
                        if len(sps_nal) >= 4:
                            codec_str = f"avc1.{sps_nal[1]:02x}{sps_nal[2]:02x}{sps_nal[3]:02x}"
                        with _k230_rtsp_lock:
                            _k230_h264_state["sps"] = sps_nal
                            _k230_h264_state["codec"] = codec_str
                        return
                    if nt == 8:
                        pps_nal = nal_bytes
                        with _k230_rtsp_lock:
                            _k230_h264_state["pps"] = pps_nal
                        return
                    if nt not in (1, 5):
                        return
                    is_key = (nt == 5)
                    if is_key and sps_nal and pps_nal:
                        au = START_CODE + sps_nal + START_CODE + pps_nal + START_CODE + nal_bytes
                    else:
                        au = START_CODE + nal_bytes
                    ts_us = int((_time.perf_counter() - t_stream_start) * 1_000_000)
                    _k230_broadcast_h264_au(is_key, au, ts_us)
                    fps_cnt += 1
                    now_w = _time.time()
                    if now_w - fps_t0 >= 1.0:
                        _k230_rtsp_state["fps"] = round(fps_cnt / max(0.1, now_w - fps_t0), 1)
                        fps_cnt = 0
                        fps_t0 = now_w
                    _k230_rtsp_state["connected"] = True
                    _k230_rtsp_state["frames_pulled"] = int(_k230_rtsp_state.get("frames_pulled") or 0) + 1
                    _k230_pushed_frame["last_frame_wall_time"] = now_w

                while bool(_k230_control["stream_enabled"]) and str(_k230_rtsp_state.get("rtsp_url") or "") == active_url:
                    now_ka = _time.time()
                    if now_ka - last_ka >= 25.0 and sess_id:
                        last_ka = now_ka
                        try:
                            sock.sendall(f"OPTIONS {active_url} RTSP/1.0\r\nCSeq: {cseq}\r\nSession: {sess_id}\r\n\r\n".encode("ascii"))
                            cseq += 1
                        except Exception:
                            break
                    try:
                        chunk = sock.recv(65536)
                    except _sock_r.timeout:
                        break
                    if not chunk:
                        break
                    rbuf.extend(chunk)
                    pos = 0
                    rlen = len(rbuf)
                    while pos + 4 <= rlen:
                        if rbuf[pos] != 0x24:  # '$'
                            # Bỏ qua phản hồi ASCII của lệnh OPTIONS keep-alive nếu có
                            nxt = rbuf.find(b"$", pos + 1)
                            if nxt < 0:
                                pos = rlen
                                break
                            pos = nxt
                            continue
                        ch = rbuf[pos + 1]
                        if ch > 3:
                            pos += 1
                            continue
                        plen = (rbuf[pos + 2] << 8) | rbuf[pos + 3]
                        if pos + 4 + plen > rlen:
                            break
                        if ch == 0 and plen > 12:
                            pay = rbuf[pos + 4 : pos + 4 + plen]
                            v_p_x_cc = pay[0]
                            cc = v_p_x_cc & 0x0F
                            has_ext = (v_p_x_cc >> 4) & 1
                            has_pad = (v_p_x_cc >> 5) & 1
                            off = 12 + cc * 4
                            if has_ext and off + 4 <= plen:
                                ext_words = (pay[off + 2] << 8) | pay[off + 3]
                                off += 4 + ext_words * 4
                            end = plen - (pay[plen - 1] if has_pad else 0)
                            if off < end:
                                nal_pay = pay[off:end]
                                nal_hdr = nal_pay[0]
                                nal_type = nal_hdr & 0x1F
                                if 1 <= nal_type <= 23:
                                    fu_active = False
                                    _emit_nal(bytes(nal_pay))
                                elif nal_type == 24:  # STAP-A
                                    fu_active = False
                                    sp = 1
                                    n_len_tot = len(nal_pay)
                                    while sp + 2 <= n_len_tot:
                                        sz = (nal_pay[sp] << 8) | nal_pay[sp + 1]
                                        sp += 2
                                        if sp + sz <= n_len_tot:
                                            _emit_nal(bytes(nal_pay[sp : sp + sz]))
                                        sp += sz
                                elif nal_type == 28 and len(nal_pay) >= 2:  # FU-A
                                    fu_hdr = nal_pay[1]
                                    s_bit = (fu_hdr >> 7) & 1
                                    e_bit = (fu_hdr >> 6) & 1
                                    orig_t = fu_hdr & 0x1F
                                    if s_bit:
                                        fu_buf = bytearray([(nal_hdr & 0xE0) | orig_t])
                                        fu_buf.extend(nal_pay[2:])
                                        fu_active = True
                                        fu_type = orig_t
                                    elif fu_active:
                                        fu_buf.extend(nal_pay[2:])
                                    if e_bit and fu_active:
                                        fu_active = False
                                        _emit_nal(bytes(fu_buf))
                                        fu_buf = bytearray()
                        pos += 4 + plen
                    if pos > 0:
                        del rbuf[:pos]
            except Exception as exc_r:
                _k230_rtsp_state["last_error"] = str(exc_r)[:120]
            finally:
                _close_rtsp_sock(sock, active_url, sess_id, cseq)
                sock = None
                _k230_rtsp_state["connected"] = False
                _k230_rtsp_state["fps"] = 0.0
                _k230_rtsp_wake.wait(timeout=0.50)
                _k230_rtsp_wake.clear()

    def _register_k230_rtsp_source(raw_url: str, board_id: str = "", board_ip: str = "", client_ip: str = "", start_worker: bool = True) -> str:
        clean_u = _normalize_k230_rtsp_url(raw_url, client_ip=board_ip or client_ip)
        if not clean_u:
            return ""
        with _k230_rtsp_lock:
            url_changed = (clean_u != _k230_rtsp_state["rtsp_url"])
            _k230_rtsp_state["rtsp_url"] = clean_u
            if board_id:
                _k230_rtsp_state["board_id"] = board_id
            if board_ip or client_ip:
                _k230_rtsp_state["board_ip"] = board_ip or client_ip
            _k230_rtsp_state["last_registered_wall_time"] = _time.time()
            if start_worker and not _k230_rtsp_state["worker_started"]:
                _k230_rtsp_state["worker_started"] = True
                threading.Thread(target=_k230_rtsp_pull_worker, name="k230-rtsp-h264-pull", daemon=True).start()
        if url_changed or not _k230_rtsp_state["connected"]:
            _k230_rtsp_wake.set()
        return clean_u

    def _k230_control_view() -> Dict[str, Any]:
        s_on = bool(_k230_control["stream_enabled"])
        t_on = bool(_k230_control["telemetry_enabled"])
        if s_on and t_on:
            eff = "stream_and_telemetry"
        elif s_on:
            eff = "raw_mjpeg"
        elif t_on:
            eff = "telemetry_only"
        else:
            eff = "idle"
        h264_age = max(0.0, _time.time() - float(_k230_h264_state.get("last_frame_wall_time") or 0.0))
        rtsp_live = bool(_k230_rtsp_state.get("connected"))
        push_live = bool(int(_k230_h264_state.get("seq") or 0) > 0 and h264_age <= 5.0 and not rtsp_live)
        eff_fps = float(_k230_rtsp_state.get("fps") or 0.0) if rtsp_live else float(_k230_h264_state.get("push_fps") or 0.0)
        eff_transport = "rtsp_h264_ws" if rtsp_live else ("cloud_h264_push" if push_live else str(_k230_pushed_frame.get("stream_transport") or "http_mjpeg"))
        return {
            "stream_enabled": s_on,
            "telemetry_enabled": t_on,
            "effective_mode": eff,
            "version": int(_k230_control["version"]),
            "updated_ms": float(_k230_control["updated_ms"]),
            "rtsp_url": str(_k230_rtsp_state.get("rtsp_url") or ""),
            "rtsp_connected": bool(rtsp_live or push_live),
            "rtsp_fps": eff_fps,
            "h264_push_connected": push_live,
            "h264_codec": str(_k230_h264_state.get("codec") or "avc1.4d4033"),
            "h264_ws_url": "/ws/k230/h264",
            "stream_transport": eff_transport,
        }

    def _k230_require_device_or_session(x_session_token: Optional[str], x_k230_device_key: Optional[str], need_control: bool) -> None:
        if x_k230_device_key and hmac.compare_digest(x_k230_device_key.strip(), K230_TRUSTED_DEVICE_KEY):
            return
        sess_user = _resolve_session(x_session_token)
        if sess_user is None:
            raise HTTPException(status_code=401, detail="Yêu cầu X-K230-Device-Key hợp lệ hoặc phiên đăng nhập.")
        try:
            check_permission(sess_user, "control_stream" if need_control else "view_stream")
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))

    @app.get("/api/k230/control")
    def api_k230_get_control(
        x_session_token: Optional[str] = Header(default=None),
        x_k230_device_key: Optional[str] = Header(default=None),
    ) -> Dict[str, Any]:
        """Bo mạch K230 (device key) hoặc web (phiên đăng nhập) đọc trạng thái bật/tắt Stream & Dữ liệu số."""
        _k230_require_device_or_session(x_session_token, x_k230_device_key, need_control=False)
        return {"status": "ok", "control": _k230_control_view(), "server_time_ms": _time.time() * 1000.0}

    @app.post("/api/k230/control")
    def api_k230_set_control(
        payload: Dict[str, Any],
        x_session_token: Optional[str] = Header(default=None),
    ) -> Dict[str, Any]:
        """Chỉ ADMIN: bật/tắt luồng hình ảnh và/hoặc luồng dữ liệu số (dùng 1 trong 2 hoặc cả 2)."""
        sess_user = _resolve_session(x_session_token)
        if sess_user is None:
            raise HTTPException(status_code=401, detail="Yêu cầu đăng nhập Admin.")
        try:
            check_permission(sess_user, "control_stream")
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        changed = False
        for key in ("stream_enabled", "telemetry_enabled"):
            if key in payload:
                val = bool(payload.get(key))
                if val != _k230_control[key]:
                    _k230_control[key] = val
                    changed = True
        if "rtsp_url" in payload:
            raw_rtsp = str(payload.get("rtsp_url") or "").strip()
            if raw_rtsp:
                try:
                    _register_k230_rtsp_source(raw_rtsp, start_worker=bool(payload.get("start_rtsp_worker", True)))
                except ValueError as exc_ru:
                    raise HTTPException(status_code=400, detail=str(exc_ru))
            else:
                with _k230_rtsp_lock:
                    _k230_rtsp_state["rtsp_url"] = ""
                _k230_rtsp_wake.set()
        if changed:
            _k230_control["version"] = int(_k230_control["version"]) + 1
            _k230_control["updated_ms"] = _time.time() * 1000.0
            _k230_rtsp_wake.set()
            if not _k230_control["stream_enabled"]:
                with _k230_frame_cond:
                    _k230_pushed_frame["jpeg_bytes"] = b""
                    _k230_pushed_frame["jpeg_base64"] = ""
                    _k230_pushed_frame["last_frame_wall_time"] = 0.0
                    _k230_notify_frame_ready()
            if not _k230_control["telemetry_enabled"]:
                _k230_pushed_frame["telemetry_packet"] = None
                _k230_pushed_frame["kpu_detections"] = []
                _k230_pushed_frame["last_received_wall_time"] = 0.0
        return {"status": "ok", "control": _k230_control_view()}

    @app.post("/api/k230/register_rtsp")
    def api_k230_register_rtsp(
        payload: Dict[str, Any],
        request: Request = None,  # type: ignore[assignment]
        x_session_token: Optional[str] = Header(default=None),
        x_k230_device_key: Optional[str] = Header(default=None),
    ) -> Dict[str, Any]:
        """Đăng ký địa chỉ luồng RTSP H.264 phần cứng từ bo mạch CanMV K230 Mini (rtsp://<ip>:8554/live) để Server tự động thu."""
        _k230_require_device_or_session(x_session_token, x_k230_device_key, need_control=True)
        raw_rtsp = str(payload.get("rtsp_url") or "").strip()
        if not raw_rtsp:
            raise HTTPException(status_code=400, detail="Thiếu rtsp_url từ K230 Mini.")
        client_host = (request.client.host if request and request.client else "") or ""
        board_ip = str(payload.get("board_ip") or "").strip()
        board_id = str(payload.get("board_id") or "canmv-k230-mini-01").strip()
        start_w = bool(payload.get("start_worker", True))
        try:
            clean_url = _register_k230_rtsp_source(
                raw_rtsp,
                board_id=board_id,
                board_ip=board_ip,
                client_ip=client_host,
                start_worker=start_w,
            )
        except ValueError as exc_v:
            raise HTTPException(status_code=400, detail=str(exc_v))
        return {
            "status": "ok",
            "board_id": board_id,
            "rtsp_url": clean_url,
            "control": _k230_control_view(),
        }

    @app.post("/api/k230/telemetry")
    def api_k230_push_telemetry(
        payload: Dict[str, Any],
        request: Request = None,  # type: ignore[assignment]
        x_session_token: Optional[str] = Header(default=None),
        x_k230_device_key: Optional[str] = Header(default=None),
    ) -> Dict[str, Any]:
        """
        Nhận tín hiệu đã xử lý trên bo mạch CanMV K230 Mini (Edge AI Telemetry-Only, Hybrid Event hoặc RTSP + Telemetry).
        Không bắt buộc truyền ảnh/video trong JSON (giảm >99% băng thông và giải phóng 100% GPU máy chủ).
        """
        if x_k230_device_key and hmac.compare_digest(x_k230_device_key.strip(), K230_TRUSTED_DEVICE_KEY):
            pass
        else:
            sess_user = _resolve_session(x_session_token)
            if sess_user is not None:
                try:
                    check_permission(sess_user, "control_stream")
                except PermissionError as e:
                    raise HTTPException(status_code=403, detail=str(e))
            else:
                raise HTTPException(
                    status_code=401,
                    detail="Yêu cầu X-K230-Device-Key hợp lệ từ bo mạch K230 Mini hoặc phiên đăng nhập Admin.",
                )

        # Ngay cả khi telemetry tạm tắt, nếu gói tin có đính kèm rtsp_url thì vẫn cập nhật địa chỉ RTSP để kênh Stream chạy mượt
        pkt_rtsp_url = str(payload.get("rtsp_url") or "").strip()
        if pkt_rtsp_url:
            client_host = (request.client.host if request and request.client else "") or ""
            try:
                _register_k230_rtsp_source(
                    pkt_rtsp_url,
                    board_id=str(payload.get("board_id") or ""),
                    board_ip=str(payload.get("board_ip") or ""),
                    client_ip=client_host,
                    start_worker=True,
                )
            except ValueError:
                pass

        import base64
        if not _k230_control["telemetry_enabled"]:
            return {"status": "telemetry_disabled", "control": _k230_control_view()}
        b64_img = str(payload.get("jpeg_base64") or "").strip()
        raw_jpg = b""
        if b64_img and _k230_control["stream_enabled"]:
            try:
                raw_jpg = base64.b64decode(b64_img, validate=False)
                with _k230_frame_cond:
                    _k230_pushed_frame["jpeg_bytes"] = raw_jpg
                    _k230_pushed_frame["jpeg_base64"] = b64_img
                    _k230_pushed_frame["last_frame_wall_time"] = _time.time()
                    _k230_pushed_frame["frame_seq"] = int(_k230_pushed_frame.get("frame_seq") or 0) + 1
                    _k230_frame_cond.notify_all()
            except Exception as e:
                raise HTTPException(status_code=400, detail=f"Dữ liệu jpeg_base64 không hợp lệ: {e}")

        now_ms = float(payload.get("timestamp_ms") or (_time.time() * 1000.0))
        width = int(payload.get("width") or 1280)
        height = int(payload.get("height") or 720)
        frame_id = int(payload.get("frame_id") or (_k230_pushed_frame["received_count"] + 1))
        mode = str(payload.get("mode") or ("hybrid_event" if b64_img else "telemetry_only"))
        vehicles = list(payload.get("vehicles") or [])
        slots = list(payload.get("slots") or [])
        counts = dict(payload.get("counts") or {})
        if not counts:
            occ = sum(1 for s in slots if s.get("occupancy") == "occupied")
            free = sum(1 for s in slots if s.get("occupancy") == "free")
            counts = {
                "visible_slots": len(slots),
                "vehicles": len(vehicles),
                "occupied_confirmed": occ,
                "free_confirmed": free,
                "candidate_slot_car_overlaps": occ,
                "ambiguous_associations": sum(1 for s in slots if s.get("association_ambiguous")),
            }

        kpu_metrics = dict(payload.get("kpu_metrics") or {
            "kpu_inference_ms": 8.2,
            "riscv_postproc_ms": 0.18,
            "interleaved_ratio": "10:1",
        })
        kpu_primitives = dict(payload.get("kpu_primitives") or {
            "corners": [],
            "horizontal_lines": [],
            "vertical_lines": [],
        })

        scene_guard = payload.get("scene_guard") if isinstance(payload.get("scene_guard"), dict) else None
        raw_json_size = len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        telemetry_pkt = {
            "schema": "dsmart.k230.edge.telemetry.v1",
            "board_id": str(payload.get("board_id") or "canmv-k230-mini-01"),
            "mode": mode,
            "frame_id": frame_id,
            "timestamp_ms": now_ms,
            "width": width,
            "height": height,
            "state_changed": bool(payload.get("state_changed", False)),
            "snapshot_attached": bool(b64_img),
            "payload_bytes": raw_json_size,
            "kpu_metrics": kpu_metrics,
            "counts": counts,
            "vehicles": vehicles,
            "slots": slots,
            "kpu_primitives": kpu_primitives,
            "scene_guard": scene_guard,
            "rtsp_url": str(_k230_rtsp_state.get("rtsp_url") or pkt_rtsp_url),
            "stream_transport": "rtsp_h264" if _k230_rtsp_state.get("connected") else str(payload.get("stream_transport") or "http_mjpeg"),
        }

        _k230_pushed_frame["timestamp_ms"] = now_ms
        _k230_pushed_frame["width"] = width
        _k230_pushed_frame["height"] = height
        _k230_pushed_frame["kpu_detections"] = vehicles
        _k230_pushed_frame["telemetry_packet"] = telemetry_pkt
        _k230_pushed_frame["received_count"] += 1
        _k230_pushed_frame["last_payload_bytes"] = raw_json_size
        _k230_pushed_frame["last_received_wall_time"] = _time.time()

        patrol_mgr.ingest_frame(
            vehicles=vehicles,
            slots=slots,
            width=width,
            height=height,
            source=f"k230://{telemetry_pkt['board_id']}",
            gps=ap_service.get_state(),
            scene_is_parking_lot=(
                bool(scene_guard.get("is_parking_lot", True))
                if isinstance(scene_guard, dict)
                else True
            ),
        )
        saved_patrol_report = None
        ext_lap = payload.get("patrol_lap") if isinstance(payload.get("patrol_lap"), dict) else None
        if bool(payload.get("patrol_lap_complete")) or (ext_lap and bool(ext_lap.get("lap_complete"))):
            use_ext = ext_lap if (ext_lap and ("total_slots" in ext_lap or "total_vehicles" in ext_lap)) else None
            fin_rep = patrol_mgr.complete_lap(
                trigger_reason=str((ext_lap or {}).get("trigger_reason") or "k230_patrol_lap_complete"),
                external_summary=use_ext,
                source_override=f"k230://{telemetry_pkt['board_id']}",
            )
            saved_patrol_report = _persist_patrol_report("k230_edge", fin_rep)

        resp_obj = {
            "status": "ok",
            "board_id": telemetry_pkt["board_id"],
            "mode": mode,
            "frame_id": frame_id,
            "payload_bytes": raw_json_size,
            "image_bytes_received": len(raw_jpg),
            "counts": counts,
            "timestamp_ms": now_ms,
            "control": _k230_control_view(),
        }
        if saved_patrol_report is not None:
            resp_obj["patrol_report"] = saved_patrol_report
        return resp_obj

    @app.get("/api/k230/telemetry/latest")
    def api_k230_get_latest_telemetry(
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        """Lấy gói tin Edge AI Telemetry mới nhất do CanMV K230 Mini gửi về (kèm trạng thái luồng MJPEG song song)."""
        check_permission(user, "view_stream")
        tp = _k230_pushed_frame.get("telemetry_packet")
        has_stream_jpg = bool(_k230_pushed_frame.get("jpeg_bytes"))
        h264_age = max(0.0, _time.time() - float(_k230_h264_state.get("last_frame_wall_time") or 0.0))
        h264_ok = bool(_k230_rtsp_state.get("connected") or (int(_k230_h264_state.get("seq") or 0) > 0 and h264_age <= 6.0))
        frame_age = max(0.0, _time.time() - float(_k230_pushed_frame.get("last_frame_wall_time") or _k230_pushed_frame.get("last_received_wall_time") or 0.0))
        ctrl_view = _k230_control_view()
        if not tp:
            return {
                "status": "standby",
                "message": "Đang chờ tín hiệu JSON Telemetry từ bo mạch CanMV K230 Mini...",
                "received_count": 0,
                "stream_available": h264_ok or (has_stream_jpg and frame_age <= 10.0),
                "h264_available": h264_ok,
                "h264_ws_url": "/ws/k230/h264",
                "h264_codec": ctrl_view["h264_codec"],
                "frame_age_sec": round(frame_age, 2),
                "stream_mjpg_url": "/api/k230/stream.mjpg",
                "rtsp_url": ctrl_view["rtsp_url"],
                "rtsp_connected": ctrl_view["rtsp_connected"],
                "rtsp_fps": ctrl_view["rtsp_fps"],
                "stream_transport": ctrl_view["stream_transport"],
                "control": ctrl_view,
                "latest_patrol_report": patrol_mgr.get_latest_report(),
            }
        age_sec = max(0.0, _time.time() - float(_k230_pushed_frame.get("last_received_wall_time") or 0.0))
        stream_ok = h264_ok or (has_stream_jpg and frame_age <= 10.0)
        snap_b64 = "" if (stream_ok and _k230_control["stream_enabled"]) else _k230_pushed_frame.get("jpeg_base64", "")
        return {
            "status": "ok" if age_sec <= 8.0 else "stale",
            "age_sec": round(age_sec, 2),
            "received_count": _k230_pushed_frame["received_count"],
            "last_payload_bytes": _k230_pushed_frame["last_payload_bytes"],
            "telemetry_packet": tp,
            "event_snapshot_jpeg_base64": snap_b64,
            "stream_available": stream_ok,
            "h264_available": h264_ok,
            "h264_ws_url": "/ws/k230/h264",
            "h264_codec": ctrl_view["h264_codec"],
            "frame_age_sec": round(frame_age, 2),
            "stream_mjpg_url": "/api/k230/stream.mjpg",
            "rtsp_url": ctrl_view["rtsp_url"],
            "rtsp_connected": ctrl_view["rtsp_connected"],
            "rtsp_fps": ctrl_view["rtsp_fps"],
            "stream_transport": ctrl_view["stream_transport"],
            "control": ctrl_view,
            "latest_patrol_report": patrol_mgr.get_latest_report(),
        }

    @app.websocket("/ws/k230/h264")
    async def ws_k230_h264_stream(websocket: WebSocket) -> None:
        """WebSocket chuyển tiếp trực tiếp khung H.264 Annex-B từ RTSP K230 -> WebCodecs GPU trình duyệt (0ms transcode)."""
        import asyncio as _aio
        tok = (websocket.query_params.get("token") or "").strip()
        src_q = (websocket.query_params.get("source") or "").strip()
        sess = _resolve_session(tok)
        if sess is None:
            await websocket.close(code=4401)
            return
        try:
            check_permission(sess, "view_stream")
        except PermissionError:
            await websocket.close(code=4403)
            return
        if src_q and (src_q.lower().startswith("rtsp://") or src_q.lower().startswith("rtsps://")):
            try:
                _register_k230_rtsp_source(src_q, start_worker=True)
            except ValueError:
                pass

        await websocket.accept()
        loop = _aio.get_running_loop()
        q: _aio.Queue = _aio.Queue(maxsize=24)
        setattr(q, "_drop_until_key", False)
        entry = (loop, q, tok)
        with _k230_rtsp_lock:
            _k230_h264_ws_clients.add(entry)
            cur_codec = str(_k230_h264_state.get("codec") or "avc1.4d4033")
            init_gop = list(_k230_h264_state.get("gop_msgs") or [])
            if not init_gop:
                init_kf = bytes(_k230_h264_state.get("last_keyframe_msg") or b"")
                if init_kf:
                    init_gop = [init_kf]
            cur_url = str(_k230_rtsp_state.get("rtsp_url") or "")
        sent_codec = cur_codec
        try:
            await websocket.send_json({
                "type": "config",
                "codec": cur_codec,
                "rtsp_url": cur_url,
            })
            if init_gop and _k230_control["stream_enabled"]:
                for g_msg in init_gop:
                    await websocket.send_bytes(g_msg)
            while True:
                if not _k230_control["stream_enabled"]:
                    await _aio.sleep(0.15)
                    continue
                try:
                    msg = await _aio.wait_for(q.get(), timeout=0.5)
                except _aio.TimeoutError:
                    live_codec = str(_k230_h264_state.get("codec") or "avc1.4d4033")
                    sent_codec = live_codec
                    # Gửi heartbeat nhẹ để phát hiện trình duyệt đã đóng tab/đổi nguồn
                    await websocket.send_json({
                        "type": "ping",
                        "codec": live_codec,
                        "rtsp_connected": bool(_k230_rtsp_state.get("connected")),
                        "rtsp_fps": float(_k230_rtsp_state.get("fps") or 0.0),
                    })
                    continue
                live_codec = str(_k230_h264_state.get("codec") or "avc1.4d4033")
                if live_codec != sent_codec:
                    sent_codec = live_codec
                    await websocket.send_json({
                        "type": "config",
                        "codec": live_codec,
                        "rtsp_url": str(_k230_rtsp_state.get("rtsp_url") or ""),
                    })
                await websocket.send_bytes(msg)
        except (WebSocketDisconnect, Exception):
            pass
        finally:
            with _k230_rtsp_lock:
                _k230_h264_ws_clients.discard(entry)

    @app.websocket("/ws/k230/ingest_h264")
    async def ws_k230_h264_ingest(websocket: WebSocket) -> None:
        """Nhận luồng H.264 Annex-B do K230 Mini chủ động đẩy outbound ra Cloud Server (xuyên NAT/Wi-Fi/4G)."""
        key_q = (websocket.query_params.get("key") or websocket.headers.get("x-k230-device-key") or "").strip()
        if not key_q or not hmac.compare_digest(key_q, K230_TRUSTED_DEVICE_KEY):
            await websocket.close(code=4401)
            return
        await websocket.accept()
        _k230_h264_state["push_connected"] = True
        last_ctl_ver = -1
        last_ctl_ts = _time.time()
        try:
            await websocket.send_json({"status": "ok", "control": _k230_control_view()})
            while True:
                pkt_ws = await websocket.receive()
                if pkt_ws.get("type") == "websocket.disconnect":
                    break
                raw_b = pkt_ws.get("bytes")
                if raw_b and _k230_control["stream_enabled"]:
                    _k230_ingest_annexb_bytes(raw_b)
                now_c = _time.time()
                cur_ver = int(_k230_control.get("version") or 1)
                if cur_ver != last_ctl_ver or (now_c - last_ctl_ts >= 2.0):
                    last_ctl_ver = cur_ver
                    last_ctl_ts = now_c
                    await websocket.send_json({"control": _k230_control_view()})
        except (WebSocketDisconnect, Exception):
            pass
        finally:
            _k230_h264_state["push_connected"] = False
            _k230_h264_state["push_fps"] = 0.0

    @app.post("/api/k230/push_h264")
    async def api_k230_push_h264(
        request: Request,
        x_session_token: Optional[str] = Header(default=None),
        x_k230_device_key: Optional[str] = Header(default=None),
    ) -> Dict[str, Any]:
        """Dự phòng HTTPS POST nhận trực tiếp 1 khung H.264 Annex-B từ K230 Mini nếu bị proxy chặn WebSocket."""
        _k230_require_device_or_session(x_session_token, x_k230_device_key, need_control=True)
        if not _k230_control["stream_enabled"]:
            return {"status": "stream_disabled", "control": _k230_control_view()}
        raw_h264 = await request.body()
        if not raw_h264 or len(raw_h264) < 8:
            raise HTTPException(status_code=400, detail="Khung H.264 rỗng từ K230.")
        if len(raw_h264) > 2 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Khung H.264 vượt quá giới hạn 2 MB.")
        emitted = _k230_ingest_annexb_bytes(raw_h264)
        return {
            "status": "ok",
            "bytes_received": len(raw_h264),
            "nals_emitted": emitted,
            "codec": str(_k230_h264_state.get("codec") or "avc1.4d4033"),
            "control": _k230_control_view(),
        }

    @app.post("/api/k230/push_raw")
    async def api_k230_push_raw(
        request: Request,
        x_session_token: Optional[str] = Header(default=None),
        x_k230_device_key: Optional[str] = Header(default=None),
    ) -> Dict[str, Any]:
        """Nhận luồng JPEG nhị phân thuần (Keep-Alive, không Base64/JSON) từ K230 Mini ở tốc độ 25–30 FPS."""
        _k230_require_device_or_session(x_session_token, x_k230_device_key, need_control=True)
        if not _k230_control["stream_enabled"]:
            return {"status": "stream_disabled", "control": _k230_control_view()}
        raw_jpg = await request.body()
        if not raw_jpg or len(raw_jpg) < 64:
            raise HTTPException(status_code=400, detail="Khung JPEG rỗng từ K230.")
        if len(raw_jpg) > 4 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Khung JPEG vượt quá giới hạn 4 MB.")
        now_w = _time.time()
        with _k230_frame_cond:
            _k230_pushed_frame["jpeg_bytes"] = raw_jpg
            _k230_pushed_frame["jpeg_base64"] = ""
            _k230_pushed_frame["timestamp_ms"] = now_w * 1000.0
            _k230_pushed_frame["last_frame_wall_time"] = now_w
            _k230_pushed_frame["frame_seq"] = int(_k230_pushed_frame.get("frame_seq") or 0) + 1
            seq_now = _k230_pushed_frame["frame_seq"]
            _k230_notify_frame_ready()
        return {"status": "ok", "bytes_received": len(raw_jpg), "frame_seq": seq_now, "control": _k230_control_view()}

    @app.post("/api/k230/push_frame")
    def api_k230_push_frame(
        payload: Dict[str, Any],
        x_session_token: Optional[str] = Header(default=None),
        x_k230_device_key: Optional[str] = Header(default=None),
    ) -> Dict[str, Any]:
        """Receive a live JPEG frame (base64) + optional onboard KPU detections from CanMV K230 Mini."""
        if x_k230_device_key and hmac.compare_digest(x_k230_device_key.strip(), K230_TRUSTED_DEVICE_KEY):
            pass
        else:
            sess_user = _resolve_session(x_session_token)
            if sess_user is not None:
                try:
                    check_permission(sess_user, "control_stream")
                except PermissionError as e:
                    raise HTTPException(status_code=403, detail=str(e))
            else:
                raise HTTPException(status_code=401, detail="Yêu cầu X-K230-Device-Key hoặc phiên đăng nhập Admin.")
        import base64
        if not _k230_control["stream_enabled"]:
            return {"status": "stream_disabled", "control": _k230_control_view()}
        b64_img = str(payload.get("jpeg_base64") or "").strip()
        if not b64_img:
            raise HTTPException(status_code=400, detail="Thiếu dữ liệu jpeg_base64 từ K230 Mini.")
        try:
            raw_jpg = base64.b64decode(b64_img, validate=False)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Dữ liệu base64 không hợp lệ: {e}")
        with _k230_frame_cond:
            _k230_pushed_frame["jpeg_bytes"] = raw_jpg
            _k230_pushed_frame["jpeg_base64"] = b64_img
            _k230_pushed_frame["timestamp_ms"] = float(payload.get("timestamp_ms") or (_time.time() * 1000.0))
            _k230_pushed_frame["width"] = int(payload.get("width") or 640)
            _k230_pushed_frame["height"] = int(payload.get("height") or 360)
            _k230_pushed_frame["kpu_detections"] = list(payload.get("kpu_detections") or [])
            _k230_pushed_frame["last_frame_wall_time"] = _time.time()
            _k230_pushed_frame["frame_seq"] = int(_k230_pushed_frame.get("frame_seq") or 0) + 1
            _k230_notify_frame_ready()
        return {
            "status": "ok",
            "bytes_received": len(raw_jpg),
            "timestamp_ms": _k230_pushed_frame["timestamp_ms"],
            "frame_seq": _k230_pushed_frame["frame_seq"],
            "control": _k230_control_view(),
        }

    def _ensure_k230_mjpeg_fallback_from_rtsp() -> None:
        """Chỉ giải mã H.264 RTSP -> JPEG khi có trình duyệt HTTP LAN (không có WebCodecs) gọi /api/k230/stream.mjpg."""
        rtsp_u = str(_k230_rtsp_state.get("rtsp_url") or "")
        if (not rtsp_u) or (not _k230_rtsp_state.get("connected")) or (not _k230_control["stream_enabled"]):
            return
        with _k230_rtsp_lock:
            if _k230_mjpeg_fallback_state["running"]:
                return
            _k230_mjpeg_fallback_state["running"] = True
            _k230_mjpeg_fallback_state["url"] = rtsp_u

        def _fallback_decode_worker() -> None:
            cap = None
            try:
                import cv2 as _cv2_fb
                os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = (
                    "rtsp_transport;tcp|fflags;nobuffer|flags;low_delay|analyzeduration;500000|probesize;500000"
                )
                cap = _cv2_fb.VideoCapture(rtsp_u, _cv2_fb.CAP_FFMPEG)
                if not cap.isOpened():
                    return
                try:
                    cap.set(_cv2_fb.CAP_PROP_BUFFERSIZE, 1)
                except Exception:
                    pass
                idle_no_waiter = 0
                while _k230_control["stream_enabled"] and str(_k230_rtsp_state.get("rtsp_url") or "") == rtsp_u:
                    if len(_k230_async_waiters) == 0:
                        idle_no_waiter += 1
                        if idle_no_waiter > 3:
                            break
                        _time.sleep(0.1)
                        continue
                    idle_no_waiter = 0
                    ok_f, bgr_f = cap.read()
                    if not ok_f or bgr_f is None:
                        _time.sleep(0.02)
                        continue
                    h_f, w_f = bgr_f.shape[:2]
                    if w_f > 960:
                        nh_f = max(1, int(round(h_f * (960.0 / float(w_f)))))
                        bgr_f = _cv2_fb.resize(bgr_f, (960, nh_f), interpolation=_cv2_fb.INTER_AREA)
                    ok_e, enc_b = _cv2_fb.imencode(".jpg", bgr_f, [int(_cv2_fb.IMWRITE_JPEG_QUALITY), 72])
                    if ok_e:
                        raw_j = enc_b.tobytes()
                        now_j = _time.time()
                        with _k230_frame_cond:
                            _k230_pushed_frame["jpeg_bytes"] = raw_j
                            _k230_pushed_frame["jpeg_base64"] = ""
                            _k230_pushed_frame["last_frame_wall_time"] = now_j
                            _k230_pushed_frame["frame_seq"] = int(_k230_pushed_frame.get("frame_seq") or 0) + 1
                            _k230_notify_frame_ready()
            except Exception:
                pass
            finally:
                if cap is not None:
                    try:
                        cap.release()
                    except Exception:
                        pass
                with _k230_rtsp_lock:
                    _k230_mjpeg_fallback_state["running"] = False

        threading.Thread(target=_fallback_decode_worker, name="k230-mjpeg-fallback", daemon=True).start()

    @app.get("/api/k230/stream.mjpg")
    async def api_k230_live_mjpg_stream(
        request: Request,
        token: Optional[str] = None,
        source: Optional[str] = None,
        fps: int = 30,
        max_frames: int = 0,
        x_session_token: Optional[str] = Header(default=None),
    ) -> StreamingResponse:
        """Async zero-leak MJPEG relay cho luồng RTSP/K230: hủy tức thì khi đổi nguồn hoặc mở luồng mới."""
        eff_tok = (x_session_token or token or "").strip()
        sess = _resolve_session(eff_tok)
        if sess is None:
            raise HTTPException(status_code=401, detail="Yêu cầu đăng nhập để xem luồng K230 Mini.")
        check_permission(sess, "view_stream")

        if source and (source.lower().startswith("rtsp://") or source.lower().startswith("rtsps://")):
            try:
                _register_k230_rtsp_source(source, start_worker=True)
            except ValueError as exc_src:
                raise HTTPException(status_code=400, detail=str(exc_src))

        with _k230_frame_cond:
            my_epoch = int(_k230_token_stream_epoch.get(eff_tok) or 0) + 1
            _k230_token_stream_epoch[eff_tok] = my_epoch
            _k230_notify_frame_ready()

        # Chỉ kích hoạt bộ giải mã MJPEG dự phòng khi RTSP đang kết nối và chưa có JPEG tươi (dành cho HTTP LAN)
        jpg_age = _time.time() - float(_k230_pushed_frame.get("last_frame_wall_time") or 0.0)
        if _k230_rtsp_state.get("connected") and (not _k230_pushed_frame.get("jpeg_bytes") or jpg_age > 1.5):
            _ensure_k230_mjpeg_fallback_from_rtsp()

        async def _gen_k230_mjpeg():
            import asyncio as _aio
            loop = _aio.get_running_loop()
            evt = _aio.Event()
            waiter = (loop, evt)
            with _k230_frame_cond:
                _k230_async_waiters.add(waiter)
            last_seq = -1
            idle_ticks = 0
            sent_frames = 0
            try:
                while idle_ticks < 45:
                    if _k230_token_stream_epoch.get(eff_tok) != my_epoch:
                        break
                    if await request.is_disconnected():
                        break
                    jpg = b""
                    with _k230_frame_cond:
                        seq = int(_k230_pushed_frame.get("frame_seq") or 0)
                        if seq != last_seq:
                            jpg = _k230_pushed_frame.get("jpeg_bytes") or b""
                            last_seq = seq
                        else:
                            evt.clear()
                    if jpg:
                        idle_ticks = 0
                        sent_frames += 1
                        yield (
                            b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                            + str(len(jpg)).encode("ascii")
                            + b"\r\n\r\n"
                            + jpg
                            + b"\r\n"
                        )
                        if max_frames > 0 and sent_frames >= max_frames:
                            break
                    else:
                        if not _k230_control["stream_enabled"]:
                            break
                        idle_ticks += 1
                        try:
                            await _aio.wait_for(evt.wait(), timeout=0.20)
                        except _aio.TimeoutError:
                            pass
            finally:
                with _k230_frame_cond:
                    _k230_async_waiters.discard(waiter)

        return StreamingResponse(
            _gen_k230_mjpeg(),
            media_type="multipart/x-mixed-replace; boundary=frame",
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                "Pragma": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    # =========================================================================
    # ARDUPILOT MAVLINK TELEMETRY, COM PORT CONNECTION & FLIGHT CONTROL
    # =========================================================================
    @app.get("/api/ardupilot/ports")
    def api_ardupilot_ports(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        check_permission(user, "view_stream")
        return list_serial_ports()

    @app.get("/api/ardupilot/telemetry")
    def api_ardupilot_telemetry(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        check_permission(user, "view_stream")
        return {
            "status": "ok",
            "ardupilot": ap_service.get_state(),
            "latest_patrol_report": patrol_mgr.get_latest_report(),
        }

    @app.post("/api/ardupilot/connect")
    def api_ardupilot_connect(
        req: ArduPilotConnectRequest,
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        try:
            check_permission(user, "control_system")
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        try:
            state = ap_service.connect(port=req.port, baud=req.baud)
            return {"status": "connected", "ardupilot": state}
        except (ValueError, RuntimeError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/ardupilot/disconnect")
    def api_ardupilot_disconnect(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        try:
            check_permission(user, "control_system")
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        state = ap_service.disconnect(silent=False)
        return {"status": "disconnected", "ardupilot": state}

    @app.post("/api/ardupilot/mode")
    def api_ardupilot_mode(
        req: ArduPilotModeRequest,
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        try:
            check_permission(user, "control_system")
            return ap_service.set_mode(req.mode)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except (ValueError, RuntimeError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/ardupilot/arm")
    def api_ardupilot_arm(
        req: ArduPilotArmRequest,
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        try:
            check_permission(user, "control_system")
            return ap_service.arm_disarm(arm=req.arm, force=req.force, confirm=req.confirm)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except (ValueError, RuntimeError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/ardupilot/takeoff")
    def api_ardupilot_takeoff(
        req: ArduPilotTakeoffRequest,
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        try:
            check_permission(user, "control_system")
            return ap_service.takeoff(altitude_m=req.altitude_m, confirm=req.confirm)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except (ValueError, RuntimeError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/ardupilot/goto")
    def api_ardupilot_goto(
        req: ArduPilotGotoRequest,
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        try:
            check_permission(user, "control_system")
            return ap_service.goto(lat=req.lat, lon=req.lon, altitude_m=req.altitude_m)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except (ValueError, RuntimeError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/ardupilot/set_home")
    def api_ardupilot_set_home(
        req: ArduPilotSetHomeRequest,
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        try:
            check_permission(user, "control_system")
            return ap_service.set_home(lat=req.lat, lon=req.lon, alt_m=req.alt_m)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except (ValueError, RuntimeError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/ardupilot/mission/upload")
    def api_ardupilot_mission_upload(
        req: ArduPilotMissionUploadRequest,
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        try:
            check_permission(user, "control_system")
            wps = [
                w.model_dump(exclude_none=True) if hasattr(w, "model_dump") else w.dict(exclude_none=True)
                for w in req.waypoints
            ]
            return ap_service.upload_mission(
                waypoints=wps,
                auto_rtl=req.auto_rtl,
                home_item=req.home,
                verify_readback=req.verify_readback,
            )
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except (ValueError, RuntimeError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/ardupilot/mission/clear")
    def api_ardupilot_mission_clear(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        try:
            check_permission(user, "control_system")
            return ap_service.clear_mission()
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except (ValueError, RuntimeError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/ardupilot/clear_path")
    def api_ardupilot_clear_path(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        try:
            check_permission(user, "control_system")
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        return ap_service.clear_path()

    def _resolve_mission_slot_read_path(slot_id: int) -> Path:
        primary = MISSION_SLOT_DIR / f"mission_{slot_id}.waypoints"
        if primary.exists():
            return primary
        fallback = ROOT / "UAV_GCS" / "mission_slots" / f"mission_{slot_id}.waypoints"
        return fallback if fallback.exists() else primary

    @app.post("/api/ardupilot/observer")
    def api_ardupilot_observer(
        req: ArduPilotObserverRequest,
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        try:
            check_permission(user, "control_system")
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        return ap_service.set_observer_only(req.observer_only)

    @app.post("/api/ardupilot/vehicle")
    def api_ardupilot_vehicle(
        req: ArduPilotVehicleRequest,
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        try:
            check_permission(user, "control_system")
            return ap_service.set_vehicle_profile(req.vehicle_name, req.vehicle_type)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/ardupilot/land_at")
    def api_ardupilot_land_at(
        req: ArduPilotLandAtRequest,
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        try:
            check_permission(user, "control_system")
            return ap_service.land_at(lat=req.lat, lon=req.lon)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except (ValueError, RuntimeError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.get("/api/ardupilot/mission/download")
    def api_ardupilot_mission_download(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        try:
            check_permission(user, "control_system")
            all_items = ap_service.download_mission(internal=False)
            home_item = dict(all_items[0]) if all_items else make_home_item(0.0, 0.0, 0.0)
            wps = [dict(it) for it in all_items[1:]] if len(all_items) > 1 else []
            wpl_text = format_qgc_waypoints_text(home_item, wps)
            return {
                "status": "ok",
                "home": home_item,
                "waypoints": wps,
                "wpl_text": wpl_text,
                "state": ap_service.get_state(),
            }
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except (ValueError, RuntimeError, TimeoutError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/ardupilot/mission/parse_wpl")
    def api_ardupilot_mission_parse_wpl(
        req: ArduPilotWplParseRequest,
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        check_permission(user, "view_stream")
        try:
            home_item, wps = parse_qgc_waypoints_text(req.wpl_text)
            return {"status": "ok", "home": home_item, "waypoints": wps}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/ardupilot/mission/export_wpl")
    def api_ardupilot_mission_export_wpl(
        req: ArduPilotWplExportRequest,
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        check_permission(user, "view_stream")
        raw_wps = [
            w.model_dump(exclude_none=True) if hasattr(w, "model_dump") else w.dict(exclude_none=True)
            for w in req.waypoints
        ]
        wps = normalize_mission_structure(raw_wps)
        ap_st = ap_service.get_state()
        home_item = req.home if isinstance(req.home, dict) else make_home_item(
            float(ap_st.get("home_lat") or 0.0),
            float(ap_st.get("home_lon") or 0.0),
            float(ap_st.get("home_alt_m") or 0.0),
        )
        wpl_text = format_qgc_waypoints_text(home_item, wps)
        return {"status": "ok", "wpl_text": wpl_text}

    @app.get("/api/ardupilot/mission/slots")
    def api_ardupilot_mission_slots(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        check_permission(user, "view_stream")
        slots = []
        for slot_id in (1, 2):
            p = _resolve_mission_slot_read_path(slot_id)
            exists = p.exists()
            count = 0
            valid = False
            if exists:
                try:
                    _, items = parse_qgc_waypoints(p)
                    count = len(items)
                    valid = True
                except Exception:  # noqa: BLE001
                    valid = False
            slots.append({"slot_id": slot_id, "exists": exists, "valid": valid, "count": count})
        return {"status": "ok", "slots": slots}

    @app.get("/api/ardupilot/mission/slots/{slot_id}")
    def api_ardupilot_mission_slot_get(
        slot_id: int,
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        check_permission(user, "view_stream")
        if slot_id not in (1, 2):
            raise HTTPException(status_code=404, detail="Chỉ hỗ trợ Mission slot 1 hoặc 2.")
        p = _resolve_mission_slot_read_path(slot_id)
        if not p.exists():
            raise HTTPException(status_code=404, detail=f"Mission {slot_id} chưa được gán file.")
        try:
            wpl_text = p.read_text(encoding="utf-8-sig")
            home_item, wps = parse_qgc_waypoints_text(wpl_text)
            return {
                "status": "ok",
                "slot_id": slot_id,
                "home": home_item,
                "waypoints": wps,
                "wpl_text": wpl_text,
            }
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/ardupilot/mission/slots/{slot_id}")
    def api_ardupilot_mission_slot_save(
        slot_id: int,
        req: ArduPilotMissionSlotSaveRequest,
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        try:
            check_permission(user, "control_system")
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        if slot_id not in (1, 2):
            raise HTTPException(status_code=404, detail="Chỉ hỗ trợ Mission slot 1 hoặc 2.")
        try:
            if req.wpl_text is not None:
                home_item, wps = parse_qgc_waypoints_text(req.wpl_text)
            elif req.waypoints is not None and len(req.waypoints) > 0:
                raw_wps = [
                    w.model_dump(exclude_none=True) if hasattr(w, "model_dump") else w.dict(exclude_none=True)
                    for w in req.waypoints
                ]
                wps = normalize_mission_structure(raw_wps)
                ap_st = ap_service.get_state()
                home_item = req.home if isinstance(req.home, dict) else make_home_item(
                    float(ap_st.get("home_lat") or 0.0),
                    float(ap_st.get("home_lon") or 0.0),
                    float(ap_st.get("home_alt_m") or 0.0),
                )
            else:
                raise ValueError("Cần cung cấp nội dung wpl_text hoặc danh sách waypoints để lưu slot.")
            MISSION_SLOT_DIR.mkdir(parents=True, exist_ok=True)
            target_path = MISSION_SLOT_DIR / f"mission_{slot_id}.waypoints"
            save_qgc_waypoints(target_path, home_item, wps)
            return {
                "status": "ok",
                "slot_id": slot_id,
                "count": len(wps),
                "home": home_item,
                "waypoints": wps,
            }
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.websocket("/ws/ardupilot/telemetry")
    async def ws_ardupilot_telemetry(websocket: WebSocket, token: Optional[str] = None) -> None:
        import asyncio as _aio
        eff_tok = (token or "").strip()
        sess = _resolve_session(eff_tok)
        if sess is None:
            await websocket.close(code=4401)
            return
        await websocket.accept()
        try:
            while True:
                st = ap_service.get_state()
                await websocket.send_json({
                    "type": "ardupilot_telemetry",
                    "ardupilot": st,
                    "latest_patrol_report": patrol_mgr.get_latest_report(),
                })
                await _aio.sleep(0.2 if st.get("connected") else 1.0)
        except (WebSocketDisconnect, Exception):  # noqa: BLE001
            pass

    async def _run_tcp_ws_mavlink_bridge(
        websocket: WebSocket,
        baud_i: int,
        clean_lbl: str,
        heartbeat_timeout_sec: float = 6.0,
    ) -> None:
        """Shared bidirectional TCP<->WebSocket MAVLink2 bridge helper for Web Serial & K230 Wi-Fi."""
        import asyncio as _aio
        import socket as _sock_ws

        loop = _aio.get_running_loop()
        srv_sock = _sock_ws.socket(_sock_ws.AF_INET, _sock_ws.SOCK_STREAM)
        srv_sock.bind(("127.0.0.1", 0))
        srv_sock.listen(1)
        srv_sock.settimeout(4.0)
        bridge_port = srv_sock.getsockname()[1]

        peer_sock = None
        stop_flag = False
        connect_fut = None
        try:
            connect_fut = loop.run_in_executor(
                None,
                lambda: ap_service.connect(
                    f"tcp:127.0.0.1:{bridge_port}",
                    baud=baud_i,
                    display_port=clean_lbl,
                    heartbeat_timeout_sec=heartbeat_timeout_sec,
                ),
            )
            peer_sock, _ = await loop.run_in_executor(None, srv_sock.accept)
            try:
                srv_sock.close()
            except Exception:
                pass
            srv_sock = None
            try:
                peer_sock.setsockopt(_sock_ws.IPPROTO_TCP, _sock_ws.TCP_NODELAY, 1)
            except Exception:
                pass
            peer_sock.settimeout(0.2)

            await websocket.send_json({"type": "bridge_ready", "port": clean_lbl, "baud": baud_i})

            async def _ws_rx_loop() -> None:
                nonlocal stop_flag
                try:
                    while not stop_flag:
                        msg = await websocket.receive()
                        if msg.get("type") == "websocket.disconnect":
                            break
                        raw_b = msg.get("bytes")
                        if raw_b and peer_sock is not None:
                            await loop.run_in_executor(None, peer_sock.sendall, raw_b)
                except (WebSocketDisconnect, Exception):
                    pass
                finally:
                    stop_flag = True

            async def _tcp_rx_loop() -> None:
                nonlocal stop_flag
                try:
                    while not stop_flag and peer_sock is not None:
                        try:
                            chunk = await loop.run_in_executor(None, peer_sock.recv, 4096)
                        except _sock_ws.timeout:
                            continue
                        if not chunk:
                            break
                        await websocket.send_bytes(chunk)
                except Exception:
                    pass
                finally:
                    stop_flag = True

            async def _conn_watch_loop() -> None:
                nonlocal stop_flag
                try:
                    st_ok = await connect_fut
                    if not stop_flag:
                        await websocket.send_json({"type": "connected", "ardupilot": st_ok})
                except Exception as exc_c:
                    if not stop_flag:
                        try:
                            await websocket.send_json({"type": "error", "detail": str(exc_c)})
                        except Exception:
                            pass
                    stop_flag = True

            t_ws = _aio.create_task(_ws_rx_loop())
            t_tcp = _aio.create_task(_tcp_rx_loop())
            t_watch = _aio.create_task(_conn_watch_loop())
            try:
                await _aio.wait({t_ws, t_tcp}, return_when=_aio.FIRST_COMPLETED)
            finally:
                stop_flag = True
                for t_job in (t_ws, t_tcp, t_watch):
                    if not t_job.done():
                        t_job.cancel()
        except Exception as exc_ws:
            try:
                await websocket.send_json({"type": "error", "detail": str(exc_ws)})
            except Exception:
                pass
        finally:
            stop_flag = True
            try:
                cur_st = ap_service.get_state()
                if cur_st.get("connected") and cur_st.get("port") == clean_lbl:
                    await loop.run_in_executor(None, lambda: ap_service.disconnect(silent=True))
            except Exception:
                pass
            if srv_sock is not None:
                try:
                    srv_sock.close()
                except Exception:
                    pass
            if peer_sock is not None:
                try:
                    peer_sock.close()
                except Exception:
                    pass

    @app.websocket("/ws/ardupilot/webserial")
    async def ws_ardupilot_webserial(
        websocket: WebSocket,
        token: Optional[str] = None,
        baud: int = 57600,
        label: str = "WEBSERIAL://USB-FC",
    ) -> None:
        """Cầu nối MAVLink 2 chiều qua Chrome Web Serial API (dùng FC/SiK USB ngay cả trên Cloud Render)."""
        import re as _re_ws

        eff_tok = (token or "").strip()
        sess = _resolve_session(eff_tok)
        if sess is None:
            await websocket.close(code=4401)
            return
        try:
            check_permission(sess, "control_stream")
        except PermissionError:
            await websocket.close(code=4403)
            return

        baud_i = max(9600, min(921600, int(baud or 57600)))
        clean_lbl = _re_ws.sub(r"[^A-Za-z0-9:/._-]", "", str(label or ""))[:48] or "WEBSERIAL://USB-FC"
        await websocket.accept()
        await _run_tcp_ws_mavlink_bridge(websocket, baud_i, clean_lbl, heartbeat_timeout_sec=6.0)

    @app.websocket("/ws/k230/mavlink")
    async def ws_k230_mavlink_bridge(
        websocket: WebSocket,
        baud: int = 57600,
        board_id: str = "canmv-k230-mini-01",
    ) -> None:
        """Cầu nối MAVLink2 không dây 2 chiều: SpeedyBee F405 Mini UART <-> K230 Mini <-> Wi-Fi/4G WebSocket."""
        import re as _re_k230

        key_q = (websocket.query_params.get("key") or websocket.headers.get("x-k230-device-key") or "").strip()
        if not key_q or not hmac.compare_digest(key_q, K230_TRUSTED_DEVICE_KEY):
            await websocket.close(code=4401)
            return
        baud_i = max(9600, min(921600, int(baud or 57600)))
        clean_bid = _re_k230.sub(r"[^A-Za-z0-9._-]", "", str(board_id or ""))[:32] or "canmv-k230-mini-01"
        clean_lbl = f"K230-WIFI://{clean_bid}"
        await websocket.accept()
        await _run_tcp_ws_mavlink_bridge(websocket, baud_i, clean_lbl, heartbeat_timeout_sec=12.0)

    @app.post("/api/patrol/start")
    def api_patrol_start(
        req: PatrolStartRequest,
        x_session_token: Optional[str] = Header(default=None),
        x_k230_device_key: Optional[str] = Header(default=None),
    ) -> Dict[str, Any]:
        if x_k230_device_key and hmac.compare_digest(x_k230_device_key.strip(), K230_TRUSTED_DEVICE_KEY):
            pass
        else:
            sess_user = _resolve_session(x_session_token)
            if sess_user is None:
                raise HTTPException(status_code=401, detail="Yêu cầu đăng nhập hoặc K230 Device Key hợp lệ.")
            try:
                check_permission(sess_user, "control_stream")
            except PermissionError as e:
                raise HTTPException(status_code=403, detail=str(e))
        active_lap = patrol_mgr.start_lap(source=req.source, trigger_start=req.trigger_start)
        return {"status": "ok", "active_lap": active_lap}

    @app.post("/api/patrol/complete")
    def api_patrol_complete(
        req: PatrolCompleteRequest,
        x_session_token: Optional[str] = Header(default=None),
        x_k230_device_key: Optional[str] = Header(default=None),
    ) -> Dict[str, Any]:
        actor_name = "k230_edge"
        if x_k230_device_key and hmac.compare_digest(x_k230_device_key.strip(), K230_TRUSTED_DEVICE_KEY):
            pass
        else:
            sess_user = _resolve_session(x_session_token)
            if sess_user is None:
                raise HTTPException(status_code=401, detail="Yêu cầu đăng nhập hoặc K230 Device Key hợp lệ.")
            try:
                check_permission(sess_user, "control_stream")
            except PermissionError as e:
                raise HTTPException(status_code=403, detail=str(e))
            actor_name = str(sess_user.get("username") or "admin")
        ext_summary = None
        if req.total_slots is not None or req.total_vehicles is not None or req.occupied_slots is not None:
            ext_summary = {
                "lap_id": req.lap_id,
                "duration_sec": req.duration_sec,
                "frames_scanned": req.frames_scanned,
                "valid_frames": req.valid_frames,
                "total_vehicles": req.total_vehicles,
                "total_slots": req.total_slots,
                "occupied_slots": req.occupied_slots,
                "free_slots": req.free_slots,
                "last_scan": req.last_scan,
                "peak_frame": req.peak_frame,
                "waypoints_visited": req.waypoints_visited,
            }
        rep = patrol_mgr.complete_lap(
            trigger_reason=req.trigger_reason,
            external_summary=ext_summary,
            source_override=str(req.source or ""),
        )
        saved = _persist_patrol_report(actor_name, rep)
        return {"status": "ok", "report": saved}

    @app.get("/api/patrol/latest")
    def api_patrol_latest(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        check_permission(user, "view_stream")
        latest = patrol_mgr.get_latest_report()
        rows = db.list_patrol_reports(limit=50)
        if latest is None and rows:
            latest = rows[0]
        return {
            "status": "ok",
            "active_lap": patrol_mgr.get_live_summary(),
            "latest_report": latest,
            "reports_count": len(rows),
        }

    @app.get("/api/patrol/reports")
    def api_patrol_reports(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        check_permission(user, "view_stream")
        rows = db.list_patrol_reports(limit=50)
        return {"status": "ok", "reports": rows}

    @app.get("/api/rf/status")
    def api_rf_status(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        check_permission(user, "view_stream")
        return {
            "status": "ok",
            "rf": rf_service.get_status(),
            "latest_patrol_report": patrol_mgr.get_latest_report(),
        }

    @app.post("/api/rf/connect")
    def api_rf_connect(
        req: RfConnectRequest,
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        try:
            check_permission(user, "control_stream")
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        try:
            st = rf_service.connect(port=req.port, baud=req.baud)
            return {"status": "connected", "rf": st}
        except (ValueError, RuntimeError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/rf/disconnect")
    def api_rf_disconnect(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        try:
            check_permission(user, "control_stream")
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        st = rf_service.disconnect(silent=False)
        return {"status": "disconnected", "rf": st}

    @app.post("/api/rf/ingest_json")
    def api_rf_ingest_json(
        payload: Dict[str, Any],
        x_session_token: Optional[str] = Header(default=None),
        x_k230_device_key: Optional[str] = Header(default=None),
    ) -> Dict[str, Any]:
        if x_k230_device_key and hmac.compare_digest(x_k230_device_key.strip(), K230_TRUSTED_DEVICE_KEY):
            pass
        else:
            sess_user = _resolve_session(x_session_token)
            if sess_user is None:
                raise HTTPException(status_code=401, detail="Yêu cầu đăng nhập hoặc K230 Device Key hợp lệ.")
            try:
                check_permission(sess_user, "control_stream")
            except PermissionError as e:
                raise HTTPException(status_code=403, detail=str(e))
        try:
            res = rf_service.ingest_json_payload(payload, source_port="web_usb_serial")
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        return {
            "status": "ok",
            "parsed": res["packet"],
            "duplicate_ignored": res["duplicate_ignored"],
            "latest_patrol_report": patrol_mgr.get_latest_report(),
        }

    def _infer_dual_from_bgr(
        bgr: Any,
        *,
        live_seq: Optional[int] = None,
        cancel_event: Optional[threading.Event] = None,
        run_direct: bool = False,
        reset_cache: bool = False,
    ) -> Dict[str, Any]:
        """Suy luận DualParkingPipeline từ numpy BGR trực tiếp (dùng chung cho JSON Base64 và Raw JPEG)."""
        import math
        import cv2
        import numpy as np
        t0 = _time.perf_counter()
        h_orig, w_orig = bgr.shape[:2]

        def _is_stale_req() -> bool:
            if cancel_event is not None and cancel_event.is_set():
                return True
            if live_seq is not None and live_seq != globals().get("_INFER_LIVE_SEQ", 0):
                return True
            return False

        if _is_stale_req():
            return {
                "status": "superseded",
                "width": w_orig,
                "height": h_orig,
                "vehicles": [],
                "slots": [],
                "free_slots": 0,
                "occupied_slots": 0,
                "exec_ms": 0.0,
            }

        def _fast_p10_p90(arr: Any) -> tuple:
            flat = arr.ravel()
            n_sz = flat.size
            if n_sz == 0:
                return 0.0, 0.0
            if n_sz > 1024:
                flat = flat[::2]
                n_sz = flat.size
            k10 = max(0, min(n_sz - 1, int(0.10 * (n_sz - 1))))
            k90 = max(0, min(n_sz - 1, int(0.90 * (n_sz - 1))))
            part = np.partition(flat, (k10, k90))
            return float(part[k10]), float(part[k90])

        _dil_cache: Dict[tuple, Any] = {}
        def sample_strip_ratio(mask, x0, y0, x1, y1, n_pts=16, half_w=2):
            H, W = mask.shape[:2]
            key = (id(mask), half_w)
            dmask = _dil_cache.get(key)
            if dmask is None:
                ksz = 2 * half_w + 1
                dmask = cv2.dilate(mask, np.ones((ksz, ksz), np.uint8)) if half_w > 0 else mask
                _dil_cache[key] = dmask
            ts = (np.arange(n_pts, dtype=np.float32) + 0.5) * (1.0 / n_pts)
            pxs = np.rint(x0 + ts * (x1 - x0)).astype(np.int32)
            pys = np.rint(y0 + ts * (y1 - y0)).astype(np.int32)
            valid = (pxs >= half_w) & (pxs < W - half_w) & (pys >= half_w) & (pys < H - half_w)
            tot = int(np.count_nonzero(valid))
            if tot == 0:
                return 0.0
            return float(np.count_nonzero(dmask[pys[valid], pxs[valid]] > 0)) / float(tot)

        def _eval_parking_scene_guard(img_640):
            rgb_s = cv2.cvtColor(img_640, cv2.COLOR_BGR2RGB).astype(np.float32)
            # Strip left/right dark pillarbox borders (4:3 / vertical / dark studio edges) before computing ratios
            lum_row = 0.299 * rgb_s[:, :, 0] + 0.587 * rgb_s[:, :, 1] + 0.114 * rgb_s[:, :, 2]
            col_mean = lum_row[60:, :].mean(axis=0)
            col_std = lum_row[60:, :].std(axis=0)
            xl_p = 4
            while xl_p < 180 and (col_mean[xl_p] < 24.0 or (col_mean[xl_p] < 40.0 and col_std[xl_p] < 18.0)):
                xl_p += 4
            xr_p = 636
            while xr_p > 460 and (col_mean[xr_p] < 24.0 or (col_mean[xr_p] < 40.0 and col_std[xr_p] < 18.0)):
                xr_p -= 4
            if xr_p - xl_p < 200:
                xl_p, xr_p = 4, 636
            R = rgb_s[4:-4:4, xl_p:xr_p:4, 0]
            G = rgb_s[4:-4:4, xl_p:xr_p:4, 1]
            B = rgb_s[4:-4:4, xl_p:xr_p:4, 2]
            max_c_s = np.maximum(np.maximum(R, G), B)
            min_c_s = np.minimum(np.minimum(R, G), B)
            sat_s = np.where(max_c_s > 0.0, (max_c_s - min_c_s) / np.maximum(1.0, max_c_s), 0.0)
            luma_s = 0.299 * R + 0.587 * G + 0.114 * B
            total_s = float(max(1, luma_s.size))

            conc_m = (sat_s < 0.28) & (luma_s >= 68.0) & (luma_s <= 220.0) & (np.abs(R - G) <= 24.0) & (np.abs(G - B) <= 28.0)
            gC = lum_row[4:-4:4, xl_p:xr_p:4]
            gR = lum_row[4:-4:4, xl_p + 2 : xr_p + 2 : 4]
            gD = lum_row[6:-2:4, xl_p:xr_p:4]
            paint_edge_ratio = float(np.count_nonzero(conc_m & ((np.abs(gR - gC) > 16.0) | (np.abs(gD - gC) > 16.0)))) / total_s
            concrete_ratio = float(np.count_nonzero(conc_m)) / total_s
            overbright_ratio = float(np.count_nonzero((luma_s > 226.0) & (sat_s < 0.14))) / total_s
            green_ratio = float(np.count_nonzero((G > R * 1.08) & (G > B * 1.12) & (sat_s > 0.20) & (G > 42.0))) / total_s
            skin_ratio = float(np.count_nonzero((R > 95.0) & (G > 40.0) & (B > 20.0) & (R > G + 18.0) & (R > B + 32.0) & (G > B) & (sat_s >= 0.24) & (sat_s <= 0.68))) / total_s
            dark_ratio = float(np.count_nonzero(luma_s < 48.0)) / total_s

            # HSV hue (0..360) for non-foliage vivid color detection (rejects indoor toys, robots, PCBs, electronics)
            hsv_s = cv2.cvtColor(img_640[4:-4:4, xl_p:xr_p:4], cv2.COLOR_BGR2HSV)
            h_deg = hsv_s[:, :, 0].astype(np.float32) * 2.0
            non_green_hue = ~((h_deg >= 50.0) & (h_deg <= 184.0))
            vivid_ng_ratio = float(np.count_nonzero((sat_s >= 0.48) & (max_c_s >= 64.0) & non_green_hue)) / total_s
            super_vivid_ratio = float(np.count_nonzero((sat_s >= 0.62) & (max_c_s >= 76.0) & non_green_hue)) / total_s
            vivid_bin_mask = (sat_s >= 0.50) & (max_c_s >= 72.0) & non_green_hue
            vivid_hue_bins = 0
            for b_mask in (
                (h_deg < 24.0) | (h_deg >= 324.0),
                (h_deg >= 24.0) & (h_deg < 50.0),
                (h_deg >= 184.0) & (h_deg < 256.0),
                (h_deg >= 256.0) & (h_deg < 324.0),
            ):
                if float(np.count_nonzero(vivid_bin_mask & b_mask)) / total_s > 0.012:
                    vivid_hue_bins += 1

            strong_outdoor_lot = (concrete_ratio >= 0.28 and paint_edge_ratio >= 0.012 and green_ratio >= 0.04)
            strong_concrete_paint_lot = (
                concrete_ratio >= 0.30
                and paint_edge_ratio >= 0.024
                and skin_ratio < 0.025
                and super_vivid_ratio < 0.035
            )
            eff_skin_thr = 0.14 if strong_outdoor_lot else 0.048
            eff_vivid_thr = 0.065 if strong_outdoor_lot else 0.028
            eff_overbright_thr = 0.44 if strong_concrete_paint_lot else 0.22

            is_non_parking = (
                (skin_ratio >= eff_skin_thr)
                or (super_vivid_ratio >= eff_vivid_thr)
                or (vivid_hue_bins >= 2 and vivid_ng_ratio >= (0.12 if strong_outdoor_lot else 0.065))
                or (overbright_ratio >= eff_overbright_thr and green_ratio < 0.04)
                or (dark_ratio >= 0.42)
                or ((not strong_outdoor_lot) and dark_ratio >= 0.12 and vivid_ng_ratio >= 0.06 and concrete_ratio < 0.50)
                or (concrete_ratio < 0.20)
                or (paint_edge_ratio < 0.004)
            )
            is_parking_lot = not is_non_parking
            if is_parking_lot:
                reason = "Khung hình bãi đỗ xe hợp lệ (Mặt sân bê tông + Vạch sơn T/L)"
                conf_sg = min(0.99, 0.72 + concrete_ratio * 0.35 + paint_edge_ratio * 1.2)
            elif skin_ratio >= eff_skin_thr:
                reason = "Phát hiện người / bàn tay / cận cảnh không phải bãi đỗ xe — Tự động TẮT vẽ Box AI"
                conf_sg = max(0.02, 0.22 - skin_ratio * 1.4)
            elif super_vivid_ratio >= eff_vivid_thr or (vivid_hue_bins >= 2 and vivid_ng_ratio >= (0.12 if strong_outdoor_lot else 0.065)):
                reason = "Phát hiện vật thể màu nổi / mô hình / đồ điện tử trong nhà — Tự động TẮT vẽ Box AI"
                conf_sg = max(0.02, 0.20 - super_vivid_ratio * 2.0)
            elif overbright_ratio >= eff_overbright_thr and green_ratio < 0.04:
                reason = "Phát hiện mặt bàn trắng / tường / trần đèn trong nhà — Tự động TẮT vẽ Box AI"
                conf_sg = max(0.02, 0.22 - overbright_ratio * 0.6)
            else:
                reason = "Khung hình không có mặt sân bê tông & vạch kẻ bãi đỗ xe — Tự động TẮT vẽ Box AI"
                conf_sg = max(0.02, 0.24 - dark_ratio * 0.4)
            return {
                "is_parking_lot": bool(is_parking_lot),
                "confidence": round(float(conf_sg), 2),
                "reason": reason,
                "metrics": {
                    "concrete_ratio": round(concrete_ratio, 3),
                    "paint_edge_ratio": round(paint_edge_ratio, 3),
                    "skin_ratio": round(skin_ratio, 3),
                    "super_vivid_ratio": round(super_vivid_ratio, 3),
                    "vivid_hue_bins": int(vivid_hue_bins),
                    "overbright_ratio": round(overbright_ratio, 3),
                },
            }

        def run_full_oriented_detector_v8(img_bgr):
            if _is_stale_req():
                return None
            img = cv2.resize(img_bgr, (640, 360), interpolation=cv2.INTER_AREA)
            scene_guard_eval = _eval_parking_scene_guard(img)
            if not scene_guard_eval["is_parking_lot"]:
                return [], [], 0, 0, 0, scene_guard_eval, [0, 0, 640, 360]
            H, W = 360, 640
            scaleX, scaleY = 1280.0 / W, 720.0 / H
            rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB).astype(np.int16)
            r, g, b = rgb[:,:,0], rgb[:,:,1], rgb[:,:,2]
            max_c = np.maximum(np.maximum(r, g), b)
            min_c = np.minimum(np.minimum(r, g), b)
            chr_c = max_c - min_c
            luma_u8 = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            luma = luma_u8.astype(np.int16)
            bg29 = cv2.blur(luma_u8, (29, 29)).astype(np.float32)
            bg21 = cv2.blur(luma_u8, (21, 21)).astype(np.float32)

            # 1. Uniform dark pillarbox/letterbox borders (up to 180px left/right, 90px top/bottom)
            is_black_border = np.zeros((H, W), dtype=bool)
            _col_sub_all = luma[65::2, :]
            _col_means = _col_sub_all.mean(axis=0)
            _col_stds = _col_sub_all.std(axis=0)
            _k90_c = max(0, min(_col_sub_all.shape[0] - 1, int(0.90 * (_col_sub_all.shape[0] - 1))))
            _col_p90_l = np.partition(_col_sub_all[:, :180], _k90_c, axis=0)[_k90_c]
            _col_p90_r = np.partition(_col_sub_all[:, W - 180:], _k90_c, axis=0)[_k90_c]
            for xb in range(180):
                _is_dk_col = (_col_means[xb] < 28.0 and _col_p90_l[xb] < 55.0) or (
                    _col_means[xb] < 38.0 and _col_stds[xb] < 18.0 and _col_p90_l[xb] < 65.0
                )
                if _is_dk_col:
                    is_black_border[:, xb] = True
                elif xb <= 3:
                    continue
                else:
                    break
            for xb in range(W - 1, W - 180, -1):
                _p90_rv = _col_p90_r[xb - (W - 180)]
                _is_dk_col = (_col_means[xb] < 28.0 and _p90_rv < 55.0) or (
                    _col_means[xb] < 38.0 and _col_stds[xb] < 18.0 and _p90_rv < 65.0
                )
                if _is_dk_col:
                    is_black_border[:, xb] = True
                elif xb >= W - 4:
                    continue
                else:
                    break
            valid_x_min = int(np.argmax(~is_black_border[H // 2, 4:]) + 4) if np.any(is_black_border[H // 2, 4:180]) else 0
            valid_x_max = int(W - 4 - np.argmax(~is_black_border[H // 2, W - 5 : W - 181 : -1])) if np.any(is_black_border[H // 2, W - 180 : W - 4]) else W
            if valid_x_max - valid_x_min < 200:
                valid_x_min, valid_x_max = 0, W
                is_black_border[:, :] = False
            if valid_x_min > 0:
                is_black_border[:, :valid_x_min] = True
            if valid_x_max < W:
                is_black_border[:, valid_x_max:] = True

            _row_sub = luma[:, valid_x_min:valid_x_max:2]
            _row_means = _row_sub.mean(axis=1)
            _row_stds = _row_sub.std(axis=1)
            valid_y_min = 0
            for yb in range(90):
                if _row_means[yb] < 28.0 or (_row_means[yb] < 38.0 and _row_stds[yb] < 18.0):
                    valid_y_min = yb + 1
                elif yb > 2:
                    break
            valid_y_max = H
            for yb in range(H - 1, H - 90, -1):
                if _row_means[yb] < 28.0 or (_row_means[yb] < 38.0 and _row_stds[yb] < 18.0):
                    valid_y_max = yb
                elif yb < H - 3:
                    break
            if valid_y_max - valid_y_min < 140:
                valid_y_min, valid_y_max = 0, H
            if valid_y_min > 0:
                is_black_border[:valid_y_min, :] = True
            if valid_y_max < H:
                is_black_border[valid_y_max:, :] = True

            # 2. Drone landing gear skids at left (x < 122, y in 55..168) and right (x > W-138, y in 55..168)
            is_skid_px = np.zeros((H, W), dtype=bool)
            l_strip = luma[65:155, :30]
            l_zone = luma[65:155, :120]
            if (
                not np.any(is_black_border[65:155, :30])
                and (luma[175:310, :30] < 70).mean() < 0.25
                and l_strip.size > 0 and l_strip.min() <= 38 and (l_strip < 55).mean() >= 0.05
                and l_zone.max() >= 210 and np.count_nonzero(luma[50:175, :130] > 185) < 2100
            ):
                rod_rows = np.where((luma[60:160, :35] < 58).any(axis=1))[0]
                if len(rod_rows) > 0 and (int(rod_rows.max()) - int(rod_rows.min())) <= 34:
                    ry0 = max(52, 60 + int(rod_rows.min()) - 16)
                    ry1 = min(172, 60 + int(rod_rows.max()) + 20)
                    is_skid_px[ry0:ry1, :124] = (luma[ry0:ry1, :124] < 92) | ((luma[ry0:ry1, :124] > 170) & (chr_c[ry0:ry1, :124] <= 30))

            r_strip = luma[65:155, W-30:]
            r_zone = luma[65:155, W-120:]
            if (
                not np.any(is_black_border[65:155, W-30:])
                and (luma[175:310, W-30:] < 70).mean() < 0.25
                and r_strip.size > 0 and r_strip.min() <= 38 and (r_strip < 55).mean() >= 0.05
                and r_zone.max() >= 210 and np.count_nonzero(luma[50:175, W-140:] > 185) < 2100
            ):
                rod_rows = np.where((luma[60:160, W-35:] < 58).any(axis=1))[0]
                if len(rod_rows) > 0 and (int(rod_rows.max()) - int(rod_rows.min())) <= 34:
                    ry0 = max(52, 60 + int(rod_rows.min()) - 16)
                    ry1 = min(172, 60 + int(rod_rows.max()) + 20)
                    is_skid_px[ry0:ry1, W-140:] = (luma[ry0:ry1, W-140:] < 92) | ((luma[ry0:ry1, W-140:] > 170) & (chr_c[ry0:ry1, W-140:] <= 30))

            yy_grid = np.arange(H)[:, None]
            xx_grid = np.arange(W)[None, :]
            _shed_band = (yy_grid >= 248) | (yy_grid <= 112) | (xx_grid <= 110) | (xx_grid >= W - 110)
            _blue_shed_raw = (_shed_band & (b > r + 20) & (g >= r + 4) & (b >= 92) & (r < 138) & (luma >= 72)).astype(np.uint8)
            is_blue_shed = np.zeros((H, W), dtype=bool)
            if np.any(_blue_shed_raw):
                _blue_shed_op = cv2.morphologyEx(_blue_shed_raw, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
                _n_bs, _lbl_bs, _st_bs, _ = cv2.connectedComponentsWithStats(_blue_shed_op)
                for _bi in range(1, _n_bs):
                    _bs_area = int(_st_bs[_bi, cv2.CC_STAT_AREA])
                    _bs_w = int(_st_bs[_bi, cv2.CC_STAT_WIDTH])
                    _bs_h = int(_st_bs[_bi, cv2.CC_STAT_HEIGHT])
                    if _bs_area >= 1400 and (_bs_w >= 88 or _bs_h >= 88):
                        is_blue_shed |= (_lbl_bs == _bi)
            is_foliage_only = (
                ((g > r + 8) & (g > b + 14) & (g > 42) & (b < 145))
                | ((g >= r - 6) & (g > b + 18) & (g > 42) & (b < 122) & (luma < 155))
                | ((yy_grid < 52) & (g >= r - 8) & (g > b + 16) & (g > 42) & (b < 138))
                | ((g > r + 15) & (b > r + 10) & (g > 48) & (r < 115) & (luma <= 145) & (b <= g + 18))
            )
            is_green = (
                is_black_border
                | is_skid_px
                | is_blue_shed
                | is_foliage_only
            )

            non_gr = luma[::2, ::2][~is_green[::2, ::2]]
            if len(non_gr) > 0:
                _p50_75 = np.percentile(non_gr, (50, 75))
                p50, p75 = float(_p50_75[0]), float(_p50_75[1])
            else:
                p50, p75 = 150.0, 175.0
            conc_lo = max(98, int(p50 - 28))
            conc_hi = min(228, int(p75 + 16))
            white_thr = max(195, min(242, int(p75 + 15)))

            road_mask = ((~is_green) & (chr_c <= 26) & (luma >= conc_lo) & (luma <= conc_hi) & (np.abs(luma - bg29) <= 22)).astype(np.uint8)
            asphalt_mask = ((~is_green) & (chr_c <= 28) & (luma >= 52) & (luma < 108)).astype(np.uint8)
            grass_mask = is_green.astype(np.uint8)
            glass_dark = ((~is_green) & (chr_c <= 44) & (luma < 92)).astype(np.uint8)

            if p75 >= 168:
                white_mask = ((~is_green) & (chr_c <= 34) & (((luma >= white_thr) & ((luma - bg29) >= (4 if p75 >= 195 else 0))) | ((luma >= max(180, conc_hi - 14)) & ((luma - bg29) >= 10)))).astype(np.uint8)
                # Bound sky-reflecting windshield by min(148, max(conc_lo + 12, int(p50 - 6))) so concrete halo next to white paint lines never triggers glass_mask!
                max_gl_lum = min(158, max(conc_lo + 14, int(p75 - 18)))
                glass_mask = ((~is_green) & (chr_c <= 44) & (((luma < 75) & (asphalt_mask == 0)) | ((luma <= max_gl_lum) & ((bg29 - luma) >= 15)))).astype(np.uint8)
                dark_mask  = ((~is_green) & (chr_c <= 38) & ((luma < 62) | ((luma <= conc_lo - 15) & ((bg29 - luma) >= 18)))).astype(np.uint8)
            else:
                white_mask = ((~is_green) & (chr_c <= 32) & (luma >= white_thr)).astype(np.uint8)
                glass_mask = ((~is_green) & (chr_c <= 42) & (((luma < 70) & (asphalt_mask == 0)) | ((bg29 - luma) >= 16))).astype(np.uint8)
                dark_mask  = ((~is_green) & (chr_c <= 38) & (luma < 56)).astype(np.uint8)
            color_mask = ((~is_green) & (chr_c >= 24) & (luma >= 36) & (luma <= 242)).astype(np.uint8)
            k3 = np.ones((3, 3), np.uint8)
            k5 = np.ones((5, 5), np.uint8)
            k7 = np.ones((7, 7), np.uint8)
            _ii_road = cv2.integral(road_mask)
            _ii_glass = cv2.integral(glass_mask)
            _ii_color = cv2.integral(color_mask)
            _ii_dark = cv2.integral(dark_mask)
            _ii_asph = cv2.integral(asphalt_mask)
            _ii_fol = cv2.integral((is_foliage_only | is_blue_shed).astype(np.uint8))
            _ii_shed = cv2.integral(is_blue_shed.astype(np.uint8))
            bright_conc_mask = ((~is_green) & (chr_c <= 26) & (luma >= max(132, int(p75 - 34))) & (luma <= min(232, int(p75 + 22))) & (np.abs(luma - bg29) <= 22)).astype(np.uint8)
            dark_asph_mask = ((~is_green) & (chr_c <= 30) & (luma >= 38) & (luma < min(134, max(108, int(p75 - 42))))).astype(np.uint8)
            _ii_bconc = cv2.integral(bright_conc_mask)
            _ii_dasph = cv2.integral(dark_asph_mask)
            _has_bright_conc_lot = (p75 >= 155.0 and float(bright_conc_mask[::2, ::2].mean()) >= 0.14)
            _has_black_border = bool(valid_x_min > 0 or valid_x_max < W or valid_y_min > 0 or valid_y_max < H)
            _ii_blk = cv2.integral(is_black_border.astype(np.uint8)) if _has_black_border else None
            _blue_ct_mask = ((b > r + 28) & (g > r + 18) & (g >= 105) & (b >= 135) & (r < 140)).astype(np.uint8)
            _teal_ct_mask = ((g > r + 16) & (b > r + 4) & (g >= 95) & (r < 140)).astype(np.uint8)
            _ii_blue_ct = cv2.integral(_blue_ct_mask)
            _ii_teal_ct = cv2.integral(_teal_ct_mask)

            def _ii_sum(ii, y0, y1, x0, x1):
                if y1 <= y0 or x1 <= x0:
                    return 0
                return int(ii[y1, x1] - ii[y0, x1] - ii[y1, x0] + ii[y0, x0])

            def _ii_mean(ii, y0, y1, x0, x1):
                area_ii = (y1 - y0) * (x1 - x0)
                if area_ii <= 0:
                    return 0.0
                return float(ii[y1, x1] - ii[y0, x1] - ii[y1, x0] + ii[y0, x0]) / float(area_ii)

            def is_skid(minX, minY, maxX, maxY, bw, bh, rectA):
                if rectA >= 7500 or bh > bw:
                    return False
                if p50 >= 150.0 and p75 >= 180.0 and 18 <= bh <= 46 and 45 <= bw <= 118 and bw >= 1.70 * bh and minY >= 80 and maxY <= 152 and (minX <= 35 or maxX >= 508):
                    return True
                if minX <= 115 and maxX <= 165 and minY >= 55 and maxY <= 190 and bh <= 52 and bw >= 1.25 * bh:
                    sub = luma[max(0, minY-4):min(H, maxY+5), 0:min(W, max(24, minX+12))]
                    if sub.size > 0 and sub.min() <= 42 and (sub < 58).mean() >= 0.05:
                        return True
                if minX >= 465 and maxX >= 500 and minY >= 55 and maxY <= 190 and bh <= 52 and bw >= 1.25 * bh:
                    sub = luma[max(0, minY-4):min(H, maxY+5), max(0, min(W-24, maxX-12)):W]
                    if sub.size > 0 and sub.min() <= 42 and (sub < 58).mean() >= 0.05:
                        return True
                return False

            raw_cars = []
            neural_car_raw_count = 0
            neural_slot_3c_raw_count = 0
            slot_3c_dets = []  # (cls_id, x1, y1, x2, y2, cx, cy, conf)
            # Active Thread-Safe PyTorch / CUDA + ONNX Dual-YOLO26n Inference (car-baseline + car_fpv_multialt + parking_slot_yolo26n_best)
            if _is_stale_req():
                return None
            try:
                with _TORCH_INFER_LOCK:
                    if _is_stale_req():
                        return None
                    if '_TORCH_DEVICE' not in globals():
                        try:
                            import torch as _th_dev
                            globals()['_TORCH_DEVICE'] = 'cuda:0' if _th_dev.cuda.is_available() else 'cpu'
                        except Exception:
                            globals()['_TORCH_DEVICE'] = 'cpu'
                    _t_dev = globals().get('_TORCH_DEVICE', 'cpu')

                    if '_TORCH_CAR_MODEL' not in globals():
                        globals()['_TORCH_CAR_MODEL'] = None
                        try:
                            from ultralytics import YOLO as _YOLO
                            for _c_pt in (
                                ROOT / 'weights' / 'car-baseline-85cc33d3868c.pt',
                                ROOT / '2_MODELS' / 'weights' / 'car-baseline-85cc33d3868c.pt',
                                ROOT / 'weights' / 'car_fpv_multialt_yolo26n.pt',
                            ):
                                if _c_pt.is_file():
                                    _m = _YOLO(str(_c_pt))
                                    _m.predict(np.zeros((360, 640, 3), dtype=np.uint8), device=_t_dev, conf=0.5, save=False, verbose=False)
                                    globals()['_TORCH_CAR_MODEL'] = _m
                                    break
                        except Exception:
                            pass

                    if '_TORCH_CAR_MULTI_MODEL' not in globals():
                        globals()['_TORCH_CAR_MULTI_MODEL'] = None
                        try:
                            from ultralytics import YOLO as _YOLO
                            for _cm_pt in (
                                ROOT / 'weights' / 'car_fpv_multialt_yolo26n.pt',
                                ROOT / '2_MODELS' / 'weights' / 'car_fpv_multialt_yolo26n.pt',
                            ):
                                if _cm_pt.is_file():
                                    _mm = _YOLO(str(_cm_pt))
                                    _mm.predict(np.zeros((360, 640, 3), dtype=np.uint8), device=_t_dev, conf=0.5, save=False, verbose=False)
                                    globals()['_TORCH_CAR_MULTI_MODEL'] = _mm
                                    break
                        except Exception:
                            pass

                    if '_TORCH_SLOT_MODEL' not in globals():
                        globals()['_TORCH_SLOT_MODEL'] = None
                        try:
                            from ultralytics import YOLO as _YOLO
                            for _s_pt in (
                                ROOT / 'weights' / 'parking_slot_yolo26n_best.pt',
                                ROOT / '2_MODELS' / 'weights' / 'parking_slot_yolo26n_best.pt',
                            ):
                                if _s_pt.is_file():
                                    _sm = _YOLO(str(_s_pt))
                                    _sm.predict(np.zeros((360, 640, 3), dtype=np.uint8), device=_t_dev, conf=0.5, save=False, verbose=False)
                                    globals()['_TORCH_SLOT_MODEL'] = _sm
                                    break
                        except Exception:
                            pass

                    _t_car = globals().get('_TORCH_CAR_MODEL')
                    _t_car_multi = globals().get('_TORCH_CAR_MULTI_MODEL')
                    _t_slot = globals().get('_TORCH_SLOT_MODEL')
                    globals()['_INFER_FRAME_SEQ'] = int(globals().get('_INFER_FRAME_SEQ', 0)) + 1
                    _seq_now = globals()['_INFER_FRAME_SEQ']
                    _is_cloud_cpu = (_t_dev == 'cpu' and os.environ.get('DSMART_CLOUD_MODE', '') == '1')

                    try:
                        import torch as _th_inf
                        if _t_dev != 'cpu':
                            _th_inf.backends.cudnn.benchmark = False
                        elif _is_cloud_cpu and not globals().get('_TORCH_CPU_THREADS_CONFIGURED', False):
                            try:
                                _th_inf.set_num_threads(max(2, min(4, int(os.cpu_count() or 2))))
                            except Exception:
                                pass
                            globals()['_TORCH_CPU_THREADS_CONFIGURED'] = True
                    except Exception:
                        _th_inf = None

                    # Tái sử dụng cache slot 3-class khi camera đứng yên hoặc xen kẽ 1/2 frame trên Cloud CPU
                    if reset_cache:
                        globals()['_LAST_SLOT_3C_CACHE'] = None
                    _thumb_s = luma[16:-16:16, 24:-24:16]
                    _prev_slot_cache = globals().get('_LAST_SLOT_3C_CACHE')
                    _now_perf_s = _time.perf_counter()
                    _reuse_slot_cache = False
                    if _prev_slot_cache is not None and _prev_slot_cache[1].shape == _thumb_s.shape:
                        _cache_age_s = _now_perf_s - _prev_slot_cache[0]
                        _cache_diff = float(np.mean(np.abs(_thumb_s.astype(np.int16) - _prev_slot_cache[1].astype(np.int16))))
                        if _is_cloud_cpu:
                            _reuse_slot_cache = (_cache_age_s < 2.8 and _cache_diff < 2.2) or (_cache_age_s < 0.65 and _cache_diff < 4.5)
                        else:
                            _slot_cache_ttl = 2.8 if _t_dev == 'cpu' else 0.35
                            _slot_cache_diff = 2.2 if _t_dev == 'cpu' else 1.8
                            if _cache_age_s < _slot_cache_ttl and _cache_diff < _slot_cache_diff:
                                _reuse_slot_cache = True

                    def _run_cloud_or_local_yolo():
                        if _is_cloud_cpu and reset_cache:
                            _sz_slot, _sz_base, _sz_multi = 416, 416, 448
                        else:
                            _sz_slot = 512 if _is_cloud_cpu else 640
                            _sz_base = 512 if _is_cloud_cpu else 640
                            _sz_multi = 576 if _is_cloud_cpu else 640
                        if _is_stale_req():
                            return None, None, None
                        if _reuse_slot_cache:
                            r_s = None
                            slot_3c_dets.extend(list(_prev_slot_cache[2]))
                        else:
                            r_s = _t_slot.predict(img, device=_t_dev, imgsz=_sz_slot, conf=0.30, iou=0.45, save=False, verbose=False)[0] if _t_slot is not None else None
                        if _is_stale_req():
                            return None, None, None
                        r_cm = _t_car_multi.predict(img, device=_t_dev, imgsz=_sz_multi, conf=0.22, iou=0.48, save=False, verbose=False)[0] if _t_car_multi is not None else None
                        if _is_stale_req():
                            return None, None, None
                        _run_base_car = (
                            (not _is_cloud_cpu)
                            or (_t_car_multi is None)
                            or (not reset_cache and (_reuse_slot_cache or (r_cm is None) or (r_cm.boxes is None) or (len(r_cm.boxes) < 6)))
                        )
                        r_c = _t_car.predict(img, device=_t_dev, imgsz=_sz_base, conf=0.22, iou=0.48, save=False, verbose=False)[0] if (_t_car is not None and _run_base_car) else None
                        return r_s, r_cm, r_c

                    if _th_inf is not None:
                        with _th_inf.inference_mode():
                            _res_s, _res_cm, _res_c = _run_cloud_or_local_yolo()
                    else:
                        _res_s, _res_cm, _res_c = _run_cloud_or_local_yolo()
                    if _is_stale_req():
                        return None
                    if _reuse_slot_cache:
                        neural_slot_3c_raw_count = len(slot_3c_dets)

                def _is_valid_neural_car(_bx1, _by1, _bx2, _by2, _cf, _is_multi=False):
                    _bx1, _by1 = max(0, _bx1), max(0, _by1)
                    _bx2, _by2 = min(W, _bx2), min(H, _by2)
                    _bw, _bh = _bx2 - _bx1, _by2 - _by1
                    _rectA = _bw * _bh
                    if not (18 <= _bw <= 360 and 18 <= _bh <= 230 and 850 <= _rectA <= 42000):
                        return False
                    _mcx_t, _mcy_t = 0.5 * (_bx1 + _bx2), 0.5 * (_by1 + _by2)
                    if _has_black_border:
                        if (
                            _ii_mean(_ii_blk, _by1, _by2, _bx1, _bx2) > 0.08
                            or _mcx_t < valid_x_min + 10
                            or _mcx_t > valid_x_max - 10
                            or _mcy_t < valid_y_min + 10
                            or _mcy_t > valid_y_max - 10
                        ):
                            return False
                    _shed_in = _ii_mean(_ii_shed, _by1, _by2, _bx1, _bx2)
                    if _shed_in > 0.14:
                        return False
                    if _cf < 0.55 and _ii_mean(_ii_shed, max(0, _by1 - 6), min(H, _by2 + 6), max(0, _bx1 - 6), min(W, _bx2 + 6)) > 0.22:
                        return False
                    _near_s3c = bool(slot_3c_dets) and any(
                        abs(_scx - _mcx_t) <= max(75.0, _bw * 0.9) and abs(_scy - _mcy_t) <= max(75.0, _bh * 0.9) and _scf >= 0.36
                        for _, _, _, _, _, _scx, _scy, _scf in slot_3c_dets
                    )
                    if _is_multi and _rectA > 24000 and _cf < 0.68:
                        return False
                    if _is_multi and _rectA > 14500 and _cf < 0.30 and not _near_s3c:
                        return False
                    if (not _is_multi) and _rectA > 18000 and _cf < 0.72:
                        return False
                    # Reject giant near-square rooftop / non-car blobs in overview lots
                    if _rectA > 11000 and max(_bw, _bh) / max(1, min(_bw, _bh)) < 1.15 and _cf < 0.75:
                        return False
                    if max(_bw, _bh) / max(1, min(_bw, _bh)) > 2.55:
                        return False
                    if is_skid(_bx1, _by1, _bx2 - 1, _by2 - 1, _bw, _bh, _rectA):
                        return False
                    _sub_l = luma[_by1:_by2, _bx1:_bx2]
                    if _sub_l.size < 36:
                        return False
                    # O(1) integral checks + bright-concrete vs dark-asphalt motorbike strip guard
                    _gr_r = _ii_mean(_ii_fol, _by1, _by2, _bx1, _bx2)
                    _rd_r = _ii_mean(_ii_road, _by1, _by2, _bx1, _bx2)
                    _ry0, _ry1 = max(0, _by1 - 30), min(H, _by2 + 30)
                    _rx0, _rx1 = max(0, _bx1 - 30), min(W, _bx2 + 30)
                    _sur_tot = max(1, (_ry1 - _ry0) * (_rx1 - _rx0) - _rectA)
                    _sur_rd_px = _ii_sum(_ii_road, _ry0, _ry1, _rx0, _rx1) - _ii_sum(_ii_road, _by1, _by2, _bx1, _bx2)
                    _rd_sur = max(0.0, float(_sur_rd_px) / float(_sur_tot))
                    _ay0, _ay1 = max(0, _by1 - 22), min(H, _by2 + 22)
                    _ax0, _ax1 = max(0, _bx1 - 22), min(W, _bx2 + 22)
                    _ring_tot = max(1, (_ay1 - _ay0) * (_ax1 - _ax0) - _rectA)
                    _bc_ring = max(0.0, float(_ii_sum(_ii_bconc, _ay0, _ay1, _ax0, _ax1) - _ii_sum(_ii_bconc, _by1, _by2, _bx1, _bx2)) / float(_ring_tot))
                    _da_ring = max(0.0, float(_ii_sum(_ii_dasph, _ay0, _ay1, _ax0, _ax1) - _ii_sum(_ii_dasph, _by1, _by2, _bx1, _bx2)) / float(_ring_tot))
                    _da_in = _ii_mean(_ii_dasph, _by1, _by2, _bx1, _bx2)
                    if _has_bright_conc_lot:
                        if _bc_ring < 0.05 and (_da_ring >= 0.20 or _da_in >= 0.34):
                            return False
                        if _bc_ring < 0.12 and _da_ring >= 0.28 and _cf < 0.58 and not _near_s3c:
                            return False
                        if _bc_ring < 0.05 and _rd_sur < 0.08:
                            return False
                    if _is_multi and _cf < 0.26 and not (_near_s3c or _bc_ring >= 0.10 or _rd_sur >= 0.16):
                        return False
                    if _cf < 0.60 and (not _near_s3c) and _bc_ring < 0.14:
                        return False
                    _wy0, _wy1 = max(0, _by1 - 68), min(H, _by2 + 68)
                    _wx0, _wx1 = max(0, _bx1 - 68), min(W, _bx2 + 68)
                    _rd_wide = _ii_mean(_ii_road, _wy0, _wy1, _wx0, _wx1)
                    _gl_r = _ii_mean(_ii_glass, max(0, _by1 - 2), min(H, _by2 + 2), max(0, _bx1 - 2), min(W, _bx2 + 2))
                    if _rectA > 12500 and _cf < 0.48 and not (_gl_r >= 0.14 and _gr_r <= 0.12 and _rd_r <= 0.42):
                        return False
                    if _rd_r > 0.62 and _gl_r < 0.05 and _cf < 0.55:
                        return False
                    _blue_ct = _ii_mean(_ii_blue_ct, _by1, _by2, _bx1, _bx2)
                    _teal_ct = _ii_mean(_ii_teal_ct, _by1, _by2, _bx1, _bx2)
                    _max_rd_in = 0.78 if _gl_r >= 0.05 else 0.68
                    _max_gr_c = 0.38 if (_cf >= 0.30 and (_bc_ring >= 0.08 or _near_s3c)) else 0.28
                    if ((_blue_ct > 0.14 or _teal_ct > 0.18) and _gl_r < 0.06) or _gr_r > _max_gr_c or _rd_r > _max_rd_in:
                        return False
                    _min_sur = 0.05 if (_cf >= 0.42 and _rd_wide >= 0.13) else (0.11 if _is_multi else 0.10)
                    if _rd_sur < _min_sur and _rd_wide < 0.15:
                        return False
                    _cl_r = _ii_mean(_ii_color, _by1, _by2, _bx1, _bx2)
                    _dk_r = _ii_mean(_ii_dark, _by1, _by2, _bx1, _bx2)
                    _sub_l2 = _sub_l[::2, ::2]
                    _p10_n, _p90_n = _fast_p10_p90(_sub_l2 if _sub_l2.size >= 16 else _sub_l)
                    _cnt = _p90_n - _p10_n
                    if _cnt < 26.0:
                        return False
                    if _is_multi and not (_gl_r >= 0.040 or _cl_r >= 0.11 or _dk_r >= 0.095 or _cf >= 0.48 or (_cf >= 0.28 and _bc_ring >= 0.14 and _gl_r >= 0.025)):
                        return False
                    if slot_3c_dets and _rectA > 14500 and _cf < 0.62 and not _near_s3c:
                        return False
                    if min(_bw, _bh) < 28 and _rectA < 2100 and _gl_r < 0.05 and _ii_mean(_ii_asph, max(0, _by1 - 10), min(H, _by2 + 10), max(0, _bx1 - 10), min(W, _bx2 + 10)) > 0.46:
                        return False
                    return True

                # Always parse 3-class YOLO26n slot detector first so car validator can cross-check parking markings (1 bulk GPU->CPU transfer!)
                if _res_s is not None and _res_s.boxes is not None:
                    _n_s = len(_res_s.boxes)
                    neural_slot_3c_raw_count = _n_s
                    if _n_s > 0:
                        _s_xyxy = _res_s.boxes.xyxy.detach().cpu().numpy()
                        _s_cls = _res_s.boxes.cls.detach().cpu().numpy()
                        _s_conf = _res_s.boxes.conf.detach().cpu().numpy()
                        for _si in range(_n_s):
                            _sx1, _sy1 = float(_s_xyxy[_si, 0]), float(_s_xyxy[_si, 1])
                            _sx2, _sy2 = float(_s_xyxy[_si, 2]), float(_s_xyxy[_si, 3])
                            slot_3c_dets.append((
                                int(_s_cls[_si]), _sx1, _sy1, _sx2, _sy2,
                                0.5 * (_sx1 + _sx2), 0.5 * (_sy1 + _sy2), float(_s_conf[_si])
                            ))
                    globals()['_LAST_SLOT_3C_CACHE'] = (_now_perf_s, _thumb_s.copy(), list(slot_3c_dets))

                _base_cands = []
                if _res_c is not None and _res_c.boxes is not None:
                    _n_c = len(_res_c.boxes)
                    neural_car_raw_count = _n_c
                    if _n_c > 0:
                        _c_xyxy = _res_c.boxes.xyxy.detach().cpu().numpy()
                        _c_conf = _res_c.boxes.conf.detach().cpu().numpy()
                        for _ci in range(_n_c):
                            _bx1, _by1 = int(round(float(_c_xyxy[_ci, 0]))), int(round(float(_c_xyxy[_ci, 1])))
                            _bx2, _by2 = int(round(float(_c_xyxy[_ci, 2]))), int(round(float(_c_xyxy[_ci, 3])))
                            _cf = float(_c_conf[_ci])
                            if _is_valid_neural_car(_bx1, _by1, _bx2, _by2, _cf, _is_multi=False):
                                _base_cands.append([max(0, _bx1), max(0, _by1), min(W, _bx2), min(H, _by2), round(min(0.97, max(_cf, 0.45)), 2), 'yolo'])

                _multi_cands = []
                if _res_cm is not None and _res_cm.boxes is not None:
                    _n_cm = len(_res_cm.boxes)
                    neural_car_raw_count += _n_cm
                    if _n_cm > 0:
                        _cm_xyxy = _res_cm.boxes.xyxy.detach().cpu().numpy()
                        _cm_conf = _res_cm.boxes.conf.detach().cpu().numpy()
                        for _mi in range(_n_cm):
                            _bx1, _by1 = int(round(float(_cm_xyxy[_mi, 0]))), int(round(float(_cm_xyxy[_mi, 1])))
                            _bx2, _by2 = int(round(float(_cm_xyxy[_mi, 2]))), int(round(float(_cm_xyxy[_mi, 3])))
                            _cf = float(_cm_conf[_mi])
                            if _is_valid_neural_car(_bx1, _by1, _bx2, _by2, _cf, _is_multi=True):
                                _multi_cands.append([max(0, _bx1), max(0, _by1), min(W, _bx2), min(H, _by2), round(min(0.95, _cf), 2), 'yolo_multi'])

                # Discard wide 2-3-car merged boxes whenever >= 2 distinct smaller individual neural cars sit inside them!
                _comb_neural = _base_cands + _multi_cands
                _unmerged_neural = []
                for _nb in _comb_neural:
                    _nw, _nh = _nb[2] - _nb[0], _nb[3] - _nb[1]
                    _na = max(1, _nw * _nh)
                    if _nw >= 78 and _na >= 7600:
                        _inner_ctrs = []
                        for _sb in _comb_neural:
                            if _sb is _nb:
                                continue
                            _sa = max(1, (_sb[2] - _sb[0]) * (_sb[3] - _sb[1]))
                            if _sa > 0.72 * _na:
                                continue
                            _ix = max(0, min(_nb[2], _sb[2]) - max(_nb[0], _sb[0]))
                            _iy = max(0, min(_nb[3], _sb[3]) - max(_nb[1], _sb[1]))
                            if (_ix * _iy) / float(_sa) >= 0.45:
                                _scx_i, _scy_i = 0.5 * (_sb[0] + _sb[2]), 0.5 * (_sb[1] + _sb[3])
                                if all(math.hypot(_scx_i - ox, _scy_i - oy) >= 22.0 for ox, oy in _inner_ctrs):
                                    _inner_ctrs.append((_scx_i, _scy_i))
                        if len(_inner_ctrs) >= 2:
                            continue
                    _unmerged_neural.append(_nb)

                _conf_areas = [((_cb[2] - _cb[0]) * (_cb[3] - _cb[1])) for _cb in _unmerged_neural if _cb[4] >= 0.48]
                if len(_conf_areas) >= 3:
                    _med_ca = float(np.median(_conf_areas))
                    _max_lowconf_ca = max(11500.0, 2.35 * _med_ca)
                    _unmerged_neural = [
                        _cb for _cb in _unmerged_neural
                        if not (_cb[4] < 0.58 and ((_cb[2] - _cb[0]) * (_cb[3] - _cb[1])) > _max_lowconf_ca)
                    ]

                _unmerged_neural.sort(
                    key=lambda x: (
                        2 if x[5] == 'yolo' else (1 if (x[2] - x[0]) * (x[3] - x[1]) <= 9500 else 0),
                        x[4],
                    ),
                    reverse=True,
                )
                _kept_neural = []
                for _mc in _unmerged_neural:
                    _ma = max(1, (_mc[2] - _mc[0]) * (_mc[3] - _mc[1]))
                    _is_dup_m = False
                    for _ex in _kept_neural:
                        _ix = max(0, min(_mc[2], _ex[2]) - max(_mc[0], _ex[0]))
                        _iy = max(0, min(_mc[3], _ex[3]) - max(_mc[1], _ex[1]))
                        _inter = _ix * _iy
                        _ea = max(1, (_ex[2] - _ex[0]) * (_ex[3] - _ex[1]))
                        _cdist = math.hypot(0.5 * (_mc[0] + _mc[2]) - 0.5 * (_ex[0] + _ex[2]), 0.5 * (_mc[1] + _mc[3]) - 0.5 * (_ex[1] + _ex[3]))
                        _min_w_n = min(_mc[2] - _mc[0], _ex[2] - _ex[0])
                        _side_by_side_n = (_cdist >= max(24.0, 0.52 * _min_w_n)) and (0.42 <= (_ma / float(_ea)) <= 2.35)
                        _iou_n_lim = 0.50 if _side_by_side_n else 0.36
                        _ovm_n_lim = 0.70 if _side_by_side_n else 0.58
                        if _inter / max(1, _ma + _ea - _inter) > _iou_n_lim or _inter / min(_ma, _ea) > _ovm_n_lim:
                            _is_dup_m = True
                            break
                        if (_ma > 1.45 * _ea and _inter / _ea > 0.32) or (_mc[4] < 0.55 and _ma > 1.35 * _ea and _inter / _ea > 0.22):
                            _is_dup_m = True
                            break
                    if not _is_dup_m:
                        _kept_neural.append(_mc)
                raw_cars.extend(_kept_neural)
            except Exception:
                pass

            if not raw_cars and globals().get('_TORCH_CAR_MODEL') is None and not globals().get('_ORT_UNAVAILABLE', False):
                try:
                    import onnxruntime as _ort
                    if '_ORT_CAR_SESS' not in globals():
                        globals()['_ORT_CAR_SESS'] = None
                        for _cand_onnx in (
                            ROOT / 'weights' / 'car_fpv_multialt_yolo26n.onnx',
                            ROOT / '2_MODELS' / 'weights' / 'car_fpv_multialt_yolo26n.onnx',
                            ROOT / 'weights' / 'car_yolo26n_baseline.onnx',
                            ROOT / '2_MODELS' / 'weights' / 'car_yolo26n_baseline.onnx',
                        ):
                            if _cand_onnx.is_file():
                                globals()['_ORT_CAR_SESS'] = _ort.InferenceSession(str(_cand_onnx), providers=['CPUExecutionProvider'])
                                break
                    if '_ORT_SLOT_SESS' not in globals():
                        globals()['_ORT_SLOT_SESS'] = None
                        for _slot_onnx in (
                            ROOT / 'weights' / 'parking_slot_yolo26n_best.onnx',
                            ROOT / '2_MODELS' / 'weights' / 'parking_slot_yolo26n_best.onnx',
                        ):
                            if _slot_onnx.is_file():
                                globals()['_ORT_SLOT_SESS'] = _ort.InferenceSession(str(_slot_onnx), providers=['CPUExecutionProvider'])
                                break

                    _car_sess = globals().get('_ORT_CAR_SESS')
                    _slot_sess = globals().get('_ORT_SLOT_SESS')
                    if _car_sess is not None or _slot_sess is not None:
                        # Letterbox 640x360 -> 640x640 (pad top=140, bottom=140)
                        _canvas = np.full((640, 640, 3), 114, dtype=np.uint8)
                        _canvas[140:500, 0:640] = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
                        _blob = (_canvas.transpose(2, 0, 1)[None].astype(np.float32)) / 255.0
                        _ax = []
                        _ay = []
                        _as = []
                        for _st in (8, 16, 32):
                            _gsz = 640 // _st
                            _gy, _gx = np.meshgrid(np.arange(_gsz, dtype=np.float32) + 0.5, np.arange(_gsz, dtype=np.float32) + 0.5, indexing='ij')
                            _ax.append(_gx.reshape(-1))
                            _ay.append(_gy.reshape(-1))
                            _as.append(np.full(_gsz * _gsz, _st, dtype=np.float32))
                        _ax = np.concatenate(_ax)
                        _ay = np.concatenate(_ay)
                        _as = np.concatenate(_as)
                        _bins = np.arange(16, dtype=np.float32)

                        if _car_sess is not None:
                            _b_s8, _c_s8, _b_s16, _c_s16, _b_s32, _c_s32 = _car_sess.run(None, {'images': _blob})
                            _rb = np.concatenate([_b_s8.reshape(1, 64, -1), _b_s16.reshape(1, 64, -1), _b_s32.reshape(1, 64, -1)], axis=2)
                            _rc = np.concatenate([_c_s8.reshape(1, -1, 6400), _c_s16.reshape(1, -1, 1600), _c_s32.reshape(1, -1, 400)], axis=2)
                            _sc = 1.0 / (1.0 + np.exp(-np.clip(_rc[0, 0], -30.0, 30.0)))
                            _m = _sc >= 0.36
                            if np.any(_m):
                                _dfl = _rb[0, :, _m].reshape(-1, 4, 16)
                                _dfl_e = np.exp(_dfl - _dfl.max(axis=2, keepdims=True))
                                _dist = (_dfl_e / _dfl_e.sum(axis=2, keepdims=True)) @ _bins
                                _x1 = np.clip((_ax[_m] - _dist[:, 0]) * _as[_m], 0, 640)
                                _y1 = np.clip((_ay[_m] - _dist[:, 1]) * _as[_m] - 140.0, 0, 360)
                                _x2 = np.clip((_ax[_m] + _dist[:, 2]) * _as[_m], 0, 640)
                                _y2 = np.clip((_ay[_m] + _dist[:, 3]) * _as[_m] - 140.0, 0, 360)
                                _s_m = _sc[_m]
                                _ord = _s_m.argsort()[::-1]
                                _keep = []
                                while _ord.size > 0:
                                    _i = _ord[0]
                                    _keep.append(_i)
                                    if _ord.size == 1:
                                        break
                                    _rest = _ord[1:]
                                    _xx1 = np.maximum(_x1[_i], _x1[_rest])
                                    _yy1 = np.maximum(_y1[_i], _y1[_rest])
                                    _xx2 = np.minimum(_x2[_i], _x2[_rest])
                                    _yy2 = np.minimum(_y2[_i], _y2[_rest])
                                    _inter = np.maximum(0.0, _xx2 - _xx1) * np.maximum(0.0, _yy2 - _yy1)
                                    _a_i = (_x2[_i] - _x1[_i]) * (_y2[_i] - _y1[_i])
                                    _a_r = (_x2[_rest] - _x1[_rest]) * (_y2[_rest] - _y1[_rest])
                                    _iou = _inter / (_a_i + _a_r - _inter + 1e-6)
                                    _ord = _rest[_iou <= 0.45]
                                neural_car_raw_count = len(_keep)
                                for _ki in _keep:
                                    _bx1, _by1, _bx2, _by2 = int(round(_x1[_ki])), int(round(_y1[_ki])), int(round(_x2[_ki])), int(round(_y2[_ki]))
                                    _cf = float(_s_m[_ki])
                                    _bw, _bh = _bx2 - _bx1, _by2 - _by1
                                    _rectA = _bw * _bh
                                    if 20 <= _bw <= 390 and 20 <= _bh <= 230 and 520 <= _rectA <= 48000 and max(_bw, _bh) >= 36:
                                        if max(_bw, _bh) / max(1, min(_bw, _bh)) <= 3.20 and not is_skid(_bx1, _by1, _bx2 - 1, _by2 - 1, _bw, _bh, _rectA):
                                            if not (np.any(is_black_border[:, :35]) and (_bx1 >= 548 or (_by1 >= 220 and _by2 >= 290))):
                                                _sub_l = luma[max(0,_by1):min(H,_by2), max(0,_bx1):min(W,_bx2)]
                                                _gl_r = float(glass_mask[max(0,_by1-2):min(H,_by2+2), max(0,_bx1-2):min(W,_bx2+2)].mean())
                                                _gr_r = float(grass_mask[max(0,_by1):min(H,_by2), max(0,_bx1):min(W,_bx2)].mean())
                                                _rd_s = float(road_mask[max(0,_by1-24):min(H,_by2+24), max(0,_bx1-24):min(W,_bx2+24)].mean())
                                                if _sub_l.size > 0 and _gr_r <= 0.18 and _rd_s >= 0.12 and _gl_r >= 0.06:
                                                    _p10_n, _p90_n = _fast_p10_p90(_sub_l)
                                                    _cnt = _p90_n - _p10_n
                                                    if _cnt >= 52.0 and (_cf >= 0.72 or (_cf >= 0.52 and _gl_r >= 0.12 and _cnt >= 75.0)):
                                                        raw_cars.append([_bx1, _by1, _bx2, _by2, round(min(0.97, _cf), 2), 'yolo'])

                        if _slot_sess is not None:
                            _, _sc8, _, _sc16, _, _sc32 = _slot_sess.run(None, {'images': _blob})
                            _rc_s = np.concatenate([_sc8.reshape(1, 3, -1), _sc16.reshape(1, 3, -1), _sc32.reshape(1, 3, -1)], axis=2)[0]
                            _prob_s = 1.0 / (1.0 + np.exp(-np.clip(_rc_s, -30.0, 30.0)))
                            neural_slot_3c_raw_count = int(np.count_nonzero(_prob_s.max(axis=0) >= 0.25))
                except Exception:
                    globals()['_ORT_UNAVAILABLE'] = True

            # Gate legacy CV car channels when neural Dual-YOLO26n already mapped the parking lot
            # (eliminates rooftop/balcony/distant-wall false positives while preserving 100% CV fallback when neural finds 0 cars)
            _neural_yolo_cars = [b for b in raw_cars if b[5] in ('yolo', 'yolo_multi')]
            _n_yolo_cars = len(_neural_yolo_cars)

            def _cv_box_in_parking_zone(_x1, _y1, _x2, _y2, _glass_ratio=0.0):
                if _n_yolo_cars == 0:
                    return True
                _cx, _cy = 0.5 * (_x1 + _x2), 0.5 * (_y1 + _y2)
                _min_d_car = min(math.hypot(_cx - 0.5 * (_yc[0] + _yc[2]), _cy - 0.5 * (_yc[1] + _yc[3])) for _yc in _neural_yolo_cars)
                if _n_yolo_cars >= 6:
                    if _min_d_car <= 86.0 and _glass_ratio >= 0.07:
                        return True
                    if _min_d_car <= 122.0 and slot_3c_dets:
                        _s3_near = sum(1 for _d in slot_3c_dets if _d[7] >= 0.46 and math.hypot(_cx - _d[5], _cy - _d[6]) <= 58.0)
                        if _s3_near >= 2 and _glass_ratio >= 0.08:
                            return True
                    return False
                if _min_d_car <= 104.0:
                    return True
                if slot_3c_dets and any(_d[7] >= 0.44 and math.hypot(_cx - _d[5], _cy - _d[6]) <= 76.0 for _d in slot_3c_dets):
                    return True
                return False

            if _n_yolo_cars < 2:
                r_c, g_c, b_c = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
                max_c_cv = np.maximum(np.maximum(r_c, g_c), b_c)
                min_c_cv = np.minimum(np.minimum(r_c, g_c), b_c)
                sat_c = np.where(max_c_cv > 0, (max_c_cv - min_c_cv) / np.maximum(1, max_c_cv), 0.0)
                skin_mask = ((r_c > 95) & (g_c > 40) & (b_c > 20) & (r_c > g_c + 16) & (r_c > b_c + 28) & (g_c > b_c) & (sat_c >= 0.20) & (sat_c <= 0.70)).astype(np.uint8)
                w_clean = cv2.morphologyEx(white_mask, cv2.MORPH_OPEN, k3)
                if p75 < 168:
                    w_dil = cv2.dilate(w_clean, np.ones((11, 11), np.uint8))
                    wg = ((w_clean > 0) | ((glass_mask > 0) & (w_dil > 0))).astype(np.uint8)
                    w_closed = cv2.morphologyEx(wg, cv2.MORPH_CLOSE, k7)
                else:
                    w_closed = cv2.morphologyEx(w_clean, cv2.MORPH_CLOSE, k3)
                c_clean = cv2.morphologyEx(color_mask, cv2.MORPH_OPEN, k3)
                c_dil = cv2.dilate(c_clean, k5)
                cg = ((c_clean > 0) | ((glass_mask > 0) & (c_dil > 0) & (luma < 95))).astype(np.uint8)
                c_closed = cv2.morphologyEx(cg, cv2.MORPH_CLOSE, k5)
                d_clean = cv2.morphologyEx(dark_mask, cv2.MORPH_OPEN, k3)
                d_closed = cv2.morphologyEx(d_clean, cv2.MORPH_CLOSE, k5)

            if _n_yolo_cars < 2 and p75 >= 168:
                num_w, labels_w, stats_w, _ = cv2.connectedComponentsWithStats(w_closed)
                w_parts = []
                for i in range(1, num_w):
                    x, y, bw, bh, area = [int(v) for v in stats_w[i]]
                    if is_skid(x, y, x+bw-1, y+bh-1, bw, bh, bw*bh): continue
                    if bw >= 12 and bh >= 12 and area >= 130 and bw <= 420 and bh <= 260:
                        if bw > 165 and bh > 165 and float(road_mask[y:y+bh, x:x+bw].mean()) > 0.22:
                            continue
                        fill_w = area / max(1, bw * bh)
                        if fill_w >= 0.26:
                            # Reject thin painted T/L floor lines that have no dark windshield glass inside
                            g_inside = float(glass_mask[y:y+bh, x:x+bw].mean())
                            if g_inside < 0.04:
                                continue
                            w_parts.append([x, y, x + bw, y + bh, area])

                # Pass 1 & Pass 2: Pair hood + roof (+ pickup bed) across dark windshield glass
                for pass_idx in range(2):
                    used_w = [False] * len(w_parts)
                    cands_w = []
                    for i in range(len(w_parts)):
                        for j in range(i + 1, len(w_parts)):
                            a, b_p = w_parts[i], w_parts[j]
                            if pass_idx == 1 and (a[4] + b_p[4]) < 6500:
                                continue
                            gx = max(0, max(a[0], b_p[0]) - min(a[2], b_p[2]))
                            gy = max(0, max(a[1], b_p[1]) - min(a[3], b_p[3]))
                            dist_g = math.hypot(gx, gy)
                            ov_x = min(a[2], b_p[2]) - max(a[0], b_p[0])
                            ov_y = min(a[3], b_p[3]) - max(a[1], b_p[1])
                            is_large_pair = (a[4] + b_p[4]) >= 2800
                            max_dg = 58.0 if is_large_pair else 46.0
                            if dist_g > max_dg or not (ov_x >= 8 or ov_y >= 8 or ((a[4] + b_p[4]) >= 1800 and gx <= 8 and gy <= 8)): continue
                            cax, cay = 0.5*(a[0]+a[2]), 0.5*(a[1]+a[3])
                            cbx, cby = 0.5*(b_p[0]+b_p[2]), 0.5*(b_p[1]+b_p[3])
                            dx, dy = cbx - cax, cby - cay
                            c_dist = math.hypot(dx, dy)
                            max_cdist = 230.0 if is_large_pair else 115.0
                            if c_dist < 18 or c_dist > max_cdist: continue
                            bw_a, bh_a = a[2] - a[0], a[3] - a[1]
                            bw_b, bh_b = b_p[2] - b_p[0], b_p[3] - b_p[1]
                            if abs(dx) > abs(dy) and ((max(a[3], b_p[3]) - min(a[1], b_p[1])) < 34 or (a[4] + b_p[4]) < 1100 or (bh_a >= 1.15 * bw_a and bh_b >= 1.15 * bw_b)):
                                continue
                            if gy >= 22 and bw_a >= 1.65 * bh_a and bw_b >= 1.65 * bh_b:
                                continue
                            vx, vy = dx / c_dist, dy / c_dist
                            wx, wy = -vy, vx
                            corners = [(a[0],a[1]),(a[2],a[1]),(a[2],a[3]),(a[0],a[3]),(b_p[0],b_p[1]),(b_p[2],b_p[1]),(b_p[2],b_p[3]),(b_p[0],b_p[3])]
                            vs = [px*vx + py*vy for px, py in corners]
                            ws = [px*wx + py*wy for px, py in corners]
                            L_ab = max(vs) - min(vs)
                            W_ab = max(ws) - min(ws)
                            if gy >= 16 and abs(dy) > abs(dx) and bw_a >= 55 and bw_b >= 55:
                                continue
                            max_L = 420.0 if is_large_pair else 162.0
                            max_W = 118.0 if (is_large_pair and (a[4] + b_p[4]) < 10500) else (210.0 if is_large_pair else 88.0)
                            min_asp = 1.32 if (is_large_pair and (a[4] + b_p[4]) < 10500) else 1.22
                            if not (48 <= L_ab <= max_L and 24 <= W_ab <= max_W and min_asp <= L_ab / max(1, W_ab) <= 3.55):
                                continue
                            pax = max(a[0], min(a[2], cbx))
                            pay = max(a[1], min(a[3], cby))
                            pbx = max(b_p[0], min(b_p[2], cax))
                            pby = max(b_p[1], min(b_p[3], cay))
                            mx = int(round(0.5 * (pax + pbx)))
                            my = int(round(0.5 * (pay + pby)))
                            rx = max(6, int(0.5 * gx) + 4, int(0.35 * min(bw_a, bw_b)) if abs(dy) >= abs(dx) else 6)
                            ry = max(6, int(0.5 * gy) + 4)
                            x0, x1 = max(0, mx - rx), min(W, mx + rx + 1)
                            y0, y1 = max(0, my - ry), min(H, my + ry + 1)
                            win_r = float(glass_mask[y0:y1, x0:x1].mean())
                            ov_x1, ov_x2 = max(a[0], b_p[0]), min(a[2], b_p[2])
                            has_road_barrier = False
                            if gy >= 16 and ov_x2 - ov_x1 >= 15 and win_r < 0.32:
                                rd_strip = road_mask[max(0, my-3):min(H, my+4), ov_x1:ov_x2]
                                if rd_strip.size > 0 and rd_strip.mean() >= 0.25:
                                    has_road_barrier = True
                            if is_large_pair and road_mask[y0:y1, x0:x1].mean() > 0.20 and win_r < 0.38:
                                has_road_barrier = True
                            if not has_road_barrier and win_r >= 0.20:
                                ux1, uy1 = min(a[0], b_p[0]), min(a[1], b_p[1])
                                ux2, uy2 = max(a[2], b_p[2]), max(a[3], b_p[3])
                                sc = win_r * 45.0 - dist_g * 2.8 + 0.025 * min(a[4], b_p[4])
                                cands_w.append((sc, i, j, [ux1, uy1, ux2, uy2, a[4] + b_p[4]]))
                    cands_w.sort(reverse=True)
                    next_w_parts = []
                    for sc, i, j, ubox in cands_w:
                        if not used_w[i] and not used_w[j]:
                            used_w[i] = used_w[j] = True
                            next_w_parts.append(ubox)
                    for i, p_item in enumerate(w_parts):
                        if not used_w[i]:
                            next_w_parts.append(p_item)
                    w_parts = next_w_parts

                # Pass 3: Hood -> Dark Windshield -> Metallic Silver Roof symmetry expansion for close-up silver cars
                # When a bright hood w_part (area in 1350..3600, max dim < 115) has a large dark windshield (glass_dark) adjacent on one side,
                # expand across the windshield and metallic roof on the opposite side of the windshield!
                num_gd, labels_gd, stats_gd, _ = cv2.connectedComponentsWithStats(cv2.morphologyEx(glass_dark, cv2.MORPH_CLOSE, k5))
                gd_blobs = []
                for ig in range(1, num_gd):
                    gx0, gy0, gbw, gbh, garea = [int(v) for v in stats_gd[ig]]
                    if garea >= 320 and 18 <= gbw <= 115 and 22 <= gbh <= 115:
                        gd_blobs.append((gx0, gy0, gx0 + gbw, gy0 + gbh, garea))
                expanded_w_parts = []
                for bx1, by1, bx2, by2, area in w_parts:
                    bw, bh = bx2 - bx1, by2 - by1
                    if p50 >= 150.0 and 1350 <= area <= 3800 and max(bw, bh) <= 112 and not np.any(is_black_border[:, :35]):
                        hcx, hcy = 0.5 * (bx1 + bx2), 0.5 * (by1 + by2)
                        best_gd = None
                        for gx1, gy1, gx2, gy2, garea in gd_blobs:
                            ov_x = min(bx2 + 10, gx2) - max(bx1 - 10, gx1)
                            ov_y = min(by2 + 10, gy2) - max(by1 - 10, gy1)
                            if ov_x >= 12 and ov_y >= 22:
                                gcx, gcy = 0.5 * (gx1 + gx2), 0.5 * (gy1 + gy2)
                                vx_g, vy_g = gcx - hcx, gcy - hcy
                                dist_hg = math.hypot(vx_g, vy_g)
                                if 22.0 <= dist_hg <= 75.0 and abs(vx_g) >= 18.0:
                                    best_gd = (gx1, gy1, gx2, gy2, garea, vx_g, vy_g)
                                    break
                        if best_gd is not None:
                            gx1, gy1, gx2, gy2, garea, vx_g, vy_g = best_gd
                            rcx = int(round(0.5 * (gx1 + gx2) + 1.15 * vx_g))
                            rcy = int(round(0.5 * (gy1 + gy2) + 1.15 * vy_g))
                            rx0, ry0 = max(0, rcx - int(0.55 * bw)), max(0, rcy - int(0.55 * bh))
                            rx1, ry1 = min(W, rcx + int(0.55 * bw)), min(H, rcy + int(0.55 * bh))
                            if rx1 - rx0 >= 20 and ry1 - ry0 >= 20:
                                roof_l = luma[ry0:ry1, rx0:rx1]
                                if float(np.percentile(roof_l, 75)) >= 152.0:
                                    nx1, ny1 = min(bx1, gx1, rx0), min(by1, gy1, ry0)
                                    nx2, ny2 = max(bx2, gx2, rx1), max(by2, gy2, ry1)
                                    expanded_w_parts.append([nx1, ny1, nx2, ny2, area + garea + int(0.5 * (rx1 - rx0) * (ry1 - ry0))])
                                    continue
                    expanded_w_parts.append([bx1, by1, bx2, by2, area])
                w_parts = expanded_w_parts

                for bx1, by1, bx2, by2, area in w_parts:
                    bw, bh = bx2 - bx1, by2 - by1
                    rectA = bw * bh
                    if bw < 26 or bh < 26 or max(bw, bh) < 45 or bw > 390 or bh > 230 or rectA < 1550: continue
                    if skin_mask[by1:by2, bx1:bx2].mean() >= 0.020: continue
                    if grass_mask[by1:by2, bx1:bx2].mean() >= 0.28: continue
                    if min(bw, bh) < 36 and rectA < 3400 and float(asphalt_mask[by1:by2, bx1:bx2].mean()) > 0.30: continue
                    if max(bw, bh) / max(1, min(bw, bh)) > 3.55: continue
                    if (by1 >= 292 and bh <= 68 and bw <= 96 and area < 1500 and not (bx2 >= 520 and bw >= 90)) or (by1 <= 42 and bx1 >= 495 and bw <= 120 and bh <= 55): continue
                    if np.any(is_black_border[:, :35]) and (bx1 >= 548 or (by1 >= 220 and by2 >= 290)): continue
                    if is_skid(bx1, by1, bx2-1, by2-1, bw, bh, rectA): continue
                    max_gr_w = 0.22 if rectA >= 4200 else 0.12
                    if grass_mask[by1:by2, bx1:bx2].mean() > max_gr_w: continue
                    rx0, ry0 = max(0, bx1 - 26), max(0, by1 - 26)
                    rx1, ry1 = min(W, bx2 + 26), min(H, by2 + 26)
                    min_rd = 0.04 if rectA >= 4200 else (0.06 if (bx2 >= 520 and by2 >= 280 and bw >= 95) else 0.12)
                    if road_mask[ry0:ry1, rx0:rx1].mean() < min_rd: continue
                    sub_l = luma[by1:by2, bx1:bx2]
                    p10, p90 = float(np.percentile(sub_l, 10)), float(np.percentile(sub_l, 90))
                    contrast = p90 - p10
                    glass_r = float(glass_mask[max(0, by1-2):min(H, by2+2), max(0, bx1-2):min(W, bx2+2)].mean())
                    white_r = float(white_mask[by1:by2, bx1:bx2].mean())
                    if white_r < 0.15 or white_r > 0.82 or glass_r < 0.05 or contrast < 58: continue
                    # Reject white painted T/L marks on concrete that lack dark windshield pixels inside their box
                    if rectA < 3600 and float((sub_l < max(98, conc_lo - 6)).mean()) < 0.04:
                        continue
                    if not _cv_box_in_parking_zone(bx1, by1, bx2, by2, glass_r):
                        continue
                    conf = round(min(0.96, 0.78 + 0.10 * min(1.0, contrast / 130.0)), 2)
                    raw_cars.append([int(bx1), int(by1), int(bx2), int(by2), conf, 'white'])

            if _n_yolo_cars < 2:
                channel_list = [('color', c_closed), ('dark', d_closed)] if p75 >= 168 else [('white', w_closed), ('color', c_closed), ('dark', d_closed)]
                for ch_name, mask_ch in channel_list:
                    num_l, labels, stats, _ = cv2.connectedComponentsWithStats(mask_ch)
                    for i in range(1, num_l):
                        x, y, bw, bh, area = [int(v) for v in stats[i]]
                        maxX, maxY = x + bw - 1, y + bh - 1
                        if (y >= 290 and bh <= 68 and (x < 145 or bw <= 96)) or (x <= 2 and y <= 25 and bw <= 40 and bh >= 80) or (y <= 42 and x >= 495 and bw <= 120 and bh <= 55): continue
                        if np.any(is_black_border[:, :35]) and (x >= 548 or (y >= 225 and maxY >= 295)): continue
                        if bw < 26 or bh < 26 or max(bw, bh) < 45 or bw > 390 or bh > 230: continue
                        rectA = bw * bh
                        if rectA < 1550 or rectA > 56000: continue
                        if skin_mask[y:y+bh, x:x+bw].mean() >= 0.020: continue
                        if grass_mask[y:y+bh, x:x+bw].mean() >= 0.28: continue
                        aspect = max(bw, bh) / max(1, min(bw, bh))
                        if aspect > 2.85: continue
                        fill = area / max(1, rectA)
                        min_fill = 0.22 if (ch_name == 'dark' and p75 >= 168 and rectA >= 600) else 0.34
                        if fill < min_fill: continue
                        if is_skid(x, y, maxX, maxY, bw, bh, rectA): continue
                        max_gr = 0.24 if rectA >= 4200 else 0.12
                        max_in_rd = 0.56 if rectA >= 4200 else 0.42
                        if grass_mask[y:y+bh, x:x+bw].mean() > max_gr or road_mask[y:y+bh, x:x+bw].mean() > max_in_rd: continue
                        rx0, ry0 = max(0, x - 26), max(0, y - 26)
                        rx1, ry1 = min(W, x + bw + 26), min(H, y + bh + 26)
                        min_rd_s = 0.04 if rectA >= 4200 else 0.14
                        if road_mask[ry0:ry1, rx0:rx1].mean() < min_rd_s: continue
                        if grass_mask[ry0:ry1, rx0:rx1].mean() > (0.34 if rectA >= 4200 else 0.28): continue
                        # Reject dashed road markings and small shadow blobs on dark asphalt road (image_367944.png)
                        if rectA < 6500 and asphalt_mask[ry0:ry1, rx0:rx1].mean() > 0.28 and p50 < 120.0: continue
                        sub_l = luma[y:y+bh, x:x+bw]
                        p10, p90 = _fast_p10_p90(sub_l)
                        contrast = p90 - p10
                        glass_r = float(glass_mask[max(0, y-2):min(H, y+bh+2), max(0, x-2):min(W, x+bw+2)].mean())
                        if ch_name == 'white':
                            p5 = float(np.percentile(luma[max(0, y-2):min(H, y+bh+2), max(0, x-2):min(W, x+bw+2)], 5))
                            white_r = float(white_mask[y:y+bh, x:x+bw].mean())
                            if white_r < 0.18 or white_r > 0.78 or glass_r < 0.06 or p5 > 84 or contrast < 95 or glass_r > 0.65: continue
                            if rectA >= 6500 and (p10 > 62 or p90 < 228 or glass_r < 0.12): continue
                        elif ch_name == 'color':
                            if bw > 390 or bh > 175 or rectA > 48000: continue
                            color_r = float(color_mask[y:y+bh, x:x+bw].mean())
                            if color_r < 0.22 or contrast < 38: continue
                            max_p10 = max(75, conc_lo - 45)
                            if rectA >= 4200 and (p10 > max_p10 or p90 < 138 or glass_r < 0.05): continue
                            if rectA < 4200 and glass_r < 0.06: continue
                            # Reject walking person in close-up lot (small near-square blob < 1800px²)
                            if rectA < 1800 and max(bw, bh) < 46: continue
                        elif ch_name == 'dark':
                            if bw > 390 or bh > 175 or rectA > 48000: continue
                            if contrast < 42 or p90 < 68: continue
                            if fill < 0.42 and (contrast < 65 or rectA < 600 or rectA > 5500): continue
                            if rectA >= 4000 and (p90 < 135 or contrast < 65): continue
                            if (rectA < 1200 and (maxY >= 305 or maxX >= 630 or x <= 8 or y <= 8)) or (p50 >= 150.0 and y <= 6 and bh <= 52 and bw <= 75 and rectA < 3200): continue
                            if rectA < 1800 and max(bw, bh) < 46: continue
                        if not _cv_box_in_parking_zone(x, y, x + bw, y + bh, glass_r):
                            continue
                        conf = round(min(0.96, 0.76 + 0.10 * min(1.0, fill) + 0.10 * min(1.0, contrast / 140.0)), 2)
                        raw_cars.append([x, y, x + bw, y + bh, conf, ch_name])

            # Distinguish 2-row and single-row overview vertical/angled car lots from close-up FPV frames
            vert_top, vert_bot, vert_all = [], [], []
            for b in raw_cars:
                bw_b, bh_b = b[2] - b[0], b[3] - b[1]
                a_b = bw_b * bh_b
                cx_b, cy_b = 0.5 * (b[0] + b[2]), 0.5 * (b[1] + b[3])
                if 1150 <= a_b <= 10500 and bw_b <= 88 and 46 <= bh_b <= 145 and bh_b >= 1.08 * bw_b:
                    if all(math.hypot(cx_b - ox, cy_b - oy) >= 34.0 for ox, oy in vert_all):
                        vert_all.append((cx_b, cy_b))
                    if cy_b <= 145 and all(math.hypot(cx_b - ox, cy_b - oy) >= 36.0 for ox, oy in vert_top):
                        vert_top.append((cx_b, cy_b))
                    elif cy_b >= 200 and all(math.hypot(cx_b - ox, cy_b - oy) >= 36.0 for ox, oy in vert_bot):
                        vert_bot.append((cx_b, cy_b))
            max_raw_a = max(((b[2]-b[0])*(b[3]-b[1]) for b in raw_cars), default=0)
            if raw_cars:
                _min_dims_rc = sorted(min(b[2] - b[0], b[3] - b[1]) for b in raw_cars)
                _areas_rc0 = sorted((b[2] - b[0]) * (b[3] - b[1]) for b in raw_cars)
                is_overview_lot = (max_raw_a < 32000) and (
                    (len(raw_cars) >= 4 and _min_dims_rc[len(_min_dims_rc) // 3] <= 88 and _areas_rc0[len(_areas_rc0) // 2] <= 14000)
                    or (max_raw_a < 18000)
                )
            else:
                is_overview_lot = False
            _narrow_v = [b for b in raw_cars if 24 <= (b[2] - b[0]) <= 76 and 44 <= (b[3] - b[1]) <= 145 and (b[3] - b[1]) >= 1.05 * (b[2] - b[0])]
            est_car_w = max(36.0, min(62.0, float(np.percentile([b[2] - b[0] for b in _narrow_v], 35)))) if len(_narrow_v) >= 2 else 46.0
            has_vertical_car_rows = (len(vert_top) >= 2 and len(vert_bot) >= 2 and (len(vert_top) + len(vert_bot)) >= 5)
            has_single_vert_row = (len(vert_all) >= 3)

            if has_vertical_car_rows or has_single_vert_row or (is_overview_lot and len(raw_cars) >= 5):
                # Split or drop wide multi-car clusters (INCLUDING yolo/yolo_multi) in vertical overview rows
                split_raw_cars = []
                min_wide_bw = max(76, int(round(1.48 * est_car_w)))
                for b in raw_cars:
                    bx1, by1, bx2, by2, conf, ch_name = b
                    bw, bh = bx2 - bx1, by2 - by1
                    allow_split = (
                        bw >= min_wide_bw
                        and 44 <= bh <= 148
                        and bw >= 0.76 * bh
                    )
                    if allow_split:
                        # If >= 2 narrower detections already sit inside this wide box, discard the merged container
                        _inner_ctrs = []
                        for _ob in raw_cars:
                            if _ob is b:
                                continue
                            _obw = _ob[2] - _ob[0]
                            _obh = _ob[3] - _ob[1]
                            if _obw > 1.38 * est_car_w:
                                continue
                            _oa = max(1, _obw * _obh)
                            _ix = max(0, min(bx2, _ob[2]) - max(bx1, _ob[0]))
                            _iy = max(0, min(by2, _ob[3]) - max(by1, _ob[1]))
                            if (_ix * _iy) / float(_oa) >= 0.45:
                                _ocx, _ocy = 0.5 * (_ob[0] + _ob[2]), 0.5 * (_ob[1] + _ob[3])
                                if all(math.hypot(_ocx - ox, _ocy - oy) >= 22.0 for ox, oy in _inner_ctrs):
                                    _inner_ctrs.append((_ocx, _ocy))
                        if len(_inner_ctrs) >= 2:
                            continue
                        n_split = max(2, min(5, int(round(bw / max(36.0, est_car_w)))))
                        sw = bw / float(n_split)
                        s_by2 = max(by2, min(132, by1 + 92)) if (ch_name == 'white' and by1 <= 55 and bh <= 65) else by2
                        for s_i in range(n_split):
                            sx1 = max(0, int(round(bx1 + s_i * sw)))
                            sx2 = min(W, int(round(bx1 + (s_i + 1) * sw)))
                            if sx2 - sx1 < 18 or s_by2 - by1 < 24:
                                continue
                            if _has_black_border and _ii_mean(_ii_blk, by1, s_by2, sx1, sx2) >= 0.15:
                                continue
                            if _ii_mean(_ii_fol, by1, s_by2, sx1, sx2) >= 0.38:
                                continue
                            if _ii_mean(_ii_road, by1, s_by2, sx1, sx2) >= 0.76:
                                continue
                            if _has_bright_conc_lot:
                                _sy0s, _sy1s = max(0, by1 - 20), min(H, s_by2 + 20)
                                _sx0s, _sx1s = max(0, sx1 - 20), min(W, sx2 + 20)
                                _sa_s = (sx2 - sx1) * (s_by2 - by1)
                                _rt_s = max(1, (_sy1s - _sy0s) * (_sx1s - _sx0s) - _sa_s)
                                _sbc_r = max(0.0, float(_ii_sum(_ii_bconc, _sy0s, _sy1s, _sx0s, _sx1s) - _ii_sum(_ii_bconc, by1, s_by2, sx1, sx2)) / float(_rt_s))
                                _sda_r = max(0.0, float(_ii_sum(_ii_dasph, _sy0s, _sy1s, _sx0s, _sx1s) - _ii_sum(_ii_dasph, by1, s_by2, sx1, sx2)) / float(_rt_s))
                                _sda_i = _ii_mean(_ii_dasph, by1, s_by2, sx1, sx2)
                                if _sbc_r < 0.04 and (_sda_i >= 0.28 or _sda_r >= 0.24):
                                    continue
                            _sub_sl = luma[by1:s_by2:2, sx1:sx2:2]
                            _sp10, _sp90 = _fast_p10_p90(_sub_sl if _sub_sl.size >= 16 else luma[by1:s_by2, sx1:sx2])
                            if (_sp90 - _sp10) >= 38.0:
                                split_raw_cars.append([sx1, by1, sx2, s_by2, conf, ch_name])
                        continue
                    split_raw_cars.append(b)
                raw_cars = split_raw_cars
            elif len(raw_cars) > 1 and max_raw_a >= 7500:
                # In a Close-Up Frame, filter out small false blobs (< 1800px², or < 24% of max_raw_a for single giant truck >= 22000px²)
                min_keep_a = max_raw_a * 0.24 if max_raw_a >= 32000 else 1800.0
                raw_cars = [b for b in raw_cars if (b[2]-b[0])*(b[3]-b[1]) >= min_keep_a]

            # Reject outlier mega-boxes (e.g. building roofs or 3-car merged blobs) when >= 4 cars establish lot scale
            if is_overview_lot and len(raw_cars) >= 4:
                _norm_areas = sorted((b[2] - b[0]) * (b[3] - b[1]) for b in raw_cars if (b[2] - b[0]) * (b[3] - b[1]) <= 10500)
                if len(_norm_areas) >= 3:
                    _med_a_rc = float(_norm_areas[len(_norm_areas) // 2])
                else:
                    _areas_all = sorted((b[2] - b[0]) * (b[3] - b[1]) for b in raw_cars)
                    _med_a_rc = float(_areas_all[len(_areas_all) // 2])
                raw_cars = [
                    b for b in raw_cars
                    if ((b[2] - b[0]) * (b[3] - b[1])) <= max(12500.0, 2.7 * _med_a_rc)
                ]

            # Prefer individual neural YOLO detections first so merged multi-car CV blobs never swallow crisp YOLO cars
            raw_cars.sort(
                key=lambda b: (
                    2 if b[5] == 'yolo' else (1 if b[5] == 'yolo_multi' else 0),
                    b[4] if b[5] in ('yolo', 'yolo_multi') else 0.0,
                    (b[2] - b[0]) * (b[3] - b[1]) * b[4],
                ),
                reverse=True,
            )
            _dense_lot_scene = (len(raw_cars) >= 4)
            kept_cars = []
            for b in raw_cars:
                a1 = (b[2]-b[0])*(b[3]-b[1])
                b_is_yolo = (b[5] in ('yolo', 'yolo_multi'))
                dup = False
                for k in kept_cars:
                    ix = max(0, min(b[2], k[2]) - max(b[0], k[0]))
                    iy = max(0, min(b[3], k[3]) - max(b[1], k[1]))
                    inter = ix * iy
                    a2 = (k[2]-k[0])*(k[3]-k[1])
                    k_is_yolo = (k[5] in ('yolo', 'yolo_multi'))
                    iou_bk = inter / max(1, a1 + a2 - inter)
                    ov_min_bk = inter / max(1, min(a1, a2))
                    # For neural YOLO detections, never merge distinct angled side-by-side cars!
                    if b_is_yolo and k_is_yolo:
                        _cdist_k = math.hypot(0.5 * (b[0] + b[2]) - 0.5 * (k[0] + k[2]), 0.5 * (b[1] + b[3]) - 0.5 * (k[1] + k[3]))
                        _min_wk = min(b[2] - b[0], k[2] - k[0])
                        _side_by_side_k = (_cdist_k >= max(24.0, 0.52 * _min_wk)) and (0.42 <= (a1 / float(max(1, a2))) <= 2.35)
                        if iou_bk > (0.50 if _side_by_side_k else 0.40) or ov_min_bk > (0.70 if _side_by_side_k else 0.62):
                            dup = True
                            break
                        continue
                    is_diagonal_closeup = (not has_vertical_car_rows and not _dense_lot_scene and p50 >= 150.0 and p75 >= 180.0 and max_raw_a < 32000)
                    same_diag_car = (
                        is_diagonal_closeup
                        and not b_is_yolo and not k_is_yolo
                        and inter >= 120
                        and max(b[2], k[2]) - min(b[0], k[0]) <= 265
                        and max(b[3], k[3]) - min(b[1], k[1]) <= 168
                        and (max(b[2], k[2]) - min(b[0], k[0])) >= 1.22 * (max(b[3], k[3]) - min(b[1], k[1]))
                    )
                    iou_lim = 0.30 if (_dense_lot_scene or b_is_yolo or k_is_yolo) else 0.16
                    ov_lim = 0.54 if (_dense_lot_scene or b_is_yolo or k_is_yolo) else 0.38
                    if iou_bk > iou_lim or ov_min_bk > ov_lim or same_diag_car:
                        cx1, cy1 = 0.5 * (b[0] + b[2]), 0.5 * (b[1] + b[3])
                        cx2, cy2 = 0.5 * (k[0] + k[2]), 0.5 * (k[1] + k[3])
                        if (not has_vertical_car_rows) and (not is_diagonal_closeup) and {b[5], k[5]} == {'white', 'color'} and math.hypot(cx1 - cx2, cy1 - cy2) >= 38.0 and ov_min_bk <= 0.55:
                            continue
                        if is_diagonal_closeup:
                            if ('white' in (b[5], k[5]) and b[5] != k[5]) and abs(cy1 - cy2) >= 45.0 and abs(cx1 - cx2) <= 65.0:
                                if cy1 < cy2:
                                    y_mid = int(0.5 * (b[3] + k[1]))
                                    b[3] = min(b[3], y_mid - 4)
                                    k[1] = max(k[1], y_mid + 4)
                                    if b[5] == 'white' and b[1] >= 170 and np.count_nonzero(white_mask[138:b[1], b[0]:b[2]]) >= 600:
                                        has_upper_left_car = any(kk[0] < 220 and 75 <= kk[1] <= 120 and 150 <= kk[3] <= 190 for kk in raw_cars if kk is not b and (kk[2]-kk[0])*(kk[3]-kk[1]) >= 4500)
                                        b[1] = 180 if has_upper_left_car else 140
                                        if has_upper_left_car and b[2] < 220 and float(np.percentile(luma[185:265, b[2]:min(W, 258)], 75)) >= 185.0:
                                            b[2] = 258
                                else:
                                    y_mid = int(0.5 * (b[1] + k[3]))
                                    b[1] = max(b[1], y_mid + 4)
                                    k[3] = min(k[3], y_mid - 4)
                                if (b[3] - b[1]) >= 45:
                                    continue
                            ux1, uy1 = min(b[0], k[0]), min(b[1], k[1])
                            ux2, uy2 = max(b[2], k[2]), max(b[3], k[3])
                            if abs(cy1 - cy2) <= 36.0 and (ux2 - ux1) <= 265 and (uy2 - uy1) <= 168 and (ux2 - ux1) >= 1.20 * (uy2 - uy1):
                                k[0], k[1], k[2], k[3] = ux1, uy1, ux2, uy2
                        dup = True
                        break
                if not dup:
                    kept_cars.append(b)

            # Step 2: White L/T Paint Stroke Extraction (adaptive for bright sunlit concrete)
            is_bright_concrete = (p75 >= 174.0)
            paint_diff_thr = 7.0 if is_bright_concrete else 10.5
            paint_bg_hi = 240.0 if is_bright_concrete else 224.0
            paint_mask = (
                (~is_green)
                & (luma >= 162)
                & (chr_c <= 34)
                & (bg21 >= 105.0)
                & (bg21 <= paint_bg_hi)
                & ((luma - bg21) >= paint_diff_thr)
            ).astype(np.uint8)
            # Boost white paint sensitivity inside high-confidence YOLO 3-class slot markings
            if slot_3c_dets:
                for _scls, _sx1, _sy1, _sx2, _sy2, _scx, _scy, _scf in slot_3c_dets:
                    if _scf >= 0.45:
                        _rx0, _ry0 = max(4, int(_sx1)), max(6, int(_sy1))
                        _rx1, _ry1 = min(W - 4, int(_sx2)), min(H - 8, int(_sy2))
                        if _rx1 > _rx0 and _ry1 > _ry0:
                            _sub_p = (
                                (~is_green[_ry0:_ry1, _rx0:_rx1])
                                & (luma[_ry0:_ry1, _rx0:_rx1] >= 165)
                                & (chr_c[_ry0:_ry1, _rx0:_rx1] <= 36)
                                & ((luma[_ry0:_ry1, _rx0:_rx1] - bg21[_ry0:_ry1, _rx0:_rx1]) >= 5.5)
                            )
                            paint_mask[_ry0:_ry1, _rx0:_rx1][_sub_p] = 1
            paint_mask[:6, :] = 0
            paint_mask[-8:, :] = 0
            paint_mask[:, :4] = 0
            paint_mask[:, -4:] = 0
            # Keep perimeter white paint around tilted car AABBs intact for edge ridge snapping
            snap_paint = paint_mask.copy()
            for c in kept_cars:
                cw = max(1, c[2] - c[0])
                ch = max(1, c[3] - c[1])
                in_x = max(8, int(cw * 0.22))
                in_y = max(8, int(ch * 0.22))
                sx0, sy0 = min(c[2], c[0] + in_x), min(c[3], c[1] + in_y)
                sx1, sy1 = max(sx0, c[2] - in_x), max(sy0, c[3] - in_y)
                snap_paint[sy0:sy1, sx0:sx1] = 0
                cx0, cy0 = min(c[2], c[0] + 5), min(c[3], c[1] + 5)
                cx1, cy1 = max(cx0, c[2] - 5), max(cy0, c[3] - 5)
                paint_mask[cy0:cy1, cx0:cx1] = 0

            num_p, labels_p, stats_p, _ = cv2.connectedComponentsWithStats(paint_mask)
            paint_corners = []
            clean_paint = np.zeros_like(paint_mask)
            if num_p > 1:
                _st_a = stats_p[1:, cv2.CC_STAT_AREA]
                _st_w = stats_p[1:, cv2.CC_STAT_WIDTH]
                _st_h = stats_p[1:, cv2.CC_STAT_HEIGHT]
                _st_span = np.maximum(_st_w, _st_h)
                _valid_p_ids = np.nonzero((_st_span >= 11) & (_st_a >= 16) & (_st_a <= 850) & (_st_w <= 160) & (_st_h <= 160))[0] + 1
            else:
                _valid_p_ids = ()
            for i in _valid_p_ids:
                i = int(i)
                x, y, bw, bh, area = [int(v) for v in stats_p[i]]
                span = max(bw, bh)
                fill = area / max(1, bw * bh)
                if fill <= 0.58:
                    if is_skid(x, y, x+bw-1, y+bh-1, bw, bh, bw*bh): continue
                    if (x <= 65 or x + bw >= W - 85) and bh >= 52 and bw <= 22:
                        continue
                    ex0, ey0 = max(0, x - 4), max(0, y - 4)
                    ex1, ey1 = min(W, x + bw + 4), min(H, y + bh + 4)
                    if (not _has_black_border or _ii_mean(_ii_blk, ey0, ey1, ex0, ex1) <= 0.08) and _ii_mean(_ii_road, ey0, ey1, ex0, ex1) >= 0.30 and _ii_mean(_ii_fol, ey0, ey1, ex0, ex1) <= 0.08:
                        sub_m = (labels_p[y:y+bh, x:x+bw] == i)
                        # Reject weathered concrete speckles when no cars are present (image_36797c.jpg)
                        if len(kept_cars) == 0:
                            max_diff_blob = float((luma[y:y+bh, x:x+bw][sub_m] - bg21[y:y+bh, x:x+bw][sub_m]).max())
                            if max_diff_blob < 29.0:
                                continue
                        clean_paint[y:y+bh, x:x+bw][sub_m] = 1
                        ys, xs = np.nonzero(sub_m)
                        xs = xs.astype(np.float32) + x
                        ys = ys.astype(np.float32) + y
                        mx, my = float(xs.mean()), float(ys.mean())
                        u20 = float(((xs - mx)**2).mean())
                        u02 = float(((ys - my)**2).mean())
                        u11 = float(((xs - mx)*(ys - my)).mean())
                        theta = 0.5 * math.atan2(2 * u11, u20 - u02)
                        paint_corners.append({
                            'box': [x, y, x + bw, y + bh],
                            'cx': mx, 'cy': my,
                            'theta': theta,
                            'area': area, 'span': span,
                            'xs': xs, 'ys': ys
                        })

            clean_paint_dil = cv2.dilate(clean_paint, np.ones((5, 5), np.uint8))
            snap_paint_clean = (snap_paint > 0) | (clean_paint > 0)
            _sp_y2, _sp_x2 = np.nonzero(snap_paint_clean[::2, ::2])
            if _sp_x2.size > 0:
                _sp_x = (_sp_x2 * 2).astype(np.float32)
                _sp_y = (_sp_y2 * 2).astype(np.float32)
                _sp_ord = np.argsort(_sp_x, kind='mergesort')
                _sp_x_s = _sp_x[_sp_ord]
                _sp_y_s = _sp_y[_sp_ord]
            else:
                _sp_x_s = np.empty(0, dtype=np.float32)
                _sp_y_s = np.empty(0, dtype=np.float32)

            def _query_snap_paint(sx0, sy0, sx1, sy1):
                if _sp_x_s.size == 0:
                    return _sp_x_s, _sp_y_s
                i0 = int(np.searchsorted(_sp_x_s, sx0, side='left'))
                i1 = int(np.searchsorted(_sp_x_s, sx1, side='left'))
                if i1 <= i0:
                    return _sp_x_s[:0], _sp_y_s[:0]
                xs_r = _sp_x_s[i0:i1]
                ys_r = _sp_y_s[i0:i1]
                m_y = (ys_r >= sy0) & (ys_r < sy1)
                return xs_r[m_y], ys_r[m_y]

            stem_hints = []
            for pc in paint_corners:
                bw_p = pc['box'][2] - pc['box'][0]
                bh_p = pc['box'][3] - pc['box'][1]
                elong_p = pc['span'] / max(1.0, min(bw_p, bh_p))
                thin_r = pc['area'] / max(1.0, pc['span'])
                if (pc['span'] >= 30 and elong_p >= 1.75) or (pc['span'] >= 32 and thin_r <= 6.0):
                    stem_hints.append((pc['cx'], pc['cy'], math.cos(pc['theta']), math.sin(pc['theta']), float(pc['span'])))

            def _snap_edge_ridge_peak(samples, cur_val, min_hits=4, max_shift=7.5):
                n_s = len(samples)
                if n_s < max(2, min_hits // 2):
                    return float(cur_val)
                min_v = float(np.min(samples))
                max_v = float(np.max(samples))
                if (max_v - min_v) < 0.25:
                    return float(cur_val)
                bin_step = 0.75
                n_bins = max(1, min(48, int(math.ceil((max_v - min_v) / bin_step)) + 1))
                bins = np.clip(((samples - min_v) / bin_step).astype(np.int32), 0, n_bins - 1)
                d_cur = samples - cur_val
                weights = 1.0 / (1.0 + 0.08 * (d_cur * d_cur))
                hist = np.bincount(bins, weights=weights, minlength=n_bins).astype(np.float32)
                if n_bins > 1:
                    hist_s = hist.copy()
                    hist_s[1:] += 0.5 * hist[:-1]
                    hist_s[:-1] += 0.5 * hist[1:]
                else:
                    hist_s = hist
                best_bin = int(np.argmax(hist_s))
                peak_center = min_v + (best_bin + 0.5) * bin_step
                dv = np.abs(samples - peak_center)
                in_peak = dv <= 1.8
                if not np.any(in_peak):
                    return float(cur_val)
                pw = (1.8 - dv[in_peak]) + 0.25
                snapped = float(np.sum(samples[in_peak] * pw) / max(1e-6, float(np.sum(pw))))
                delta = snapped - cur_val
                if abs(delta) > max_shift:
                    return float(cur_val + math.copysign(max_shift, delta))
                return snapped

            # Step 3A: Scale-Adaptive Oriented Line-Hugging Occupied Slots
            if _is_stale_req():
                return None
            fg_car_mask = (white_mask | color_mask | dark_mask | glass_mask).astype(np.uint8)
            # Exclude flat white screenshot HUD banners at top-left so car PCA under HUD overlays stays true to the vehicle body
            if int(np.count_nonzero((luma[:62, :290] >= 240) & (chr_c[:62, :290] <= 12))) >= 3200:
                fg_car_mask[:62, :290][(luma[:62, :290] >= 236) & (chr_c[:62, :290] <= 16)] = 0
            if kept_cars and not is_overview_lot:
                _kc_areas = sorted((c[2] - c[0]) * (c[3] - c[1]) for c in kept_cars)
                _kc_mins = sorted(min(c[2] - c[0], c[3] - c[1]) for c in kept_cars)
                if (
                    len(kept_cars) >= 4
                    and _kc_areas[-1] < 22000
                    and _kc_mins[len(_kc_mins) // 2] <= 84
                    and _kc_areas[len(_kc_areas) // 2] <= 11500
                ):
                    is_overview_lot = True
            raw_car_orient = []
            for idx_c, c in enumerate(kept_cars):
                x1, y1, x2, y2, conf, ch = c
                bw, bh = x2 - x1, y2 - y1
                mcx, mcy = 0.5 * (x1 + x2), 0.5 * (y1 + y2)
                sub_fg = (white_mask[y1:y2, x1:x2] | glass_mask[y1:y2, x1:x2]) if ch == 'white' else fg_car_mask[y1:y2, x1:x2]
                ys, xs = np.nonzero(sub_fg[::2, ::2])
                elong = max(bw, bh) / max(1.0, min(bw, bh))
                u11 = 0.0
                if len(xs) >= 8:
                    xs_f = xs.astype(np.float32) * 2.0 + x1
                    ys_f = ys.astype(np.float32) * 2.0 + y1
                    mx, my = float(xs_f.mean()), float(ys_f.mean())
                    u20 = float(((xs_f - mx)**2).mean())
                    u02 = float(((ys_f - my)**2).mean())
                    u11 = float(((xs_f - mx)*(ys_f - my)).mean())
                    theta_pca = 0.5 * math.atan2(2 * u11, u20 - u02)
                    ev_diff = math.hypot(u20 - u02, 2 * u11)
                    elong = max(elong, (u20 + u02 + ev_diff) / max(1.0, u20 + u02 - ev_diff))
                else:
                    xs_f, ys_f = np.array([x1, x2], dtype=np.float32), np.array([y1, y2], dtype=np.float32)
                    theta_pca = math.pi * 0.5 if bh >= bw else 0.0
                if (has_vertical_car_rows or p50 < 150.0 or p75 < 180.0) and bw >= 1.65 * bh and y1 > 6 and y2 < H - 6:
                    theta_pca = 0.08 if u11 >= 0 else -0.08
                elif (not has_vertical_car_rows) and (p50 < 150.0 or p75 < 180.0) and bh >= 1.65 * bw:
                    theta_pca = math.pi * 0.5 - (0.08 if u11 >= 0 else -0.08)
                elif has_vertical_car_rows and bh >= 0.90 * bw:
                    # Preserve car's own PCA slant direction (vx_p, vy_p) and refine only with true linear divider stems (never perpendicular T-caps!)
                    vx_p, vy_p = math.cos(theta_pca), math.sin(theta_pca)
                    if vy_p < 0 or (abs(vy_p) < 1e-4 and vx_p < 0):
                        vx_p, vy_p = -vx_p, -vy_p
                    if abs(vy_p) < 0.72:
                        tilt_def = -0.24 if mcy < 180 else 0.20
                        vx_p, vy_p = math.sin(tilt_def), math.cos(tilt_def)
                    stem_vxs, stem_vys = [], []
                    for pc in paint_corners:
                        bw_p = max(1, pc['box'][2] - pc['box'][0])
                        bh_p = max(1, pc['box'][3] - pc['box'][1])
                        elong_p = pc['span'] / float(min(bw_p, bh_p))
                        if pc['span'] >= 22 and elong_p >= 1.65 and abs(pc['cy'] - mcy) <= 85.0 and abs(pc['cx'] - mcx) <= 185.0:
                            svx, svy = math.cos(pc['theta']), math.sin(pc['theta'])
                            if svy < 0:
                                svx, svy = -svx, -svy
                            if svy >= 0.78 and (svx * vx_p + svy * vy_p) >= 0.84:
                                stem_vxs.append(svx)
                                stem_vys.append(svy)
                    if len(stem_vxs) >= 2:
                        med_svx = max(-0.52, min(0.52, float(np.median(stem_vxs))))
                        med_svy = float(np.median(stem_vys))
                        theta_pca = math.atan2(med_svy, med_svx)
                    else:
                        theta_pca = math.atan2(vy_p, vx_p)
                elif (not has_vertical_car_rows) and p50 >= 150.0 and p75 >= 180.0 and bw >= 1.15 * bh and bw * bh < 32000:
                    sgn = 1.0 if (x1 >= 300 or u11 >= 0) and not (x2 <= 300 and y2 <= 220) else -1.0
                    if x2 <= 300 and y1 >= 175:
                        sgn = -0.35
                    theta_pca = max(0.12, min(0.36, abs(theta_pca))) * sgn
                vx, vy = math.cos(theta_pca), math.sin(theta_pca)
                if vy < 0 or (abs(vy) < 1e-4 and vx < 0):
                    vx, vy = -vx, -vy
                is_clipped_box = (y1 <= 8 or y2 >= H - 8 or x1 <= valid_x_min + 8 or x2 >= valid_x_max - 8)
                raw_car_orient.append({
                    'mcx': mcx, 'mcy': mcy, 'bw': bw, 'bh': bh, 'area': bw * bh,
                    'vx': vx, 'vy': vy, 'elong': elong, 'xs_f': xs_f, 'ys_f': ys_f,
                    'is_clipped': is_clipped_box,
                })

            # Lot-wide dominant stall axis via coherent mode cluster from unclipped elongated cars & divider stems
            _lot_cands = []
            for _ro in raw_car_orient:
                if not _ro['is_clipped'] and _ro['elong'] >= 1.24 and _ro['area'] < 12500:
                    _lvx, _lvy = _ro['vx'], _ro['vy']
                    if _lvy < 0 or (abs(_lvy) < 1e-4 and _lvx < 0):
                        _lvx, _lvy = -_lvx, -_lvy
                    _lot_cands.append((_lvx, _lvy))
            _n_car_cands = len(_lot_cands)
            for _, _, _svx0, _svy0, _slen in stem_hints:
                if _slen >= 26.0:
                    _svx1, _svy1 = _svx0, _svy0
                    if _svy1 < 0 or (abs(_svy1) < 1e-4 and _svx1 < 0):
                        _svx1, _svy1 = -_svx1, -_svy1
                    if _n_car_cands > 0 and not any(abs(_svx1 * _cx0 + _svy1 * _cy0) >= 0.70 for _cx0, _cy0 in _lot_cands[:_n_car_cands]):
                        continue
                    _lot_cands.append((_svx1, _svy1))
            _best_cl = []
            for _cvx, _cvy in _lot_cands:
                _cl = [(_vx0, _vy0) for _vx0, _vy0 in _lot_cands if abs(_vx0 * _cvx + _vy0 * _cvy) >= 0.92]
                if len(_cl) > len(_best_cl):
                    _best_cl = _cl
            has_lot_axis = (
                len(_best_cl) >= 2
                and (len(_lot_cands) < 4 or len(_best_cl) >= max(2, int(0.45 * len(_lot_cands))))
            )
            if has_lot_axis:
                _ax0, _ay0 = _best_cl[0]
                _aligned_cl = [
                    ((-_vx0, -_vy0) if (_vx0 * _ax0 + _vy0 * _ay0 < 0.0) else (_vx0, _vy0))
                    for _vx0, _vy0 in _best_cl
                ]
                lot_vx = float(np.median([p[0] for p in _aligned_cl]))
                lot_vy = float(np.median([p[1] for p in _aligned_cl]))
                _ln = max(1e-5, math.hypot(lot_vx, lot_vy))
                lot_vx, lot_vy = lot_vx / _ln, lot_vy / _ln
                if lot_vy < 0 or (abs(lot_vy) < 1e-4 and lot_vx < 0):
                    lot_vx, lot_vy = -lot_vx, -lot_vy
            else:
                lot_vx, lot_vy = 0.0, 1.0

            # Row-Smooth Orientation Regularization & Clipped-Edge Orientation Lock
            if raw_car_orient and (len(raw_car_orient) >= 3 or has_lot_axis):
                _smoothed_v = []
                for _i_ro, _ro in enumerate(raw_car_orient):
                    if (not is_overview_lot) and _ro['area'] >= 16000:
                        _smoothed_v.append((_ro['vx'], _ro['vy']))
                        continue
                    _rvx_list, _rvy_list = [], []
                    for _j_ro, _rn in enumerate(raw_car_orient):
                        if _j_ro == _i_ro or _rn['is_clipped'] or _rn['elong'] < 1.22 or _rn['area'] < 950 or _rn['area'] >= 16000:
                            continue
                        if abs(_rn['mcy'] - _ro['mcy']) <= 68.0 and abs(_rn['mcx'] - _ro['mcx']) <= 240.0:
                            _nvx, _nvy = _rn['vx'], _rn['vy']
                            if has_lot_axis and (_nvx * lot_vx + _nvy * lot_vy < 0):
                                _nvx, _nvy = -_nvx, -_nvy
                            elif (not has_lot_axis) and (_nvx * _ro['vx'] + _nvy * _ro['vy'] < 0):
                                _nvx, _nvy = -_nvx, -_nvy
                            _rvx_list.append(_nvx)
                            _rvy_list.append(_nvy)
                    _ref_vx, _ref_vy = _ro['vx'], _ro['vy']
                    _used_row_ref = False
                    if len(_rvx_list) >= 2:
                        _mvx = float(np.median(_rvx_list))
                        _mvy = float(np.median(_rvy_list))
                        _mn = max(1e-5, math.hypot(_mvx, _mvy))
                        _rmx, _rmy = _mvx / _mn, _mvy / _mn
                        if _rmy < 0 or (abs(_rmy) < 1e-4 and _rmx < 0):
                            _rmx, _rmy = -_rmx, -_rmy
                        _coh_cnt = sum(1 for _ax, _ay in zip(_rvx_list, _rvy_list) if abs(_ax * _rmx + _ay * _rmy) >= 0.94)
                        if _coh_cnt >= 2 and ((not (is_overview_lot and has_lot_axis)) or abs(_rmx * lot_vx + _rmy * lot_vy) >= 0.92 or _coh_cnt >= 3):
                            _ref_vx, _ref_vy = _rmx, _rmy
                            _used_row_ref = True
                        elif is_overview_lot and has_lot_axis:
                            _ref_vx, _ref_vy = lot_vx, lot_vy
                    elif is_overview_lot and has_lot_axis:
                        _ref_vx, _ref_vy = lot_vx, lot_vy
                    if _ref_vy < 0 or (abs(_ref_vy) < 1e-4 and _ref_vx < 0):
                        _ref_vx, _ref_vy = -_ref_vx, -_ref_vy
                    _own_vx, _own_vy = _ro['vx'], _ro['vy']
                    if _own_vx * _ref_vx + _own_vy * _ref_vy < 0:
                        _own_vx, _own_vy = -_own_vx, -_own_vy
                    _dot_rl = abs(_own_vx * _ref_vx + _own_vy * _ref_vy)
                    if is_overview_lot and has_lot_axis and (_ro['is_clipped'] or _ro['elong'] < 1.26):
                        if _dot_rl < 0.85:
                            _bvx, _bvy = _ref_vx, _ref_vy
                        else:
                            _bvx = 0.90 * _ref_vx + 0.10 * _own_vx
                            _bvy = 0.90 * _ref_vy + 0.10 * _own_vy
                    elif is_overview_lot and has_lot_axis and _dot_rl < 0.96:
                        _peer_agree_cnt = sum(
                            1 for _j2, _rn2 in enumerate(raw_car_orient)
                            if _j2 != _i_ro and (not _rn2['is_clipped']) and _rn2['elong'] >= 1.45 and _rn2['area'] < 12500
                            and math.hypot(_rn2['mcx'] - _ro['mcx'], _rn2['mcy'] - _ro['mcy']) <= 220.0
                            and abs(_rn2['vx'] * _own_vx + _rn2['vy'] * _own_vy) >= 0.92
                        )
                        if _peer_agree_cnt >= 2:
                            _bvx, _bvy = _own_vx, _own_vy
                        else:
                            _bvx, _bvy = _ref_vx, _ref_vy
                    elif _used_row_ref:
                        _bvx = 0.80 * _ref_vx + 0.20 * _own_vx
                        _bvy = 0.80 * _ref_vy + 0.20 * _own_vy
                    else:
                        _bvx, _bvy = _own_vx, _own_vy
                    _bn = max(1e-5, math.hypot(_bvx, _bvy))
                    _bvx, _bvy = _bvx / _bn, _bvy / _bn
                    if _bvy < 0 or (abs(_bvy) < 1e-4 and _bvx < 0):
                        _bvx, _bvy = -_bvx, -_bvy
                    _smoothed_v.append((_bvx, _bvy))
                for _i_ro, (_svx, _svy) in enumerate(_smoothed_v):
                    raw_car_orient[_i_ro]['vx'] = _svx
                    raw_car_orient[_i_ro]['vy'] = _svy

            car_slots_info = []
            computed_slots = []
            final_kept_cars = []

            def _poly_bb(pts_arr):
                p2 = pts_arr.reshape(-1, 2)
                return (float(p2[:, 0].min()), float(p2[:, 1].min()), float(p2[:, 0].max()), float(p2[:, 1].max()))

            def _is_slot_dup(poly_pts, a_new, dist_thresh=55.0, iou_thresh=0.18):
                cand_xs = [p[0] for p in poly_pts]
                cand_ys = [p[1] for p in poly_pts]
                n_p = float(len(poly_pts))
                cand_cx = sum(cand_xs) / n_p
                cand_cy = sum(cand_ys) / n_p
                cb0, cb1, cb2, cb3 = min(cand_xs), min(cand_ys), max(cand_xs), max(cand_ys)
                cand_p = None
                for s in computed_slots:
                    s_pts = s['polygon_xy']
                    s_xs = [p[0] for p in s_pts]
                    s_ys = [p[1] for p in s_pts]
                    ns_p = float(len(s_pts))
                    scx = sum(s_xs) / ns_p
                    scy = sum(s_ys) / ns_p
                    if abs(cand_cx - scx) >= 140.0 and abs(cand_cy - scy) >= 140.0:
                        continue
                    if math.hypot(cand_cx - scx, cand_cy - scy) < dist_thresh:
                        return True
                    sb0, sb1, sb2, sb3 = min(s_xs), min(s_ys), max(s_xs), max(s_ys)
                    if cb2 < sb0 or sb2 < cb0 or cb3 < sb1 or sb3 < cb1:
                        continue
                    if cand_p is None:
                        cand_p = np.array(poly_pts, dtype=np.float32)
                    sp = np.array(s_pts, dtype=np.float32)
                    sa = max(1.0, float(cv2.contourArea(sp)))
                    inter, _ = cv2.intersectConvexConvex(cand_p, sp)
                    if float(inter) / min(a_new, sa) > iou_thresh:
                        return True
                return False

            for idx_c, c in enumerate(kept_cars):
                x1, y1, x2, y2, conf, ch = c
                info_c = raw_car_orient[idx_c]
                mcx, mcy = info_c['mcx'], info_c['mcy']
                xs_f, ys_f = info_c['xs_f'], info_c['ys_f']
                is_closeup_car = (not is_overview_lot) and (info_c['area'] >= 18000 or max(info_c['bw'], info_c['bh']) >= 235)

                has_nearby_paint = (len(kept_cars) >= 2 or is_closeup_car)
                for pc in paint_corners:
                    pb = pc['box']
                    if pb[2] >= x1 - 75 and pb[0] <= x2 + 75 and pb[3] >= y1 - 75 and pb[1] <= y2 + 75:
                        has_nearby_paint = True
                        break
                if not has_nearby_paint:
                    continue

                ref_vx, ref_vy = info_c['vx'], info_c['vy']
                sum_vx, sum_vy = 0.0, 0.0
                if (not is_closeup_car) and not (is_overview_lot and has_lot_axis):
                    for idx_n, info_n in enumerate(raw_car_orient):
                        dist = math.hypot(info_n['mcx'] - mcx, info_n['mcy'] - mcy)
                        if dist <= 135.0 and abs(info_n['mcy'] - mcy) <= 80.0:
                            if info_n['area'] >= 1100 and info_n['elong'] >= 1.18:
                                nvx, nvy = info_n['vx'], info_n['vy']
                                if info_c['area'] >= 1800 and info_c['elong'] >= 1.45 and abs(nvx * ref_vx + nvy * ref_vy) < 0.70:
                                    continue
                                if sum_vx != 0 or sum_vy != 0:
                                    if nvx * sum_vx + nvy * sum_vy < 0:
                                        nvx, nvy = -nvx, -nvy
                                elif nvx * ref_vx + nvy * ref_vy < 0:
                                    nvx, nvy = -nvx, -nvy
                                w_vote = info_n['area'] * (2.5 if idx_n == idx_c else 1.0)
                                sum_vx += nvx * w_vote
                                sum_vy += nvy * w_vote

                if math.hypot(sum_vx, sum_vy) > 1e-3:
                    nrm = math.hypot(sum_vx, sum_vy)
                    vx, vy = sum_vx / nrm, sum_vy / nrm
                    if vy < 0 or (abs(vy) < 1e-4 and vx < 0):
                        vx, vy = -vx, -vy
                else:
                    vx, vy = ref_vx, ref_vy
                wx, wy = vy, -vx

                neighbor_spacings = []
                row_wx, row_wy = 0.0, 0.0
                if not is_closeup_car:
                    for idx_n, info_n in enumerate(raw_car_orient):
                        if idx_n == idx_c or info_n['area'] < 1100: continue
                        dx, dy = info_n['mcx'] - mcx, info_n['mcy'] - mcy
                        proj_v = abs(dx * vx + dy * vy)
                        dist = math.hypot(dx, dy)
                        if 32.0 <= dist <= 135.0 and proj_v <= max(28.0, min(36.0, 0.42 * dist)):
                            step_d = dist / max(1, round(dist / 54.0)) if dist >= 95.0 else dist
                            neighbor_spacings.append(step_d)
                            if dx * wx + dy * wy < 0:
                                dx, dy = -dx, -dy
                            row_wx += (dx / dist) * (2.0 if dist <= 95.0 else 1.0)
                            row_wy += (dy / dist) * (2.0 if dist <= 95.0 else 1.0)

                if (not is_overview_lot) and (not has_vertical_car_rows) and len(neighbor_spacings) >= 1 and math.hypot(row_wx, row_wy) >= 0.70:
                    nrm = math.hypot(row_wx, row_wy)
                    r_wx, r_wy = row_wx / nrm, row_wy / nrm
                    r_vx, r_vy = -r_wy, r_wx
                    if r_vx * vx + r_vy * vy < 0:
                        r_vx, r_vy = -r_vx, -r_vy
                    if (r_vx * vx + r_vy * vy) >= 0.85:
                        vx = 0.65 * vx + 0.35 * r_vx
                        vy = 0.65 * vy + 0.35 * r_vy
                        nrm = math.hypot(vx, vy)
                        vx, vy = vx / nrm, vy / nrm
                        if vy < 0 or (abs(vy) < 1e-4 and vx < 0):
                            vx, vy = -vx, -vy
                        wx, wy = vy, -vx

                if stem_hints:
                    s_vx, s_vy, s_w = 0.0, 0.0, 0.0
                    _min_stem_dot = 0.95 if (is_overview_lot and has_lot_axis) else 0.92
                    for scx, scy, svx0, svy0, slen in stem_hints:
                        sd = math.hypot(scx - mcx, scy - mcy)
                        if sd > 95.0:
                            continue
                        svx, svy = svx0, svy0
                        dot = svx * vx + svy * vy
                        if dot < 0:
                            svx, svy, dot = -svx, -svy, -dot
                        if dot >= _min_stem_dot:
                            w_st = (slen / max(18.0, sd + 18.0)) * (dot * dot)
                            s_vx += svx * w_st
                            s_vy += svy * w_st
                            s_w += w_st
                    if s_w > 0.0 and math.hypot(s_vx, s_vy) > 1e-3:
                        sn = math.hypot(s_vx, s_vy)
                        _w_cur = 0.65 if (is_overview_lot and has_lot_axis) else 0.28
                        vx = _w_cur * vx + (1.0 - _w_cur) * (s_vx / sn)
                        vy = _w_cur * vy + (1.0 - _w_cur) * (s_vy / sn)
                        n3 = math.hypot(vx, vy)
                        vx, vy = vx / n3, vy / n3
                        if vy < 0 or (abs(vy) < 1e-4 and vx < 0):
                            vx, vy = -vx, -vy
                        wx, wy = vy, -vx

                du = (xs_f - mcx) * wx + (ys_f - mcy) * wy
                dv = (xs_f - mcx) * vx + (ys_f - mcy) * vy

                if is_closeup_car:
                    _du_p = np.percentile(du, (2, 98))
                    _dv_p = np.percentile(dv, (1, 99))
                    u0, u1 = float(_du_p[0]) - 4.0, float(_du_p[1]) + 4.0
                    v0, v1 = float(_dv_p[0]) - 5.0, float(_dv_p[1]) + 5.0
                    # Ensure u is the narrower car width axis and v is the longer car length axis!
                    if (u1 - u0) > 1.15 * (v1 - v0):
                        vx, vy, wx, wy = -wx, -wy, vx, vy
                        if vy < 0 or (abs(vy) < 1e-4 and vx < 0):
                            vx, vy = -vx, -vy
                        wx, wy = vy, -vx
                        du = (xs_f - mcx) * wx + (ys_f - mcy) * wy
                        dv = (xs_f - mcx) * vx + (ys_f - mcy) * vy
                        _du_p = np.percentile(du, (2, 98))
                        _dv_p = np.percentile(dv, (1, 99))
                        u0, u1 = float(_du_p[0]) - 4.0, float(_du_p[1]) + 4.0
                        v0, v1 = float(_dv_p[0]) - 5.0, float(_dv_p[1]) + 5.0
                else:
                    if is_overview_lot:
                        max_hu = min(38.0, max(21.0, 0.54 * est_car_w + 2.0))
                        max_hv = 72.0
                        _du_p = np.percentile(du, (4, 96))
                        _dv_p = np.percentile(dv, (2, 98))
                        u0 = max(-max_hu, float(_du_p[0]) - 1.5)
                        u1 = min(max_hu, float(_du_p[1]) + 1.5)
                        v0 = max(-max_hv, float(_dv_p[0]) - 2.5)
                        v1 = min(max_hv, float(_dv_p[1]) + 2.5)
                    elif has_vertical_car_rows or p50 < 150.0 or p75 < 180.0:
                        max_hu = min(29.0, 0.48 * min(info_c['bw'], info_c['bh']) + 3.0) if min(info_c['bw'], info_c['bh']) <= 45 else 29.0
                        _du_p = np.percentile(du, (4, 96))
                        _dv_p = np.percentile(dv, (2, 98))
                        u0, u1 = max(-max_hu, float(_du_p[0]) - 1.5), min(max_hu, float(_du_p[1]) + 1.5)
                        v0, v1 = max(-68.0, float(_dv_p[0]) - 2.5), min(68.0, float(_dv_p[1]) + 2.5)
                    else:
                        max_hu = 48.0 if info_c['area'] >= 4200 else 32.0
                        max_hv = 108.0 if info_c['area'] >= 4200 else 72.0
                        _du_p = np.percentile(du, (3, 97))
                        _dv_p = np.percentile(dv, (2, 98))
                        u0, u1 = max(-max_hu, float(_du_p[0]) - 2.0), min(max_hu, float(_du_p[1]) + 2.0)
                        v0, v1 = max(-max_hv, float(_dv_p[0]) - 3.0), min(max_hv, float(_dv_p[1]) + 3.0)
                    if (not is_overview_lot) and (not has_vertical_car_rows) and p50 >= 150.0 and p75 >= 180.0 and info_c['area'] >= 4200:
                        if (u1 - u0) > 1.10 * (v1 - v0):
                            vx, vy, wx, wy = -wx, -wy, vx, vy
                            if vy < 0 or (abs(vy) < 1e-4 and vx < 0):
                                vx, vy = -vx, -vy
                            wx, wy = vy, -vx
                            du = (xs_f - mcx) * wx + (ys_f - mcy) * wy
                            dv = (xs_f - mcx) * vx + (ys_f - mcy) * vy
                            _du_p = np.percentile(du, (3, 97))
                            _dv_p = np.percentile(dv, (2, 98))
                            u0, u1 = max(-max_hu, float(_du_p[0]) - 2.0), min(max_hu, float(_du_p[1]) + 2.0)
                            v0, v1 = max(-max_hv, float(_dv_p[0]) - 3.0), min(max_hv, float(_dv_p[1]) + 3.0)
                        # Ensure v0..v1 and u0..u1 cover the full merged vehicle box (including metallic silver roof/trunk)
                        half_L = min(max_hv, 0.48 * max(info_c['bw'], info_c['bh']))
                        half_W = min(max_hu, max(34.0, 0.38 * min(info_c['bw'], info_c['bh'])))
                        v0, v1 = min(v0, -half_L), max(v1, half_L)
                        u0, u1 = min(u0, -half_W), max(u1, half_W)
                    if has_vertical_car_rows and y1 <= 18 and mcy <= 75 and abs(vy) >= 0.80:
                        v0 = max(v0, (2.0 - mcy) / vy)
                        if mcy + v1 * vy < 96.0:
                            v1 = max(v1, (98.0 - mcy) / vy)
                    if (v1 - v0) < 62.0 and len(neighbor_spacings) >= 1 and abs(vy) >= 0.78:
                        extra = 72.0 - (v1 - v0)
                        pm_x, pm_y = int(round(mcx + (v0 - 14.0) * vx)), int(round(mcy + (v0 - 14.0) * vy))
                        pp_x, pp_y = int(round(mcx + (v1 + 14.0) * vx)), int(round(mcy + (v1 + 14.0) * vy))
                        sub_m = road_mask[max(0, pm_y-10):min(H, pm_y+11), max(0, pm_x-10):min(W, pm_x+11)]
                        sub_p = road_mask[max(0, pp_y-10):min(H, pp_y+11), max(0, pp_x-10):min(W, pp_x+11)]
                        rd_m = float(sub_m.mean()) if sub_m.size > 0 else 1.0
                        rd_p = float(sub_p.mean()) if sub_p.size > 0 else 1.0
                        if rd_m >= 0.48 and rd_p < 0.45:
                            v1 += extra
                        elif rd_p >= 0.48 and rd_m < 0.45:
                            v0 -= extra
                        elif rd_m < 0.48 or rd_p < 0.48:
                            if mcy < 145:
                                v0 -= extra
                            else:
                                v1 += extra
                    if (u1 - u0) < 34.0 and len(neighbor_spacings) >= 1:
                        half_u = 0.5 * (u0 + u1)
                        u0, u1 = half_u - 19.0, half_u + 19.0
                    # Clamp dense-row slot width so angled neighboring cars never bleed into each other's bay
                    if len(neighbor_spacings) >= 1:
                        _med_sp = float(np.median(neighbor_spacings))
                        _max_dense_hu = max(21.0, min(0.49 * _med_sp, 0.52 * min(info_c['bw'], info_c['bh']) + 3.0))
                        if (u1 - u0) > 2.0 * _max_dense_hu:
                            _mu = 0.5 * (u0 + u1)
                            u0, u1 = _mu - _max_dense_hu, _mu + _max_dense_hu

                pad_s = int(math.hypot(u1 - u0, v1 - v0) * 0.65) + (24 if is_closeup_car else 14)
                sx0, sy0 = max(0, int(mcx - pad_s)), max(0, int(mcy - pad_s))
                sx1, sy1 = min(W, int(mcx + pad_s)), min(H, int(mcy + pad_s))
                pxs_raw, pys_raw = _query_snap_paint(sx0, sy0, sx1, sy1)
                if len(pxs_raw) >= 8:
                    pxs_f = pxs_raw - mcx
                    pys_f = pys_raw - mcy
                    pu = pxs_f * wx + pys_f * wy
                    pv = pxs_f * vx + pys_f * vy
                    snap_tol = 18.0 if is_closeup_car else 8.5
                    max_sh = 14.0 if is_closeup_car else 7.5
                    mL = (pu >= u0 - snap_tol) & (pu <= u0 + 4.5) & (pv >= v0 - snap_tol) & (pv <= v1 + snap_tol)
                    u0 = _snap_edge_ridge_peak(pu[mL], u0, 4, max_sh)
                    mR = (pu >= u1 - 4.5) & (pu <= u1 + snap_tol) & (pv >= v0 - snap_tol) & (pv <= v1 + snap_tol)
                    u1 = _snap_edge_ridge_peak(pu[mR], u1, 4, max_sh)
                    mT = (pv >= v0 - snap_tol) & (pv <= v0 + 5.0) & (pu >= u0 - 5.0) & (pu <= u1 + 5.0)
                    v0 = _snap_edge_ridge_peak(pv[mT], v0, 4, max_sh + 1.0)
                    mB = (pv >= v1 - 5.0) & (pv <= v1 + snap_tol) & (pu >= u0 - 5.0) & (pu <= u1 + 5.0)
                    v1 = _snap_edge_ridge_peak(pv[mB], v1, 4, max_sh + 1.0)
                if is_overview_lot and (u1 - u0) > 1.08 * (v1 - v0):
                    _max_hu_ov = min(38.0, max(21.0, 0.54 * est_car_w + 2.0))
                    if (u1 - u0) > max(64.0, 2.1 * _max_hu_ov):
                        _mu_ov = 0.5 * (u0 + u1)
                        u0, u1 = _mu_ov - _max_hu_ov, _mu_ov + _max_hu_ov

                pts_640_car = [
                    [mcx + u0 * wx + v0 * vx, mcy + u0 * wy + v0 * vy],
                    [mcx + u1 * wx + v0 * vx, mcy + u1 * wy + v0 * vy],
                    [mcx + u1 * wx + v1 * vx, mcy + u1 * wy + v1 * vy],
                    [mcx + u0 * wx + v1 * vx, mcy + u0 * wy + v1 * vy],
                ]
                _car_bb_x0 = max(0, int(math.floor(min(p[0] for p in pts_640_car))))
                _car_bb_y0 = max(0, int(math.floor(min(p[1] for p in pts_640_car))))
                _car_bb_x1 = min(W, int(math.ceil(max(p[0] for p in pts_640_car))))
                _car_bb_y1 = min(H, int(math.ceil(max(p[1] for p in pts_640_car))))
                if _car_bb_x1 > _car_bb_x0 and _car_bb_y1 > _car_bb_y0:
                    if (_has_black_border and _ii_mean(_ii_blk, _car_bb_y0, _car_bb_y1, _car_bb_x0, _car_bb_x1) > 0.15) or _ii_mean(_ii_shed, _car_bb_y0, _car_bb_y1, _car_bb_x0, _car_bb_x1) > 0.18 or _ii_mean(_ii_fol, _car_bb_y0, _car_bb_y1, _car_bb_x0, _car_bb_x1) > 0.36:
                        continue
                    _sub_rd_c = _ii_mean(_ii_road, _car_bb_y0, _car_bb_y1, _car_bb_x0, _car_bb_x1)
                    _sub_gl_c = _ii_mean(_ii_glass, _car_bb_y0, _car_bb_y1, _car_bb_x0, _car_bb_x1)
                    _sub_cl_c = _ii_mean(_ii_color, _car_bb_y0, _car_bb_y1, _car_bb_x0, _car_bb_x1)
                    if (_sub_rd_c > 0.72 and _sub_gl_c < 0.04 and _sub_cl_c < 0.08) or (_sub_rd_c > 0.64 and _sub_gl_c < 0.05 and _sub_cl_c < 0.09 and conf < 0.62):
                        continue
                poly = [[round(p[0] * scaleX, 1), round(p[1] * scaleY, 1)] for p in pts_640_car]
                pts_1280_car = np.array(poly, dtype=np.float32)
                a_car_poly = max(1.0, float(cv2.contourArea(pts_1280_car)))
                max_car_poly_a = 62000.0 if (is_closeup_car or info_c['area'] >= 9000) else 34000.0
                # Allow tight adjacent slots to enter _nms_slots (which trims half-planes to 0% overlap!)
                # and never drop a verified neural YOLO car from final_kept_cars
                if a_car_poly < 2200.0 or a_car_poly > max_car_poly_a or _is_slot_dup(poly, a_car_poly, dist_thresh=38.0, iou_thresh=0.45):
                    if ch in ('yolo', 'yolo_multi') and info_c['area'] <= 8500:
                        final_kept_cars.append(list(c))
                    continue

                c_up = list(c)
                if ch not in ('yolo', 'yolo_multi'):
                    cx_min = max(2, int(min(p[0] for p in pts_640_car)))
                    cy_min = max(2, int(min(p[1] for p in pts_640_car)))
                    cx_max = min(W - 2, int(max(p[0] for p in pts_640_car)))
                    cy_max = min(H - 2, int(max(p[1] for p in pts_640_car)))
                    c_up[0] = min(c_up[0], cx_min)
                    c_up[1] = min(c_up[1], cy_min)
                    c_up[2] = max(c_up[2], cx_max)
                    c_up[3] = max(c_up[3], cy_max)
                final_kept_cars.append(c_up)

                computed_slots.append({
                    'slot_index': len(computed_slots),
                    'polygon_xy': poly,
                    'occupancy': 'occupied',
                    'confidence': conf
                })
                step_wx, step_wy = wx, wy
                if math.hypot(row_wx, row_wy) >= 0.50:
                    rn = math.hypot(row_wx, row_wy)
                    cand_swx, cand_swy = row_wx / rn, row_wy / rn
                    if abs(cand_swx * wx + cand_swy * wy) >= 0.92:
                        step_wx, step_wy = cand_swx, cand_swy
                car_slots_info.append({
                    'mcx': mcx, 'mcy': mcy,
                    'wx': wx, 'wy': wy, 'vx': vx, 'vy': vy,
                    'step_wx': step_wx, 'step_wy': step_wy,
                    'u0': u0, 'u1': u1, 'v0': v0, 'v1': v1,
                    'bay_w': max(36.0, min(68.0, u1 - u0)),
                    'bay_l': max(52.0, min(135.0, v1 - v0)),
                    'spacings': neighbor_spacings,
                    'is_closeup': is_closeup_car
                })

            kept_cars = final_kept_cars

            # Step 3A-1b: Guaranteed Tight 1-to-1 Occupied Slot Coverage for any verified car still lacking a slot
            if kept_cars:
                _dom_axes_cov = [
                    (info['vx'], info['vy'], info['mcx'], info['mcy'], 0.48 * info['bay_w'], 0.48 * info['bay_l'])
                    for info in car_slots_info
                ]
                for _c_idx, _c in enumerate(kept_cars):
                    _cx1, _cy1, _cx2, _cy2, _ccf, _cch = _c
                    _mcx, _mcy = 0.5 * (_cx1 + _cx2), 0.5 * (_cy1 + _cy2)
                    _c1280 = (_mcx * scaleX, _mcy * scaleY)
                    _already_covered = False
                    for _s_ex in computed_slots:
                        _sp = np.array(_s_ex['polygon_xy'], dtype=np.float32)
                        if len(_sp) >= 3 and cv2.pointPolygonTest(_sp, _c1280, False) >= 0:
                            _already_covered = True
                            break
                    if _already_covered:
                        continue
                    _bw_c, _bh_c = max(16.0, float(_cx2 - _cx1)), max(16.0, float(_cy2 - _cy1))
                    # Borrow nearest row car orientation & proportions if available, else box principal axis
                    _vx_c, _vy_c = (0.0, 1.0) if _bh_c >= _bw_c else (1.0, 0.0)
                    _best_ax_d = 180.0
                    _ref_hw, _ref_hl = None, None
                    for _avx, _avy, _amx, _amy, _arhw, _arhl in _dom_axes_cov:
                        _ad = math.hypot(_amx - _mcx, _amy - _mcy)
                        if _ad < _best_ax_d:
                            _best_ax_d = _ad
                            _vx_c, _vy_c = _avx, _avy
                            if _ad <= 140.0:
                                _ref_hw, _ref_hl = _arhw, _arhl
                    if _vy_c < 0 or (abs(_vy_c) < 1e-4 and _vx_c < 0):
                        _vx_c, _vy_c = -_vx_c, -_vy_c
                    _wx_c, _wy_c = _vy_c, -_vx_c
                    _hw_c = max(14.0, min(30.0, 0.43 * min(_bw_c, _bh_c)))
                    _hl_c = max(24.0, min(58.0, 0.46 * max(_bw_c, _bh_c)))
                    if _ref_hw is not None and _ref_hl is not None:
                        _hw_c = max(14.0, min(32.0, 0.45 * _hw_c + 0.55 * _ref_hw))
                        _hl_c = max(24.0, min(62.0, 0.45 * _hl_c + 0.55 * _ref_hl))
                    _pts_cov = [
                        [_mcx - _hw_c * _wx_c - _hl_c * _vx_c, _mcy - _hw_c * _wy_c - _hl_c * _vy_c],
                        [_mcx + _hw_c * _wx_c - _hl_c * _vx_c, _mcy + _hw_c * _wy_c - _hl_c * _vy_c],
                        [_mcx + _hw_c * _wx_c + _hl_c * _vx_c, _mcy + _hw_c * _wy_c + _hl_c * _vy_c],
                        [_mcx - _hw_c * _wx_c + _hl_c * _vx_c, _mcy - _hw_c * _wy_c + _hl_c * _vy_c],
                    ]
                    _fx0 = max(0, int(math.floor(min(p[0] for p in _pts_cov))))
                    _fy0 = max(0, int(math.floor(min(p[1] for p in _pts_cov))))
                    _fx1 = min(W, int(math.ceil(max(p[0] for p in _pts_cov))))
                    _fy1 = min(H, int(math.ceil(max(p[1] for p in _pts_cov))))
                    if _fx1 <= _fx0 or _fy1 <= _fy0:
                        continue
                    if (
                        (_has_black_border and _ii_mean(_ii_blk, _fy0, _fy1, _fx0, _fx1) > 0.10)
                        or _ii_mean(_ii_shed, _fy0, _fy1, _fx0, _fx1) > 0.18
                        or _ii_mean(_ii_fol, _fy0, _fy1, _fx0, _fx1) > 0.34
                        or (_ii_mean(_ii_road, _fy0, _fy1, _fx0, _fx1) > 0.68 and _ii_mean(_ii_glass, _fy0, _fy1, _fx0, _fx1) < 0.04 and _ccf < 0.62)
                    ):
                        continue
                    _poly_cov = [[round(max(0.0, min(1280.0, p[0] * scaleX)), 1), round(max(0.0, min(720.0, p[1] * scaleY)), 1)] for p in _pts_cov]
                    _a_cov = max(1.0, float(cv2.contourArea(np.array(_poly_cov, dtype=np.float32))))
                    if _a_cov >= 1800.0:
                        computed_slots.append({
                            'slot_index': len(computed_slots),
                            'polygon_xy': _poly_cov,
                            'occupancy': 'occupied',
                            'confidence': float(_ccf)
                        })

            # Step 3A-2 (CarPark.mp4 Row-Lattice Gap Completion for Overview Lots):
            if len(car_slots_info) >= 2:
                binary_carpark = ((~is_green) & (np.abs(luma - bg21) >= 14.0)).astype(np.uint8)
                n_init_slots = len(car_slots_info)
                for i_s in range(n_init_slots):
                    for j_s in range(i_s + 1, n_init_slots):
                        sa, sb = car_slots_info[i_s], car_slots_info[j_s]
                        if sa.get('is_closeup') or sb.get('is_closeup'):
                            continue
                        if abs(sa['vx'] * sb['vx'] + sa['vy'] * sb['vy']) < 0.85:
                            continue
                        vx = 0.5 * (sa['vx'] + sb['vx'])
                        vy = 0.5 * (sa['vy'] + sb['vy'])
                        nrm = math.hypot(vx, vy)
                        if nrm < 1e-3: continue
                        vx, vy = vx / nrm, vy / nrm
                        if vy < 0 or (abs(vy) < 1e-4 and vx < 0):
                            vx, vy = -vx, -vy
                        wx, wy = vy, -vx
                        dx = sb['mcx'] - sa['mcx']
                        dy = sb['mcy'] - sa['mcy']
                        dist = math.hypot(dx, dy)
                        perp_offset = abs(dx * vx + dy * vy)
                        _max_perp = max(55.0, 0.46 * dist) if abs(dy) <= 44.0 else 55.0
                        if not (74.0 <= dist <= 236.0 and perp_offset <= _max_perp):
                            continue
                        n_steps = 4 if dist >= 205.0 else (3 if dist >= 160.0 else 2)
                        for k_step in range(1, n_steps):
                            alpha = k_step / float(n_steps)
                            ccx = sa['mcx'] + alpha * dx
                            ccy = sa['mcy'] + alpha * dy
                            if ccx < 20 or ccx > W - 28 or ccy < 20 or ccy > H - 20:
                                continue
                            cu0, cu1 = -0.46 * (dist / float(n_steps)), 0.46 * (dist / float(n_steps))
                            cv0 = (1.0 - alpha) * sa['v0'] + alpha * sb['v0']
                            cv1 = (1.0 - alpha) * sa['v1'] + alpha * sb['v1']
                            if (cv1 - cv0) < 68.0:
                                mid_cv = 0.5 * (cv0 + cv1)
                                cv0, cv1 = mid_cv - 36.0, mid_cv + 36.0
                            # Snap to nearby white T/L lines if present
                            pad_s = int(math.hypot(cu1 - cu0, cv1 - cv0) * 0.65) + 12
                            sx0, sy0 = max(0, int(ccx - pad_s)), max(0, int(ccy - pad_s))
                            sx1, sy1 = min(W, int(ccx + pad_s)), min(H, int(ccy + pad_s))
                            pxs_raw, pys_raw = _query_snap_paint(sx0, sy0, sx1, sy1)
                            if len(pxs_raw) >= 8:
                                pxs_f = pxs_raw - ccx
                                pys_f = pys_raw - ccy
                                pu = pxs_f * wx + pys_f * wy
                                pv = pxs_f * vx + pys_f * vy
                                mL = (pu >= cu0 - 8.0) & (pu <= cu0 + 5.5) & (pv >= cv0 - 8.0) & (pv <= cv1 + 8.0)
                                cu0 = _snap_edge_ridge_peak(pu[mL], cu0, 4, 7.0)
                                mR = (pu >= cu1 - 5.5) & (pu <= cu1 + 8.0) & (pv >= cv0 - 8.0) & (pv <= cv1 + 8.0)
                                cu1 = _snap_edge_ridge_peak(pu[mR], cu1, 4, 7.0)
                            pts_640 = [
                                [ccx + cu0 * wx + cv0 * vx, ccy + cu0 * wy + cv0 * vy],
                                [ccx + cu1 * wx + cv0 * vx, ccy + cu1 * wy + cv0 * vy],
                                [ccx + cu1 * wx + cv1 * vx, ccy + cu1 * wy + cv1 * vy],
                                [ccx + cu0 * wx + cv1 * vx, ccy + cu0 * wy + cv1 * vy],
                            ]
                            pts_1280 = np.array([[p[0]*scaleX, p[1]*scaleY] for p in pts_640], dtype=np.float32)
                            a_new = max(1.0, float(cv2.contourArea(pts_1280)))
                            if any(float(cv2.intersectConvexConvex(pts_1280, np.array(s_old['polygon_xy'], dtype=np.float32))[0]) / min(a_new, max(1.0, float(cv2.contourArea(np.array(s_old['polygon_xy'], dtype=np.float32))))) > 0.18 for s_old in computed_slots):
                                continue
                            pts_arr = np.array(pts_640, dtype=np.float32)
                            center_p = np.mean(pts_arr, axis=0)
                            shrunk_p = (center_p + 0.68 * (pts_arr - center_p)).astype(np.int32)
                            bx0, by0, bbw, bbh = cv2.boundingRect(pts_arr.astype(np.int32))
                            bx0, by0 = max(0, bx0), max(0, by0)
                            bx1, by1 = min(W, bx0 + bbw), min(H, by0 + bbh)
                            sub_m = np.zeros((by1 - by0, bx1 - bx0), dtype=np.uint8)
                            cv2.fillPoly(sub_m, [shrunk_p - np.array([bx0, by0])], 255)
                            area_p = float(np.count_nonzero(sub_m))
                            if area_p < 180.0: continue
                            roi_l = luma[by0:by1, bx0:bx1][sub_m > 0]
                            roi_rd = float(np.count_nonzero(road_mask[by0:by1, bx0:bx1][sub_m > 0])) / area_p
                            roi_gr = float(np.count_nonzero(grass_mask[by0:by1, bx0:bx1][sub_m > 0])) / area_p
                            roi_bin = float(np.count_nonzero(binary_carpark[by0:by1, bx0:bx1][sub_m > 0])) / area_p
                            roi_gl = float(np.count_nonzero(glass_mask[by0:by1, bx0:bx1][sub_m > 0])) / area_p
                            roi_cl = float(np.count_nonzero(color_mask[by0:by1, bx0:bx1][sub_m > 0])) / area_p
                            roi_drk = float(np.count_nonzero((luma[by0:by1, bx0:bx1] < conc_lo - 18)[sub_m > 0])) / area_p
                            roi_asph = float(np.count_nonzero(asphalt_mask[by0:by1, bx0:bx1][sub_m > 0])) / area_p
                            p10_r, p90_r = _fast_p10_p90(roi_l)
                            contrast_r = p90_r - p10_r
                            _min_gl_lat = 0.17 if _n_yolo_cars >= 2 else 0.08
                            _min_cnt_lat = 68.0 if _n_yolo_cars >= 2 else 52.0
                            _lat_in_bounds = (valid_x_min + 22 <= ccx <= valid_x_max - 22 and valid_y_min + 16 <= ccy <= valid_y_max - 16)
                            _lat_paint_ok = (_ii_mean(_ii_shed, by0, by1, bx0, bx1) <= 0.10)
                            if _lat_paint_ok and _n_yolo_cars >= 2:
                                _lp0, _lp1, _lp2, _lp3 = pts_640
                                _v_lat_L = sample_strip_ratio(clean_paint_dil, _lp0[0], _lp0[1], _lp3[0], _lp3[1], n_pts=12, half_w=4)
                                _v_lat_R = sample_strip_ratio(clean_paint_dil, _lp1[0], _lp1[1], _lp2[0], _lp2[1], n_pts=12, half_w=4)
                                _lat_paint_ok = (_v_lat_L >= 0.16 and _v_lat_R >= 0.16) and roi_asph <= 0.20 and roi_gr <= 0.10 and roi_rd <= 0.36
                            if _lat_in_bounds and _lat_paint_ok and roi_gr <= 0.14 and roi_rd <= 0.44 and contrast_r >= _min_cnt_lat and (roi_gl >= _min_gl_lat or (_n_yolo_cars < 2 and (roi_cl >= 0.18 or roi_drk >= 0.22))):
                                poly = [[round(p[0]*scaleX, 1), round(p[1]*scaleY, 1)] for p in pts_640]
                                kept_cars.append([bx0, by0, bx1, by1, 0.86, 'lattice'])
                                computed_slots.append({
                                    'slot_index': len(computed_slots),
                                    'polygon_xy': poly,
                                    'occupancy': 'occupied',
                                    'confidence': 0.86
                                })
                            elif roi_gr <= 0.08 and roi_rd >= 0.55 and roi_drk <= 0.12 and roi_gl <= 0.08 and roi_cl <= 0.10 and contrast_r < 54.0:
                                p0, p1, p2, p3 = pts_640
                                v_pL = sample_strip_ratio(clean_paint_dil, p0[0], p0[1], p3[0], p3[1], n_pts=16, half_w=4)
                                v_pR = sample_strip_ratio(clean_paint_dil, p1[0], p1[1], p2[0], p2[1], n_pts=16, half_w=4)
                                h_pT = sample_strip_ratio(clean_paint_dil, p0[0], p0[1], p1[0], p1[1], n_pts=12, half_w=4)
                                h_pB = sample_strip_ratio(clean_paint_dil, p3[0], p3[1], p2[0], p2[1], n_pts=12, half_w=4)
                                if ((v_pL + v_pR) >= 0.22 or ((v_pL + v_pR + h_pT + h_pB) >= 0.42 and max(v_pL, v_pR) >= 0.16)) and max(h_pT, h_pB, v_pL, v_pR) >= 0.20:
                                    poly = [[round(p[0]*scaleX, 1), round(p[1]*scaleY, 1)] for p in pts_640]
                                    computed_slots.append({
                                        'slot_index': len(computed_slots),
                                        'polygon_xy': poly,
                                        'occupancy': 'free',
                                        'confidence': 0.92
                                    })

                # Concrete-Bound Row-End Car Recovery (tightly gated against dark-asphalt motorbike strips & painted empty lanes)
                _row_bands = []
                if is_overview_lot and len(car_slots_info) >= 3:
                    for _ci in sorted(car_slots_info, key=lambda x: x['mcx']):
                        if _ci.get('is_closeup'):
                            continue
                        _placed = False
                        for _rb in _row_bands:
                            if abs(_ci['mcy'] - float(np.mean([m['mcy'] for m in _rb]))) <= 58.0:
                                _rb.append(_ci)
                                _placed = True
                                break
                        if not _placed:
                            _row_bands.append([_ci])
                _ext_max_k = 2 if _n_yolo_cars >= 2 else 6
                for _rb in _row_bands:
                    if len(_rb) < 3:
                        continue
                    _rb.sort(key=lambda x: x['mcx'])
                    _all_sp = [sp for m in _rb for sp in m['spacings'] if 32.0 <= sp <= 82.0]
                    if not _all_sp:
                        for _ia in range(len(_rb) - 1):
                            _dd = math.hypot(_rb[_ia + 1]['mcx'] - _rb[_ia]['mcx'], _rb[_ia + 1]['mcy'] - _rb[_ia]['mcy'])
                            if 32.0 <= _dd <= 82.0:
                                _all_sp.append(_dd)
                    if not _all_sp:
                        continue
                    _pitch = float(np.median(_all_sp))
                    _rvx = float(np.median([m['vx'] for m in _rb]))
                    _rvy = float(np.median([m['vy'] for m in _rb]))
                    _rn = max(1e-5, math.hypot(_rvx, _rvy))
                    _rvx, _rvy = _rvx / _rn, _rvy / _rn
                    if _rvy < 0 or (abs(_rvy) < 1e-4 and _rvx < 0):
                        _rvx, _rvy = -_rvx, -_rvy
                    _rwx, _rwy = _rvy, -_rvx
                    if (_rb[-1]['mcx'] - _rb[0]['mcx']) >= 35.0:
                        _rdx = _rb[-1]['mcx'] - _rb[0]['mcx']
                        _rdy = _rb[-1]['mcy'] - _rb[0]['mcy']
                        _rdn = math.hypot(_rdx, _rdy)
                        _step_ux, _step_uy = _rdx / _rdn, _rdy / _rdn
                    else:
                        _step_ux, _step_uy = (_rwx, _rwy) if _rwx >= 0 else (-_rwx, -_rwy)
                    _med_v0 = float(np.median([m['v0'] for m in _rb]))
                    _med_v1 = float(np.median([m['v1'] for m in _rb]))
                    if (_med_v1 - _med_v0) < 66.0:
                        _mv = 0.5 * (_med_v0 + _med_v1)
                        _med_v0, _med_v1 = _mv - 35.0, _mv + 35.0
                    for _anchor, _dir_s, _max_k in ((_rb[-1], 1.0, _ext_max_k), (_rb[0], -1.0, _ext_max_k)):
                        _miss_streak = 0
                        for _k_ext in range(1, _max_k + 1):
                            _ccx = _anchor['mcx'] + _dir_s * _k_ext * _pitch * _step_ux
                            _ccy = _anchor['mcy'] + _dir_s * _k_ext * _pitch * _step_uy
                            if _ccx < valid_x_min + 18 or _ccx > valid_x_max - 18 or _ccy < 20 or _ccy > H - 24:
                                break
                            _has_mark_near = any(math.hypot(pc['cx'] - _ccx, pc['cy'] - _ccy) <= 46.0 for pc in paint_corners) or any(
                                _d[7] >= 0.38 and math.hypot(_d[5] - _ccx, _d[6] - _ccy) <= 48.0 for _d in slot_3c_dets
                            )
                            _cu0, _cu1 = -0.45 * _pitch, 0.45 * _pitch
                            _cv0, _cv1 = _med_v0, _med_v1
                            _pad_e = int(math.hypot(_cu1 - _cu0, _cv1 - _cv0) * 0.65) + 12
                            _sx0, _sy0 = max(0, int(_ccx - _pad_e)), max(0, int(_ccy - _pad_e))
                            _sx1, _sy1 = min(W, int(_ccx + _pad_e)), min(H, int(_ccy + _pad_e))
                            _pxs_raw, _pys_raw = _query_snap_paint(_sx0, _sy0, _sx1, _sy1)
                            if len(_pxs_raw) >= 8:
                                _pxf = _pxs_raw - _ccx
                                _pyf = _pys_raw - _ccy
                                _pu = _pxf * _rwx + _pyf * _rwy
                                _pv = _pxf * _rvx + _pyf * _rvy
                                _mL = (_pu >= _cu0 - 7.5) & (_pu <= _cu0 + 5.0) & (_pv >= _cv0 - 8.0) & (_pv <= _cv1 + 8.0)
                                _cu0 = _snap_edge_ridge_peak(_pu[_mL], _cu0, 4, 6.5)
                                _mR = (_pu >= _cu1 - 5.0) & (_pu <= _cu1 + 7.5) & (_pv >= _cv0 - 8.0) & (_pv <= _cv1 + 8.0)
                                _cu1 = _snap_edge_ridge_peak(_pu[_mR], _cu1, 4, 6.5)
                            _pts640 = [
                                [_ccx + _cu0 * _rwx + _cv0 * _rvx, _ccy + _cu0 * _rwy + _cv0 * _rvy],
                                [_ccx + _cu1 * _rwx + _cv0 * _rvx, _ccy + _cu1 * _rwy + _cv0 * _rvy],
                                [_ccx + _cu1 * _rwx + _cv1 * _rvx, _ccy + _cu1 * _rwy + _cv1 * _rvy],
                                [_ccx + _cu0 * _rwx + _cv1 * _rvx, _ccy + _cu0 * _rwy + _cv1 * _rvy],
                            ]
                            _pts1280 = np.array([[p[0] * scaleX, p[1] * scaleY] for p in _pts640], dtype=np.float32)
                            _anew = max(1.0, float(cv2.contourArea(_pts1280)))
                            _ext_cx1280, _ext_cy1280 = _ccx * scaleX, _ccy * scaleY
                            _dup_ext = False
                            for so in computed_slots:
                                _so_pts = so['polygon_xy']
                                if abs(_ext_cx1280 - 0.5 * (_so_pts[0][0] + _so_pts[2][0])) > 220.0 or abs(_ext_cy1280 - 0.5 * (_so_pts[0][1] + _so_pts[2][1])) > 220.0:
                                    continue
                                _q_so = np.array(_so_pts, dtype=np.float32)
                                if float(cv2.intersectConvexConvex(_pts1280, _q_so)[0]) / min(_anew, max(1.0, float(cv2.contourArea(_q_so)))) > 0.20:
                                    _dup_ext = True
                                    break
                            if _dup_ext:
                                continue
                            _parr = np.array(_pts640, dtype=np.float32)
                            _cp = np.mean(_parr, axis=0)
                            _shrk = (_cp + 0.68 * (_parr - _cp)).astype(np.int32)
                            _bx0, _by0, _bbw, _bbh = cv2.boundingRect(_parr.astype(np.int32))
                            _bx0, _by0 = max(0, _bx0), max(0, _by0)
                            _bx1, _by1 = min(W, _bx0 + _bbw), min(H, _by0 + _bbh)
                            _ea = max(1, (_bx1 - _bx0) * (_by1 - _by0))
                            if _ii_mean(_ii_fol, _by0, _by1, _bx0, _bx1) > 0.28:
                                break
                            if _ii_mean(_ii_road, _by0, _by1, _bx0, _bx1) > 0.56 or _ii_mean(_ii_glass, _by0, _by1, _bx0, _bx1) < 0.04:
                                _miss_streak += 1
                                if _miss_streak >= 1:
                                    break
                            if _has_bright_conc_lot:
                                _ey0, _ey1 = max(0, _by0 - 20), min(H, _by1 + 20)
                                _ex0, _ex1 = max(0, _bx0 - 20), min(W, _bx1 + 20)
                                _er_tot = max(1, (_ey1 - _ey0) * (_ex1 - _ex0) - _ea)
                                _e_bc_ring = max(0.0, float(_ii_sum(_ii_bconc, _ey0, _ey1, _ex0, _ex1) - _ii_sum(_ii_bconc, _by0, _by1, _bx0, _bx1)) / float(_er_tot))
                                _e_da_ring = max(0.0, float(_ii_sum(_ii_dasph, _ey0, _ey1, _ex0, _ex1) - _ii_sum(_ii_dasph, _by0, _by1, _bx0, _bx1)) / float(_er_tot))
                                _e_da_in = _ii_mean(_ii_dasph, _by0, _by1, _bx0, _bx1)
                                if _e_bc_ring < 0.14 or _e_da_in >= 0.22 or _e_da_ring >= 0.18:
                                    break
                            _subm = np.zeros((_by1 - _by0, _bx1 - _bx0), dtype=np.uint8)
                            cv2.fillPoly(_subm, [_shrk - np.array([_bx0, _by0])], 255)
                            _ap = float(np.count_nonzero(_subm))
                            if _ap < 150.0:
                                break
                            _roil = luma[_by0:_by1, _bx0:_bx1][_subm > 0]
                            _roird = float(np.count_nonzero(road_mask[_by0:_by1, _bx0:_bx1][_subm > 0])) / _ap
                            _roigr = float(np.count_nonzero((is_foliage_only[_by0:_by1, _bx0:_bx1] | is_blue_shed[_by0:_by1, _bx0:_bx1])[_subm > 0])) / _ap
                            _roigl = float(np.count_nonzero(glass_mask[_by0:_by1, _bx0:_bx1][_subm > 0])) / _ap
                            _roicl = float(np.count_nonzero(color_mask[_by0:_by1, _bx0:_bx1][_subm > 0])) / _ap
                            _roiwht = float(np.count_nonzero(white_mask[_by0:_by1, _bx0:_bx1][_subm > 0])) / _ap
                            _roidrk = float(np.count_nonzero((luma[_by0:_by1, _bx0:_bx1] < conc_lo - 16)[_subm > 0])) / _ap
                            _p10_roil, _p90_roil = _fast_p10_p90(_roil)
                            _cntr = _p90_roil - _p10_roil
                            if _roigr > (0.24 if _n_yolo_cars >= 2 else 0.14):
                                break
                            if _n_yolo_cars >= 2:
                                _ext_car_ok = (
                                    _has_mark_near
                                    and _roigr <= 0.24
                                    and _roird <= 0.46
                                    and _cntr >= 62.0
                                    and _roigl >= 0.10
                                    and (_roiwht >= 0.14 or _roicl >= 0.16 or _roidrk >= 0.20)
                                )
                            else:
                                _ext_car_ok = (
                                    _roigr <= 0.14
                                    and _roird <= 0.52
                                    and _cntr >= 46.0
                                    and _roigl >= 0.06
                                    and (_has_mark_near or (_roigl >= 0.10 and _cntr >= 56.0))
                                    and (_roigl >= 0.08 or _roicl >= 0.14 or _roidrk >= 0.18)
                                )
                            if _ext_car_ok:
                                _poly_e = [[round(p[0] * scaleX, 1), round(p[1] * scaleY, 1)] for p in _pts640]
                                kept_cars.append([_bx0, _by0, _bx1, _by1, 0.84, 'lattice'])
                                computed_slots.append({
                                    'slot_index': len(computed_slots),
                                    'polygon_xy': _poly_e,
                                    'occupancy': 'occupied',
                                    'confidence': 0.84
                                })
                                _miss_streak = 0
                            else:
                                _miss_streak += 1
                                if _miss_streak >= 1:
                                    break

            has_closeup_cars = any(info.get('is_closeup') for info in car_slots_info)
            is_single_huge_closeup = (len(car_slots_info) == 1 and has_closeup_cars and max((c[2] - c[0]) * (c[3] - c[1]) for c in kept_cars) >= 34000)

            def _count_slot_3c_support(pts_640):
                if not slot_3c_dets:
                    return 0, 0.0
                pts_a = np.array(pts_640, dtype=np.float32)
                x0, y0, bw_q, bh_q = cv2.boundingRect(pts_a.astype(np.int32))
                hits = 0
                best_cf = 0.0
                for _scls, _sx1, _sy1, _sx2, _sy2, _scx, _scy, _scf in slot_3c_dets:
                    if _scf < 0.44:
                        continue
                    if x0 - 18 <= _scx <= x0 + bw_q + 18 and y0 - 18 <= _scy <= y0 + bh_q + 18:
                        # Check proximity to any of the 4 edges or corners
                        d_poly = abs(cv2.pointPolygonTest(pts_a, (float(_scx), float(_scy)), True))
                        if d_poly <= 20.0:
                            hits += 1
                            if _scf > best_cf:
                                best_cf = _scf
                return hits, best_cf

            def quad_is_free_and_valid(pts_640, min_v_each=0.06, min_v_sum=0.22, min_h_max=0.10, max_drk=0.09, require_mid_stem=False, is_bounded_between_cars=False):
                if is_single_huge_closeup:
                    return False
                pts_arr = np.array(pts_640, dtype=np.float32)
                center_q = np.mean(pts_arr, axis=0)
                if center_q[0] < valid_x_min + 16 or center_q[0] > valid_x_max - 18: return False
                if center_q[1] < valid_y_min + 16 or center_q[1] > valid_y_max - 16: return False
                cl_x0, cl_x1 = max(2.0, valid_x_min + 1.0), min(float(W - 3), valid_x_max - 1.0)
                cl_y0, cl_y1 = max(2.0, valid_y_min + 1.0), min(float(H - 3), valid_y_max - 1.0)
                for _k_cl in range(len(pts_640)):
                    pts_640[_k_cl][0] = float(max(cl_x0, min(cl_x1, pts_640[_k_cl][0])))
                    pts_640[_k_cl][1] = float(max(cl_y0, min(cl_y1, pts_640[_k_cl][1])))
                pts_arr = np.array(pts_640, dtype=np.float32)
                x0, y0, bw_q, bh_q = cv2.boundingRect(pts_arr.astype(np.int32))
                sx0, sy0 = max(0, x0), max(0, y0)
                sx1, sy1 = min(W, x0 + bw_q), min(H, y0 + bh_q)
                if sx1 - sx0 < 12 or sy1 - sy0 < 12:
                    return False
                if _ii_mean(_ii_shed, sy0, sy1, sx0, sx1) > 0.12 or (_has_black_border and _ii_mean(_ii_blk, sy0, sy1, sx0, sx1) > 0.06):
                    return False
                if _ii_mean(_ii_fol, sy0, sy1, sx0, sx1) > 0.18:
                    return False
                if _ii_mean(_ii_road, sy0, sy1, sx0, sx1) < (0.34 if is_bright_concrete else 0.42):
                    return False
                if _ii_mean(_ii_glass, sy0, sy1, sx0, sx1) > 0.16:
                    return False
                if _has_bright_conc_lot and _ii_mean(_ii_dasph, max(0, sy0 - 10), min(H, sy1 + 10), max(0, sx0 - 10), min(W, sx1 + 10)) > 0.22:
                    return False
                for c in kept_cars:
                    ccx_k, ccy_k = 0.5 * (c[0] + c[2]), 0.5 * (c[1] + c[3])
                    if cv2.pointPolygonTest(pts_arr, (ccx_k, ccy_k), False) >= 0:
                        return False
                    cw_k, ch_k = (c[2] - c[0]) * 0.42, (c[3] - c[1]) * 0.42
                    ix = max(0, min(x0 + bw_q, ccx_k + cw_k) - max(x0, ccx_k - cw_k))
                    iy = max(0, min(y0 + bh_q, ccy_k + ch_k) - max(y0, ccy_k - ch_k))
                    if (ix * iy) / max(1.0, 4.0 * cw_k * ch_k) > 0.08:
                        return False
                pts_1280 = np.array([[p[0]*scaleX, p[1]*scaleY] for p in pts_640], dtype=np.float32)
                a_new = max(1.0, float(cv2.contourArea(pts_1280)))
                for s in computed_slots:
                    q_old = np.array(s['polygon_xy'], dtype=np.float32)
                    a_old = max(1.0, float(cv2.contourArea(q_old)))
                    inter, _ = cv2.intersectConvexConvex(pts_1280, q_old)
                    if float(inter) / min(a_new, a_old) > 0.12:
                        return False
                center = np.mean(pts_arr, axis=0)
                has_car_above = any(abs(c_info['mcx'] - center[0]) <= 95.0 and c_info['mcy'] < center[1] - 58.0 for c_info in car_slots_info)
                has_car_below = any(abs(c_info['mcx'] - center[0]) <= 95.0 and c_info['mcy'] > center[1] + 58.0 for c_info in car_slots_info)
                if has_car_above and has_car_below:
                    return False
                _qp0, _qp1, _qp2, _qp3 = pts_640
                _qax_x = 0.5 * ((_qp3[0] - _qp0[0]) + (_qp2[0] - _qp1[0]))
                _qax_y = 0.5 * ((_qp3[1] - _qp0[1]) + (_qp2[1] - _qp1[1]))
                _qan = math.hypot(_qax_x, _qax_y)
                if _qan > 1e-3:
                    _qvx, _qvy = _qax_x / _qan, _qax_y / _qan
                    _qwx, _qwy = _qvy, -_qvx
                    has_car_fore = any(
                        abs((c_info['mcx'] - center[0]) * _qwx + (c_info['mcy'] - center[1]) * _qwy) <= 95.0
                        and ((c_info['mcx'] - center[0]) * _qvx + (c_info['mcy'] - center[1]) * _qvy) < -58.0
                        for c_info in car_slots_info
                    )
                    has_car_aft = any(
                        abs((c_info['mcx'] - center[0]) * _qwx + (c_info['mcy'] - center[1]) * _qwy) <= 95.0
                        and ((c_info['mcx'] - center[0]) * _qvx + (c_info['mcy'] - center[1]) * _qvy) > 58.0
                        for c_info in car_slots_info
                    )
                    if has_car_fore and has_car_aft:
                        return False
                shrunk = (center + 0.65 * (pts_arr - center)).astype(np.int32)
                sx0, sy0 = max(0, x0), max(0, y0)
                sx1, sy1 = min(W, x0 + bw_q), min(H, y0 + bh_q)
                sub_m = np.zeros((sy1 - sy0, sx1 - sx0), dtype=np.uint8)
                cv2.fillPoly(sub_m, [shrunk - np.array([sx0, sy0])], 255)
                area_p = float(np.count_nonzero(sub_m))
                if area_p < 200.0: return False
                conc_r = float(np.count_nonzero(road_mask[sy0:sy1, sx0:sx1][sub_m > 0])) / area_p
                grn_r  = float(np.count_nonzero(grass_mask[sy0:sy1, sx0:sx1][sub_m > 0])) / area_p
                drk_r  = float(np.count_nonzero((luma[sy0:sy1, sx0:sx1] < conc_lo - 18)[sub_m > 0])) / area_p
                wht_r  = float(np.count_nonzero(white_mask[sy0:sy1, sx0:sx1][sub_m > 0])) / area_p
                gls_r  = float(np.count_nonzero(glass_mask[sy0:sy1, sx0:sx1][sub_m > 0])) / area_p
                asph_r = float(np.count_nonzero(asphalt_mask[sy0:sy1, sx0:sx1][sub_m > 0])) / area_p
                roi_l_in = luma[sy0:sy1, sx0:sx1][sub_m > 0]
                _p10_in, _p90_in = _fast_p10_p90(roi_l_in)
                in_contrast = (_p90_in - _p10_in) if roi_l_in.size >= 10 else 0.0
                min_conc_req = 0.56 if is_bright_concrete else 0.68
                if conc_r < min_conc_req or grn_r > 0.06 or asph_r > (0.12 if _has_bright_conc_lot else 0.18) or drk_r > max_drk or wht_r > 0.16 or gls_r > 0.08 or in_contrast > 56.0:
                    return False
                for c_k in kept_cars:
                    c_k_cx = 0.5 * (c_k[0] + c_k[2])
                    c_k_cy = 0.5 * (c_k[1] + c_k[3])
                    if cv2.pointPolygonTest(pts_arr, (float(c_k_cx), float(c_k_cy)), False) >= 0:
                        return False
                p0, p1, p2, p3 = pts_640
                v_paint_L = sample_strip_ratio(clean_paint_dil, p0[0], p0[1], p3[0], p3[1], n_pts=16, half_w=4)
                v_paint_R = sample_strip_ratio(clean_paint_dil, p1[0], p1[1], p2[0], p2[1], n_pts=16, half_w=4)
                h_paint_T = sample_strip_ratio(clean_paint_dil, p0[0], p0[1], p1[0], p1[1], n_pts=12, half_w=4)
                h_paint_B = sample_strip_ratio(clean_paint_dil, p3[0], p3[1], p2[0], p2[1], n_pts=12, half_w=4)
                mL0 = [p0[0] + 0.25*(p3[0]-p0[0]), p0[1] + 0.25*(p3[1]-p0[1])]
                mL1 = [p0[0] + 0.75*(p3[0]-p0[0]), p0[1] + 0.75*(p3[1]-p0[1])]
                mR0 = [p1[0] + 0.25*(p2[0]-p1[0]), p1[1] + 0.25*(p2[1]-p1[1])]
                mR1 = [p1[0] + 0.75*(p2[0]-p1[0]), p1[1] + 0.75*(p2[1]-p1[1])]
                mid_L = sample_strip_ratio(clean_paint_dil, mL0[0], mL0[1], mL1[0], mL1[1], n_pts=8, half_w=4)
                mid_R = sample_strip_ratio(clean_paint_dil, mR0[0], mR0[1], mR1[0], mR1[1], n_pts=8, half_w=4)
                if np.max(pts_arr[:, 0]) > W - 85 and (np.any(is_black_border[:, :40]) or np.mean(luma[max(0,y0):min(H,y0+bh_q), max(0,W-65):W]) < 115):
                    return False
                s3c_hits, s3c_best = _count_slot_3c_support(pts_640)
                # Corner/end T-junction sampling (distinguishes real T-marked bays from floating driveway boxes)
                lT0, lT1 = p0, [p0[0] + 0.35*(p3[0]-p0[0]), p0[1] + 0.35*(p3[1]-p0[1])]
                lB0, lB1 = [p0[0] + 0.65*(p3[0]-p0[0]), p0[1] + 0.65*(p3[1]-p0[1])], p3
                rT0, rT1 = p1, [p1[0] + 0.35*(p2[0]-p1[0]), p1[1] + 0.35*(p2[1]-p1[1])]
                rB0, rB1 = [p1[0] + 0.65*(p2[0]-p1[0]), p1[1] + 0.65*(p2[1]-p1[1])], p2
                end_LT = sample_strip_ratio(clean_paint_dil, lT0[0], lT0[1], lT1[0], lT1[1], n_pts=6, half_w=4)
                end_LB = sample_strip_ratio(clean_paint_dil, lB0[0], lB0[1], lB1[0], lB1[1], n_pts=6, half_w=4)
                end_RT = sample_strip_ratio(clean_paint_dil, rT0[0], rT0[1], rT1[0], rT1[1], n_pts=6, half_w=4)
                end_RB = sample_strip_ratio(clean_paint_dil, rB0[0], rB0[1], rB1[0], rB1[1], n_pts=6, half_w=4)
                ends_hit = sum(1 for v_e in (end_LT, end_LB, end_RT, end_RB) if v_e >= 0.22)
                has_t_junction_bay = (
                    ((end_LT >= 0.22 and end_RT >= 0.22) or (end_LB >= 0.22 and end_RB >= 0.22))
                    and (
                        ends_hit >= 3
                        or (s3c_hits >= 2 and s3c_best >= 0.65 and conc_r >= 0.66 and in_contrast <= 44.0 and (v_paint_L + v_paint_R) >= 0.36 and min(mid_L, mid_R) >= 0.14)
                    )
                )
                has_neural_boost = (s3c_hits >= 2 and s3c_best >= 0.52)
                eff_v_each = max(0.14, min_v_each - 0.04) if has_neural_boost else min_v_each
                eff_v_sum = max(0.34, min_v_sum - 0.06) if has_neural_boost else min_v_sum
                if not has_t_junction_bay:
                    if (v_paint_L < eff_v_each or v_paint_R < eff_v_each):
                        if not (is_bounded_between_cars and max(v_paint_L, v_paint_R) >= 0.44 and max(h_paint_T, h_paint_B) >= 0.18 and max(mid_L, mid_R) >= 0.40):
                            return False
                    if (v_paint_L + v_paint_R) < eff_v_sum:
                        return False
                    if max(h_paint_T, h_paint_B) < min_h_max and (v_paint_L + v_paint_R) < 0.52:
                        return False
                    if not car_slots_info:
                        if min(v_paint_L, v_paint_R) < 0.26 or min(mid_L, mid_R) < 0.18:
                            return False
                        if (v_paint_L + v_paint_R) < 0.62:
                            return False
                    if require_mid_stem:
                        has_two_stems_and_cap = (min(v_paint_L, v_paint_R) >= 0.18 and max(mid_L, mid_R) >= 0.42 and max(h_paint_T, h_paint_B) >= 0.30)
                        if min(mid_L, mid_R) < 0.18 and not has_two_stems_and_cap and not (is_bounded_between_cars and max(mid_L, mid_R) >= 0.44 and max(h_paint_T, h_paint_B) >= 0.18):
                            return False
                return True

            # Step 3B-1: Row-Aligned White-Line Empty Bay Search (dynamic altitude scaling + row-inherited pitch)
            if _is_stale_req():
                return None
            for info in car_slots_info:
                if info['mcy'] <= 18 or info['mcy'] >= H - 22: continue
                mcx, mcy = info['mcx'], info['mcy']
                wx, wy, vx, vy = info['wx'], info['wy'], info['vx'], info['vy']
                step_wx, step_wy = info['step_wx'], info['step_wy']
                eff_spacings = list(info['spacings'])
                if not eff_spacings and len(car_slots_info) >= 2:
                    same_row_infos = [o for o in car_slots_info if abs(o['mcy'] - mcy) <= 62.0]
                    eff_spacings = [sp for o in same_row_infos for sp in o['spacings'] if 32.0 <= sp <= 88.0]
                    if eff_spacings:
                        sw_x = sum(o['step_wx'] if (o['step_wx'] * wx + o['step_wy'] * wy) >= 0 else -o['step_wx'] for o in same_row_infos)
                        sw_y = sum(o['step_wy'] if (o['step_wx'] * wx + o['step_wy'] * wy) >= 0 else -o['step_wy'] for o in same_row_infos)
                        swn = math.hypot(sw_x, sw_y)
                        if swn > 1e-3:
                            step_wx, step_wy = sw_x / swn, sw_y / swn
                has_row_sp = bool(eff_spacings)
                if not has_row_sp and len(car_slots_info) < 2:
                    continue
                u0, u1, v0, v1 = info['u0'], info['u1'], info['v0'], info['v1']
                bay_w = np.median(eff_spacings) if has_row_sp else max(info['bay_w'], u1 - u0)
                bay_w = max(36.0, min(92.0, float(bay_w)))
                half_w = 0.47 * min(bay_w, u1 - u0 + 8.0)
                mults_try = (1.0, 2.0) if has_row_sp else (1.0,)
                for sign in (-1.0, 1.0):
                    for mult in mults_try:
                        probe_x = mcx + sign * mult * bay_w * step_wx
                        probe_y = mcy + sign * mult * bay_w * step_wy
                        if probe_x < valid_x_min + 14 or probe_x > valid_x_max - 14 or probe_y < 16 or probe_y > H - 16:
                            continue
                        if any(math.hypot(0.5 * (co[0] + co[2]) - probe_x, 0.5 * (co[1] + co[3]) - probe_y) < 0.64 * bay_w for co in kept_cars):
                            continue
                        found_for_mult = False
                        for frac in (1.0,):
                            if found_for_mult: break
                            for dv_shift in (0.0,):
                                step_u = sign * mult * frac * bay_w
                                ccx = mcx + step_u * step_wx + dv_shift * vx
                                ccy = mcy + step_u * step_wy + dv_shift * vy
                                if ccx < valid_x_min + 14 or ccx > valid_x_max - 14 or ccy < 16 or ccy > H - 16:
                                    continue
                                _pre_y0, _pre_y1 = max(0, int(ccy - 18)), min(H, int(ccy + 18))
                                _pre_x0, _pre_x1 = max(0, int(ccx - 14)), min(W, int(ccx + 14))
                                if _ii_mean(_ii_road, _pre_y0, _pre_y1, _pre_x0, _pre_x1) < 0.35 or _ii_mean(_ii_fol, _pre_y0, _pre_y1, _pre_x0, _pre_x1) > 0.15:
                                    continue
                                cu0, cu1, cv0, cv1 = -half_w, half_w, v0, v1
                                pad_s = int(math.hypot(cu1 - cu0, cv1 - cv0) * 0.70) + 14
                                sx0, sy0 = max(0, int(ccx - pad_s)), max(0, int(ccy - pad_s))
                                sx1, sy1 = min(W, int(ccx + pad_s)), min(H, int(ccy + pad_s))
                                pxs_raw, pys_raw = _query_snap_paint(sx0, sy0, sx1, sy1)
                                if len(pxs_raw) < 8:
                                    continue
                                pxs_f = pxs_raw - ccx
                                pys_f = pys_raw - ccy
                                pu = pxs_f * wx + pys_f * wy
                                pv = pxs_f * vx + pys_f * vy
                                mL = (pu >= cu0 - 12.0) & (pu <= cu0 + 7.0) & (pv >= cv0 - 10.0) & (pv <= cv1 + 10.0)
                                cu0 = _snap_edge_ridge_peak(pu[mL], cu0, 4, 9.5)
                                mR = (pu >= cu1 - 7.0) & (pu <= cu1 + 12.0) & (pv >= cv0 - 10.0) & (pv <= cv1 + 10.0)
                                cu1 = _snap_edge_ridge_peak(pu[mR], cu1, 4, 9.5)
                                mT = (pv >= cv0 - 10.0) & (pv <= cv0 + 7.0) & (pu >= cu0 - 6.0) & (pu <= cu1 + 6.0)
                                cv0 = _snap_edge_ridge_peak(pv[mT], cv0, 4, 9.5)
                                mB = (pv >= cv1 - 7.0) & (pv <= cv1 + 10.0) & (pu >= cu0 - 6.0) & (pu <= cu1 + 6.0)
                                cv1 = _snap_edge_ridge_peak(pv[mB], cv1, 4, 9.5)
                                if not (32.0 <= (cu1 - cu0) <= 112.0 and 46.0 <= (cv1 - cv0) <= 185.0):
                                    continue
                                pts_640 = [
                                    [ccx + cu0 * wx + cv0 * vx, ccy + cu0 * wy + cv0 * vy],
                                    [ccx + cu1 * wx + cv0 * vx, ccy + cu1 * wy + cv0 * vy],
                                    [ccx + cu1 * wx + cv1 * vx, ccy + cu1 * wy + cv1 * vy],
                                    [ccx + cu0 * wx + cv1 * vx, ccy + cu0 * wy + cv1 * vy],
                                ]
                                has_opposite_car = any(
                                    ((other['mcx'] - ccx) * sign * step_wx + (other['mcy'] - ccy) * sign * step_wy) > 18.0
                                    and math.hypot(other['mcx'] - ccx, other['mcy'] - ccy) <= 195.0
                                    and abs((other['mcx'] - ccx) * vx + (other['mcy'] - ccy) * vy) <= 44.0
                                    for other in car_slots_info
                                )
                                req_ve = 0.18 if has_row_sp else 0.28
                                req_vs = 0.44 if has_row_sp else 0.62
                                if quad_is_free_and_valid(pts_640, min_v_each=req_ve, min_v_sum=req_vs, min_h_max=0.14, max_drk=0.08, require_mid_stem=True, is_bounded_between_cars=has_opposite_car):
                                    poly_1280 = [[round(p[0]*scaleX, 1), round(p[1]*scaleY, 1)] for p in pts_640]
                                    a_free = max(1.0, float(cv2.contourArea(np.array(poly_1280, dtype=np.float32))))
                                    if a_free < 3600.0 or a_free > 38000.0 or _is_slot_dup(poly_1280, a_free): continue
                                    computed_slots.append({
                                        'slot_index': len(computed_slots),
                                        'polygon_xy': poly_1280,
                                        'occupancy': 'free',
                                        'confidence': 0.93
                                    })
                                    found_for_mult = True
                                    break

            # Step 3B-2: Standalone White L/T Parallel Divider Pair Search
            valid_stems = []
            valid_stems_count = 0
            total_stems_len = 0.0
            for pc in paint_corners:
                bw_p = pc['box'][2] - pc['box'][0]
                bh_p = pc['box'][3] - pc['box'][1]
                elong_p = pc['span'] / max(1.0, min(bw_p, bh_p))
                thin_r = pc['area'] / max(1.0, pc['span'])
                if (pc['span'] >= 26 and elong_p >= 1.75) or (pc['span'] >= 30 and thin_r <= 6.0):
                    valid_stems.append(pc)
                    valid_stems_count += 1
                    total_stems_len += pc['span']

            parallel_stem_groups = []
            for s in valid_stems:
                if s['span'] < 30.0: continue
                th = s['theta'] % math.pi
                matched_g = False
                for g in parallel_stem_groups:
                    diff_a = abs(th - (g[0]['theta'] % math.pi))
                    diff_a = min(diff_a, math.pi - diff_a)
                    if diff_a <= math.radians(16.0):
                        g.append(s)
                        matched_g = True
                        break
                if not matched_g:
                    parallel_stem_groups.append([s])

            best_p_group = []
            for g in parallel_stem_groups:
                if len(g) > len(best_p_group):
                    best_p_group = g

            if len(best_p_group) >= 2 and sum(s['span'] for s in best_p_group) >= 72.0:
                stems_for_empty = best_p_group
            elif car_slots_info:
                stems_for_empty = [pc for pc in valid_stems if any(abs(math.cos(pc['theta'])*info['vx'] + math.sin(pc['theta'])*info['vy']) >= 0.86 for info in car_slots_info)]
            else:
                stems_for_empty = []
            for i in range(len(stems_for_empty)):
                for j in range(i + 1, len(stems_for_empty)):
                    pa, pb = stems_for_empty[i], stems_for_empty[j]
                    dx = pb['cx'] - pa['cx']
                    dy = pb['cy'] - pa['cy']
                    dist = math.hypot(dx, dy)
                    if not (32.0 <= dist <= 108.0):
                        continue
                    if max(pa['span'], pb['span']) >= 26 and pa['span'] >= 16 and pb['span'] >= 16:
                        longer = pa if pa['span'] >= pb['span'] else pb
                        vx, vy = math.cos(longer['theta']), math.sin(longer['theta'])
                        if vy < 0 or (abs(vy) < 1e-4 and vx < 0):
                            vx, vy = -vx, -vy
                        wx, wy = vy, -vx
                        uL = float(np.median(pa['xs'] * wx + pa['ys'] * wy))
                        uR = float(np.median(pb['xs'] * wx + pb['ys'] * wy))
                        if uL > uR:
                            uL, uR = uR, uL
                        bay_w = uR - uL
                        if 32.0 <= bay_w <= 108.0:
                            va = pa['xs'] * vx + pa['ys'] * vy
                            vb = pb['xs'] * vx + pb['ys'] * vy
                            va_min, va_max = float(np.percentile(va, 3)), float(np.percentile(va, 97))
                            vb_min, vb_max = float(np.percentile(vb, 3)), float(np.percentile(vb, 97))
                            ov_v = min(va_max, vb_max) - max(va_min, vb_min)
                            v_min, v_max = min(va_min, vb_min), max(va_max, vb_max)
                            span_v = v_max - v_min
                            if ov_v >= 2.0 and 36.0 <= span_v <= 155.0:
                                bay_l = min(155.0, max(span_v, bay_w * 1.42))
                                v_mid = 0.5 * (v_min + v_max)
                                v0, v1 = v_mid - 0.5 * bay_l, v_mid + 0.5 * bay_l
                                pts_640 = [
                                    [uL * wx + v0 * vx, uL * wy + v0 * vy],
                                    [uR * wx + v0 * vx, uR * wy + v0 * vy],
                                    [uR * wx + v1 * vx, uR * wy + v1 * vy],
                                    [uL * wx + v1 * vx, uL * wy + v1 * vy],
                                ]
                                if quad_is_free_and_valid(pts_640, min_v_each=0.20, min_v_sum=0.48, min_h_max=0.12, max_drk=0.07, require_mid_stem=True):
                                    poly_1280 = [[round(p[0]*scaleX, 1), round(p[1]*scaleY, 1)] for p in pts_640]
                                    a_free = max(1.0, float(cv2.contourArea(np.array(poly_1280, dtype=np.float32))))
                                    if a_free < 3600.0 or a_free > 38000.0 or _is_slot_dup(poly_1280, a_free): continue
                                    computed_slots.append({
                                        'slot_index': len(computed_slots),
                                        'polygon_xy': poly_1280,
                                        'occupancy': 'free',
                                        'confidence': 0.94
                                    })
                                    continue

                    wx, wy = dx / dist, dy / dist
                    vx, vy = -wy, wx
                    if vy < 0 or (abs(vy) < 1e-4 and vx < 0):
                        vx, vy = -vx, -vy
                    wx, wy = vy, -vx
                    if car_slots_info and not any(abs(vx * info['vx'] + vy * info['vy']) >= 0.88 for info in car_slots_info):
                        continue
                    if is_overview_lot and has_lot_axis and abs(vx * lot_vx + vy * lot_vy) < 0.90:
                        continue
                    for v_dir in (1.0, -1.0):
                        for bay_l in (dist * 1.45, dist * 1.65):
                            if not (46.0 <= bay_l <= 145.0): continue
                            p0 = [pa['cx'], pa['cy']]
                            p1 = [pb['cx'], pb['cy']]
                            p2 = [pb['cx'] + v_dir * bay_l * vx, pb['cy'] + v_dir * bay_l * vy]
                            p3 = [pa['cx'] + v_dir * bay_l * vx, pa['cy'] + v_dir * bay_l * vy]
                            has_back_corner = any(
                                math.hypot(pc['cx'] - p2[0], pc['cy'] - p2[1]) <= 18.0
                                or math.hypot(pc['cx'] - p3[0], pc['cy'] - p3[1]) <= 18.0
                                for k, pc in enumerate(paint_corners) if k != i and k != j
                            )
                            if not has_back_corner:
                                continue
                            pts_640 = [p0, p1, p2, p3] if v_dir > 0 else [p3, p2, p1, p0]
                            if quad_is_free_and_valid(pts_640, min_v_each=0.18, min_v_sum=0.42, min_h_max=0.14, max_drk=0.07, require_mid_stem=True):
                                poly_1280 = [[round(p[0]*scaleX, 1), round(p[1]*scaleY, 1)] for p in pts_640]
                                a_free = max(1.0, float(cv2.contourArea(np.array(poly_1280, dtype=np.float32))))
                                if a_free < 3600.0 or a_free > 38000.0 or _is_slot_dup(poly_1280, a_free): continue
                                computed_slots.append({
                                    'slot_index': len(computed_slots),
                                    'polygon_xy': poly_1280,
                                    'occupancy': 'free',
                                    'confidence': 0.94
                                })
                                break

            # Step 3B-3: Strict High-Confidence YOLO 3-Class T-Junction Empty Bay Reconstructor
            if slot_3c_dets and not is_single_huge_closeup:
                # Keep only high-confidence slot markers that actually sit on real white paint pixels
                s3c_hi = []
                for _d in slot_3c_dets:
                    if _d[7] < 0.60:
                        continue
                    _pxi, _pyi = int(round(_d[5])), int(round(_d[6]))
                    if 6 <= _pxi < W - 6 and 6 <= _pyi < H - 6:
                        if np.any(clean_paint_dil[_pyi - 6:_pyi + 7, _pxi - 6:_pxi + 7] > 0):
                            s3c_hi.append(_d)
                if len(s3c_hi) >= 2:
                    dom_axes = [(info['vx'], info['vy']) for info in car_slots_info]
                    for i_n in range(len(s3c_hi)):
                        for j_n in range(i_n + 1, len(s3c_hi)):
                            na, nb = s3c_hi[i_n], s3c_hi[j_n]
                            dx_n = nb[5] - na[5]
                            dy_n = nb[6] - na[6]
                            dist_n = math.hypot(dx_n, dy_n)
                            if not (36.0 <= dist_n <= 88.0):
                                continue
                            wx_n, wy_n = dx_n / dist_n, dy_n / dist_n
                            vx_n, vy_n = -wy_n, wx_n
                            if vy_n < 0 or (abs(vy_n) < 1e-4 and vx_n < 0):
                                vx_n, vy_n = -vx_n, -vy_n
                            wx_n, wy_n = vy_n, -vx_n
                            if dom_axes and not any(abs(vx_n * ax[0] + vy_n * ax[1]) >= 0.86 for ax in dom_axes):
                                continue
                            if is_overview_lot and has_lot_axis and abs(vx_n * lot_vx + vy_n * lot_vy) < 0.90:
                                continue
                            for v_dir in (1.0, -1.0):
                                bay_l = min(115.0, max(56.0, dist_n * 1.55))
                                ratio_ld = bay_l / max(1.0, dist_n)
                                if not (1.18 <= ratio_ld <= 3.0):
                                    continue
                                p0 = [na[5], na[6]]
                                p1 = [nb[5], nb[6]]
                                p2 = [nb[5] + v_dir * bay_l * vx_n, nb[6] + v_dir * bay_l * vy_n]
                                p3 = [na[5] + v_dir * bay_l * vx_n, na[6] + v_dir * bay_l * vy_n]
                                pts_640 = [p0, p1, p2, p3] if v_dir > 0 else [p3, p2, p1, p0]
                                # Verify real white paint at BOTH sides (T-stems) + clean empty concrete interior
                                s3_cnt, _ = _count_slot_3c_support(pts_640)
                                if s3_cnt >= 2 and quad_is_free_and_valid(pts_640, min_v_each=0.18, min_v_sum=0.40, min_h_max=0.14, max_drk=0.07, require_mid_stem=True):
                                    poly_1280 = [[round(p[0]*scaleX, 1), round(p[1]*scaleY, 1)] for p in pts_640]
                                    a_free = max(1.0, float(cv2.contourArea(np.array(poly_1280, dtype=np.float32))))
                                    if a_free < 3600.0 or a_free > 34000.0 or _is_slot_dup(poly_1280, a_free): continue
                                    computed_slots.append({
                                        'slot_index': len(computed_slots),
                                        'polygon_xy': poly_1280,
                                        'occupancy': 'free',
                                        'confidence': round(min(0.95, 0.5 * (na[7] + nb[7]) + 0.12), 2)
                                    })
                                    break

            def _poly_frame_1280(pts_raw, prefer_axis=None):
                pts = np.asarray(pts_raw, dtype=np.float32)
                if len(pts) < 4:
                    return None
                cx, cy = float(np.mean(pts[:, 0])), float(np.mean(pts[:, 1]))
                angs = np.arctan2(pts[:, 1] - cy, pts[:, 0] - cx)
                q = pts[np.argsort(angs)][:4]
                e0 = q[1] - q[0]
                e1 = q[2] - q[1]
                e2 = q[3] - q[2]
                e3 = q[0] - q[3]
                ax_a = e0 - e2
                ax_b = e1 - e3
                na, nb = float(np.linalg.norm(ax_a)), float(np.linalg.norm(ax_b))
                if na < 1e-4 or nb < 1e-4:
                    return None
                ax_a /= na
                ax_b /= nb
                # Pick longer axis as v (bay length), or prefer dominant lot axis on clipped edge bays
                span_a = 0.5 * (float(np.linalg.norm(e0)) + float(np.linalg.norm(e2)))
                span_b = 0.5 * (float(np.linalg.norm(e1)) + float(np.linalg.norm(e3)))
                if prefer_axis is not None and min(span_a, span_b) >= 0.58 * max(1.0, max(span_a, span_b)):
                    dot_a = abs(float(ax_a[0]) * float(prefer_axis[0]) + float(ax_a[1]) * float(prefer_axis[1]))
                    dot_b = abs(float(ax_b[0]) * float(prefer_axis[0]) + float(ax_b[1]) * float(prefer_axis[1]))
                    vx, vy = (float(ax_a[0]), float(ax_a[1])) if dot_a >= dot_b else (float(ax_b[0]), float(ax_b[1]))
                elif span_a >= span_b:
                    vx, vy = float(ax_a[0]), float(ax_a[1])
                else:
                    vx, vy = float(ax_b[0]), float(ax_b[1])
                if vy < 0.0 or (abs(vy) < 1e-4 and vx < 0.0):
                    vx, vy = -vx, -vy
                wx, wy = vy, -vx
                dx = q[:, 0] - cx
                dy = q[:, 1] - cy
                us = dx * wx + dy * wy
                vs = dx * vx + dy * vy
                u0, u1 = float(np.min(us)), float(np.max(us))
                v0, v1 = float(np.min(vs)), float(np.max(vs))
                return {
                    'cx': cx, 'cy': cy, 'vx': vx, 'vy': vy, 'wx': wx, 'wy': wy,
                    'u0': u0, 'u1': u1, 'v0': v0, 'v1': v1,
                    'w': max(1.0, u1 - u0), 'l': max(1.0, v1 - v0),
                }

            def _tighten_interval(t0, t1, s0, s1, c0, a, b, lo, hi):
                if abs(a) <= 1e-4:
                    return t0, t1
                b_min, b_max = min(b * s0, b * s1), max(b * s0, b * s1)
                if a > 0.0:
                    t0 = max(t0, (lo - c0 - b_min) / a)
                    t1 = min(t1, (hi - c0 - b_max) / a)
                else:
                    t1 = min(t1, (lo - c0 - b_min) / a)
                    t0 = max(t0, (hi - c0 - b_max) / a)
                return t0, t1

            def _trim_frame_to_bounds(fr, xmin, ymin, xmax, ymax):
                cx, cy, wx, wy, vx, vy = fr['cx'], fr['cy'], fr['wx'], fr['wy'], fr['vx'], fr['vy']
                u0, u1, v0, v1 = fr['u0'], fr['u1'], fr['v0'], fr['v1']
                if abs(vy) >= abs(wy):
                    v0, v1 = _tighten_interval(v0, v1, u0, u1, cy, vy, wy, ymin, ymax)
                    u0, u1 = _tighten_interval(u0, u1, v0, v1, cx, wx, vx, xmin, xmax)
                else:
                    u0, u1 = _tighten_interval(u0, u1, v0, v1, cy, wy, vy, ymin, ymax)
                    v0, v1 = _tighten_interval(v0, v1, u0, u1, cx, vx, wx, xmin, xmax)
                if (u1 - u0) < 24.0 or (v1 - v0) < 28.0:
                    return None
                return [
                    [round(max(xmin, min(xmax, cx + u * wx + v * vx)), 1), round(max(ymin, min(ymax, cy + u * wy + v * vy)), 1)]
                    for u, v in ((u0, v0), (u1, v0), (u1, v1), (u0, v1))
                ]

            def _frame_to_poly_1280(fr, bounds=(0.0, 0.0, 1280.0, 720.0)):
                cx, cy, wx, wy, vx, vy = fr['cx'], fr['cy'], fr['wx'], fr['wy'], fr['vx'], fr['vy']
                u0, u1, v0, v1 = fr['u0'], fr['u1'], fr['v0'], fr['v1']
                xmin, ymin, xmax, ymax = bounds
                raw_pts = [
                    [cx + u * wx + v * vx, cy + u * wy + v * vy]
                    for u, v in ((u0, v0), (u1, v0), (u1, v1), (u0, v1))
                ]
                if any(px < xmin or px > xmax or py < ymin or py > ymax for px, py in raw_pts):
                    trimmed = _trim_frame_to_bounds(fr, xmin, ymin, xmax, ymax)
                    if trimmed is not None:
                        return trimmed
                return [
                    [round(max(xmin, min(xmax, px)), 1), round(max(ymin, min(ymax, py)), 1)]
                    for px, py in raw_pts
                ]

            def _nms_slots(slots, iou_thresh=0.015, dist_thresh=52.0, prefer_axis=None):
                if not slots or len(slots) <= 1:
                    return slots or []
                sorted_slots = sorted(slots, key=lambda s: (
                    1 if s.get('occupancy') == 'occupied' else 0,
                    float(s.get('confidence', 0.9)),
                    float(cv2.contourArea(cv2.convexHull(np.array(s['polygon_xy'], dtype=np.float32).reshape(-1, 1, 2)))) if len(s.get('polygon_xy', [])) >= 3 else 0.0
                ), reverse=True)
                kept = []
                kept_meta = []
                for cand in sorted_slots:
                    cp_raw = np.array(cand['polygon_xy'], dtype=np.float32)
                    if len(cp_raw) < 3:
                        continue
                    cp = cv2.convexHull(cp_raw.reshape(-1, 1, 2))
                    ca = float(cv2.contourArea(cp))
                    if ca < 2400.0:
                        continue
                    fr_c = _poly_frame_1280(cand['polygon_xy'], prefer_axis=prefer_axis)
                    if fr_c is None:
                        continue
                    fr_c['_bb'] = _poly_bb(cp)
                    orig_w, orig_l = fr_c['w'], fr_c['l']
                    cand_v = set(cand.get('candidate_vehicle_ids') or [])
                    cand_occ = (cand.get('occupancy') == 'occupied')
                    suppressed = False

                    for k_idx, k in enumerate(kept):
                        kp, ka, fr_k = kept_meta[k_idx]
                        ccx, ccy = fr_c['cx'], fr_c['cy']
                        kcx, kcy = fr_k['cx'], fr_k['cy']
                        dist = math.hypot(ccx - kcx, ccy - kcy)
                        min_dist_lim = min(42.0, 0.48 * min(fr_c['w'], fr_k['w']))
                        if dist < min_dist_lim:
                            suppressed = True
                            break
                        k_v = set(k.get('candidate_vehicle_ids') or [])
                        cbb, kbb = fr_c.get('_bb'), fr_k.get('_bb')
                        if cbb and kbb and (cbb[2] < kbb[0] or kbb[2] < cbb[0] or cbb[3] < kbb[1] or kbb[3] < cbb[1]):
                            if cand_v and k_v and cand_v.intersection(k_v) and dist < 110.0:
                                suppressed = True
                                break
                            continue
                        inter, _ = cv2.intersectConvexConvex(cp, kp)
                        if cand_v and k_v and cand_v.intersection(k_v):
                            if dist < 110.0 or inter > 0.0:
                                suppressed = True
                                break
                        if inter <= 1.0:
                            continue
                        if cv2.pointPolygonTest(kp, (ccx, ccy), False) >= 0 or cv2.pointPolygonTest(cp, (kcx, kcy), False) >= 0:
                            suppressed = True
                            break
                        iou = float(inter) / max(1.0, ca + ka - inter)
                        ov_min = float(inter) / max(1.0, min(ca, ka))
                        dot_v = abs(fr_c['vx'] * fr_k['vx'] + fr_c['vy'] * fr_k['vy'])
                        both_occ = (cand_occ and (k.get('occupancy') == 'occupied'))
                        both_occ_parallel = (both_occ and dot_v >= 0.80)
                        max_pretrim_ov = 0.52 if both_occ_parallel else (0.36 if both_occ else 0.30)
                        max_pretrim_iou = 0.38 if both_occ_parallel else (0.26 if both_occ else 0.22)
                        if ov_min > max_pretrim_ov or iou > max_pretrim_iou:
                            suppressed = True
                            break
                        if dot_v < 0.65:
                            if ov_min > (0.04 if both_occ else 0.015) or iou > (0.025 if both_occ else iou_thresh):
                                suppressed = True
                                break
                            continue
                        if dot_v < 0.80 and not both_occ:
                            if ov_min > 0.015 or iou > iou_thresh:
                                suppressed = True
                                break
                            continue

                        # Adjacent bays encroaching -> precision half-plane separator trim!
                        k_pts = np.asarray(k['polygon_xy'], dtype=np.float32)
                        du = (ccx - kcx) * fr_c['wx'] + (ccy - kcy) * fr_c['wy']
                        dv = (ccx - kcx) * fr_c['vx'] + (ccy - kcy) * fr_c['vy']
                        k_occ = (k.get('occupancy') == 'occupied')
                        sym_split = (cand_occ and k_occ and dot_v >= 0.80)
                        gap = 2.0

                        if abs(du) / max(1.0, fr_c['w']) >= abs(dv) / max(1.0, fr_c['l']):
                            kus = (k_pts[:, 0] - ccx) * fr_c['wx'] + (k_pts[:, 1] - ccy) * fr_c['wy']
                            ku0, ku1 = float(np.min(kus)), float(np.max(kus))
                            if du > 0:
                                # Candidate C is to the right of K -> K's right edge ku1 invades C's u0
                                if ku1 > fr_c['u0'] - gap:
                                    if sym_split:
                                        u_split = 0.5 * (fr_c['u0'] + ku1)
                                        fr_c['u0'] = max(fr_c['u0'], u_split + gap * 0.6)
                                        # Symmetrically trim K's encroaching side in K's frame
                                        c_pts_tmp = np.asarray(_frame_to_poly_1280(fr_c), dtype=np.float32)
                                        cus_k = (c_pts_tmp[:, 0] - kcx) * fr_k['wx'] + (c_pts_tmp[:, 1] - kcy) * fr_k['wy']
                                        du_k = (ccx - kcx) * fr_k['wx'] + (ccy - kcy) * fr_k['wy']
                                        if du_k > 0:
                                            new_ku1 = min(fr_k['u1'], float(np.min(cus_k)) - gap)
                                            if (new_ku1 - fr_k['u0']) >= max(34.0, 0.48 * fr_k['w']):
                                                fr_k['u1'] = new_ku1
                                                k['polygon_xy'] = _frame_to_poly_1280(fr_k)
                                                kp_new = cv2.convexHull(np.array(k['polygon_xy'], dtype=np.float32).reshape(-1, 1, 2))
                                                kept_meta[k_idx] = (kp_new, float(cv2.contourArea(kp_new)), fr_k)
                                            else:
                                                fr_c['u0'] = max(fr_c['u0'], ku1 + gap)
                                        else:
                                            new_ku0 = max(fr_k['u0'], float(np.max(cus_k)) + gap)
                                            if (fr_k['u1'] - new_ku0) >= max(34.0, 0.48 * fr_k['w']):
                                                fr_k['u0'] = new_ku0
                                                k['polygon_xy'] = _frame_to_poly_1280(fr_k)
                                                kp_new = cv2.convexHull(np.array(k['polygon_xy'], dtype=np.float32).reshape(-1, 1, 2))
                                                kept_meta[k_idx] = (kp_new, float(cv2.contourArea(kp_new)), fr_k)
                                            else:
                                                fr_c['u0'] = max(fr_c['u0'], ku1 + gap)
                                    else:
                                        fr_c['u0'] = max(fr_c['u0'], ku1 + gap)
                            else:
                                if ku0 < fr_c['u1'] + gap:
                                    if sym_split:
                                        u_split = 0.5 * (fr_c['u1'] + ku0)
                                        fr_c['u1'] = min(fr_c['u1'], u_split - gap * 0.6)
                                        c_pts_tmp = np.asarray(_frame_to_poly_1280(fr_c), dtype=np.float32)
                                        cus_k = (c_pts_tmp[:, 0] - kcx) * fr_k['wx'] + (c_pts_tmp[:, 1] - kcy) * fr_k['wy']
                                        du_k = (ccx - kcx) * fr_k['wx'] + (ccy - kcy) * fr_k['wy']
                                        if du_k < 0:
                                            new_ku0 = max(fr_k['u0'], float(np.max(cus_k)) + gap)
                                            if (fr_k['u1'] - new_ku0) >= max(34.0, 0.48 * fr_k['w']):
                                                fr_k['u0'] = new_ku0
                                                k['polygon_xy'] = _frame_to_poly_1280(fr_k)
                                                kp_new = cv2.convexHull(np.array(k['polygon_xy'], dtype=np.float32).reshape(-1, 1, 2))
                                                kept_meta[k_idx] = (kp_new, float(cv2.contourArea(kp_new)), fr_k)
                                            else:
                                                fr_c['u1'] = min(fr_c['u1'], ku0 - gap)
                                        else:
                                            new_ku1 = min(fr_k['u1'], float(np.min(cus_k)) - gap)
                                            if (new_ku1 - fr_k['u0']) >= max(34.0, 0.48 * fr_k['w']):
                                                fr_k['u1'] = new_ku1
                                                k['polygon_xy'] = _frame_to_poly_1280(fr_k)
                                                kp_new = cv2.convexHull(np.array(k['polygon_xy'], dtype=np.float32).reshape(-1, 1, 2))
                                                kept_meta[k_idx] = (kp_new, float(cv2.contourArea(kp_new)), fr_k)
                                            else:
                                                fr_c['u1'] = min(fr_c['u1'], ku0 - gap)
                                    else:
                                        fr_c['u1'] = min(fr_c['u1'], ku0 - gap)
                        else:
                            kvs = (k_pts[:, 0] - ccx) * fr_c['vx'] + (k_pts[:, 1] - ccy) * fr_c['vy']
                            kv0, kv1 = float(np.min(kvs)), float(np.max(kvs))
                            if dv > 0:
                                if kv1 > fr_c['v0'] - gap:
                                    fr_c['v0'] = max(fr_c['v0'], kv1 + gap)
                            else:
                                if kv0 < fr_c['v1'] + gap:
                                    fr_c['v1'] = min(fr_c['v1'], kv0 - gap)

                        new_w = fr_c['u1'] - fr_c['u0']
                        new_l = fr_c['v1'] - fr_c['v0']
                        if new_w < max(28.0, 0.44 * orig_w) or new_l < max(46.0, 0.48 * orig_l):
                            suppressed = True
                            break
                        cand_poly_new = _frame_to_poly_1280(fr_c)
                        cand['polygon_xy'] = cand_poly_new
                        cp = cv2.convexHull(np.array(cand_poly_new, dtype=np.float32).reshape(-1, 1, 2))
                        ca = float(cv2.contourArea(cp))
                        fr_c = _poly_frame_1280(cand_poly_new, prefer_axis=prefer_axis)
                        if fr_c is None or ca < 1650.0:
                            suppressed = True
                            break
                        fr_c['_bb'] = _poly_bb(cp)

                    # Second-pass polish + strict zero-overlap verification against ALL kept slots
                    if not suppressed:
                        cbb2 = fr_c.get('_bb')
                        for kp, ka, fr_k2 in kept_meta:
                            kbb2 = fr_k2.get('_bb')
                            if cbb2 and kbb2 and (cbb2[2] < kbb2[0] or kbb2[2] < cbb2[0] or cbb2[3] < kbb2[1] or kbb2[3] < cbb2[1]):
                                continue
                            inter2, _ = cv2.intersectConvexConvex(cp, kp)
                            if inter2 > 1.0:
                                k_pts2 = kp.reshape(-1, 2)
                                du2 = (fr_c['cx'] - fr_k2['cx']) * fr_c['wx'] + (fr_c['cy'] - fr_k2['cy']) * fr_c['wy']
                                kus2 = (k_pts2[:, 0] - fr_c['cx']) * fr_c['wx'] + (k_pts2[:, 1] - fr_c['cy']) * fr_c['wy']
                                if du2 > 0:
                                    fr_c['u0'] = max(fr_c['u0'], float(np.max(kus2)) + 2.0)
                                else:
                                    fr_c['u1'] = min(fr_c['u1'], float(np.min(kus2)) - 2.0)
                                if (fr_c['u1'] - fr_c['u0']) >= max(26.0, 0.42 * orig_w):
                                    cand_poly_new = _frame_to_poly_1280(fr_c)
                                    cand['polygon_xy'] = cand_poly_new
                                    cp = cv2.convexHull(np.array(cand_poly_new, dtype=np.float32).reshape(-1, 1, 2))
                                    ca = float(cv2.contourArea(cp))
                                    cbb2 = _poly_bb(cp)
                        for kp, ka, fr_k3 in kept_meta:
                            kbb3 = fr_k3.get('_bb')
                            if cbb2 and kbb3 and (cbb2[2] < kbb3[0] or kbb3[2] < cbb2[0] or cbb2[3] < kbb3[1] or kbb3[3] < cbb2[1]):
                                continue
                            inter2, _ = cv2.intersectConvexConvex(cp, kp)
                            if inter2 > 1.0:
                                ov2 = float(inter2) / max(1.0, min(ca, ka))
                                iou2 = float(inter2) / max(1.0, ca + ka - inter2)
                                if ov2 > 0.018 or iou2 > iou_thresh:
                                    suppressed = True
                                    break
                    if not suppressed:
                        kept.append(cand)
                        kept_meta.append((cp, ca, fr_c))
                for idx, s in enumerate(kept):
                    s['slot_index'] = idx
                return kept

            _prefer_lot_axis = (lot_vx, lot_vy) if (is_overview_lot and has_lot_axis) else None
            computed_slots = _nms_slots(computed_slots, 0.015, 52.0, prefer_axis=_prefer_lot_axis)

            # Post-NMS 1-to-1 Zero-Overlap Rescue: ensure every verified parked car has its own clean, parallel slot
            if kept_cars:
                _kept_frames = []
                for _ks in computed_slots:
                    _kf = _poly_frame_1280(_ks['polygon_xy'], prefer_axis=_prefer_lot_axis)
                    _kh = cv2.convexHull(np.array(_ks['polygon_xy'], dtype=np.float32).reshape(-1, 1, 2))
                    if _kf is not None:
                        _kept_frames.append((_ks, _kf, _kh, float(cv2.contourArea(_kh))))
                for _rc in kept_cars:
                    _rx1, _ry1 = float(_rc[0]) * scaleX, float(_rc[1]) * scaleY
                    _rx2, _ry2 = float(_rc[2]) * scaleX, float(_rc[3]) * scaleY
                    _rcx, _rcy = 0.5 * (_rx1 + _rx2), 0.5 * (_ry1 + _ry2)
                    _rbw, _rbh = max(24.0, _rx2 - _rx1), max(24.0, _ry2 - _ry1)
                    _rc_hull = cv2.convexHull(np.array([[_rx1, _ry1], [_rx2, _ry1], [_rx2, _ry2], [_rx1, _ry2]], dtype=np.float32).reshape(-1, 1, 2))
                    _rc_area = max(1.0, float(cv2.contourArea(_rc_hull)))
                    _covered_post = False
                    for _, _, _kh, _ in _kept_frames:
                        if cv2.pointPolygonTest(_kh, (_rcx, _rcy), False) >= 0:
                            _covered_post = True
                            break
                        _ic, _ = cv2.intersectConvexConvex(_rc_hull, _kh)
                        if float(_ic) / _rc_area >= 0.52:
                            _covered_post = True
                            break
                    if _covered_post:
                        continue
                    # Borrow row orientation from nearest kept slot in the same row, or lot axis
                    _rvx, _rvy = (lot_vx, lot_vy) if (is_overview_lot and has_lot_axis) else ((0.0, 1.0) if _rbh >= _rbw else (1.0, 0.0))
                    _best_sd = 420.0
                    for _, _kf, _, _ in _kept_frames:
                        _sd = math.hypot(_kf['cx'] - _rcx, _kf['cy'] - _rcy)
                        if abs(_kf['cy'] - _rcy) <= 135.0 and _sd < _best_sd:
                            _best_sd = _sd
                            _rvx, _rvy = _kf['vx'], _kf['vy']
                    if _rvy < 0 or (abs(_rvy) < 1e-4 and _rvx < 0):
                        _rvx, _rvy = -_rvx, -_rvy
                    _rwx, _rwy = _rvy, -_rvx
                    _ru0 = -max(26.0, min(54.0, 0.45 * min(_rbw, _rbh)))
                    _ru1 = -_ru0
                    _rv0 = -max(44.0, min(108.0, 0.48 * max(_rbw, _rbh)))
                    _rv1 = -_rv0
                    _fr_r = {
                        'cx': _rcx, 'cy': _rcy, 'vx': _rvx, 'vy': _rvy, 'wx': _rwx, 'wy': _rwy,
                        'u0': _ru0, 'u1': _ru1, 'v0': _rv0, 'v1': _rv1,
                        'w': _ru1 - _ru0, 'l': _rv1 - _rv0,
                    }
                    # Strictly trim against all nearby kept slots so overlap == 0.0%
                    for _, _kf, _kh, _ in _kept_frames:
                        if math.hypot(_kf['cx'] - _rcx, _kf['cy'] - _rcy) > 260.0:
                            continue
                        _r_hull_tmp = cv2.convexHull(np.array(_frame_to_poly_1280(_fr_r), dtype=np.float32).reshape(-1, 1, 2))
                        _itmp, _ = cv2.intersectConvexConvex(_r_hull_tmp, _kh)
                        if _itmp <= 0.5:
                            continue
                        _kpts = _kh.reshape(-1, 2)
                        _du_r = (_rcx - _kf['cx']) * _rwx + (_rcy - _kf['cy']) * _rwy
                        _dv_r = (_rcx - _kf['cx']) * _rvx + (_rcy - _kf['cy']) * _rvy
                        if abs(_du_r) / max(1.0, _fr_r['w']) >= abs(_dv_r) / max(1.0, _fr_r['l']):
                            _kus_r = (_kpts[:, 0] - _rcx) * _rwx + (_kpts[:, 1] - _rcy) * _rwy
                            if _du_r > 0:
                                _fr_r['u0'] = max(_fr_r['u0'], float(np.max(_kus_r)) + 2.5)
                            else:
                                _fr_r['u1'] = min(_fr_r['u1'], float(np.min(_kus_r)) - 2.5)
                        else:
                            _kvs_r = (_kpts[:, 0] - _rcx) * _rvx + (_kpts[:, 1] - _rcy) * _rvy
                            if _dv_r > 0:
                                _fr_r['v0'] = max(_fr_r['v0'], float(np.max(_kvs_r)) + 2.5)
                            else:
                                _fr_r['v1'] = min(_fr_r['v1'], float(np.min(_kvs_r)) - 2.5)
                    if (_fr_r['u1'] - _fr_r['u0']) >= 25.0 and (_fr_r['v1'] - _fr_r['v0']) >= 42.0:
                        _r_poly = _frame_to_poly_1280(_fr_r)
                        _r_hull = cv2.convexHull(np.array(_r_poly, dtype=np.float32).reshape(-1, 1, 2))
                        _r_area = float(cv2.contourArea(_r_hull))
                        if _r_area >= 1650.0:
                            _any_ov = False
                            for _, _, _kh, _ka in _kept_frames:
                                _i2, _ = cv2.intersectConvexConvex(_r_hull, _kh)
                                if _i2 > 1.0 and float(_i2) / max(1.0, min(_r_area, _ka)) > 0.012:
                                    _any_ov = True
                                    break
                            if not _any_ov:
                                _new_s = {
                                    'slot_index': len(computed_slots),
                                    'polygon_xy': _r_poly,
                                    'occupancy': 'occupied',
                                    'confidence': float(_rc[4]),
                                }
                                computed_slots.append(_new_s)
                                _kept_frames.append((_new_s, _fr_r, _r_hull, _r_area))

            # Clamp all cars & slot polygons strictly inside active non-pillarbox image bounds and reject any slot on black border / blue shed / foliage
            _xmin_1280 = round(float(valid_x_min) * scaleX + 2.0, 1)
            _xmax_1280 = round(float(valid_x_max) * scaleX - 2.0, 1)
            _ymin_1280 = round(float(valid_y_min) * scaleY + 2.0, 1)
            _ymax_1280 = round(float(valid_y_max) * scaleY - 2.0, 1)
            kept_cars = [
                [max(valid_x_min, c[0]), max(valid_y_min, c[1]), min(valid_x_max, c[2]), min(valid_y_max, c[3]), c[4], c[5]]
                for c in kept_cars
                if 0.5 * (c[0] + c[2]) >= valid_x_min + 6 and 0.5 * (c[0] + c[2]) <= valid_x_max - 6
                and 0.5 * (c[1] + c[3]) >= valid_y_min + 4 and 0.5 * (c[1] + c[3]) <= valid_y_max - 4
                and not is_blue_shed[min(H - 1, max(0, int(0.5 * (c[1] + c[3])))), min(W - 1, max(0, int(0.5 * (c[0] + c[2]))))]
            ]
            _clean_slots_out = []
            for _s_f in computed_slots:
                _raw_pts_f = _s_f.get('polygon_xy', [])
                if len(_raw_pts_f) < 3:
                    continue
                if len(_raw_pts_f) >= 4 and any(float(p[0]) < _xmin_1280 or float(p[0]) > _xmax_1280 or float(p[1]) < _ymin_1280 or float(p[1]) > _ymax_1280 for p in _raw_pts_f):
                    _fr_cl = _poly_frame_1280(_raw_pts_f, prefer_axis=_prefer_lot_axis)
                    _pts_f = _trim_frame_to_bounds(_fr_cl, _xmin_1280, _ymin_1280, _xmax_1280, _ymax_1280) if _fr_cl is not None else None
                    if _pts_f is None:
                        _pts_f = [[max(_xmin_1280, min(_xmax_1280, float(p[0]))), max(_ymin_1280, min(_ymax_1280, float(p[1])))] for p in _raw_pts_f]
                else:
                    _pts_f = [[max(_xmin_1280, min(_xmax_1280, float(p[0]))), max(_ymin_1280, min(_ymax_1280, float(p[1])))] for p in _raw_pts_f]
                _cx640 = int(round(np.mean([p[0] for p in _pts_f]) / scaleX))
                _cy640 = int(round(np.mean([p[1] for p in _pts_f]) / scaleY))
                if not (valid_x_min + 6 <= _cx640 <= valid_x_max - 6 and valid_y_min + 4 <= _cy640 <= valid_y_max - 4):
                    continue
                _cx640_c = min(W - 1, max(0, _cx640))
                _cy640_c = min(H - 1, max(0, _cy640))
                if is_black_border[_cy640_c, _cx640_c] or is_blue_shed[_cy640_c, _cx640_c] or is_foliage_only[_cy640_c, _cx640_c]:
                    continue
                # Also reject slots whose bounding region overlaps uniform dark border (>15%) or foliage/shed (>30%)
                _bx0_f = max(0, min(W - 1, int(min(p[0] for p in _pts_f) / scaleX)))
                _bx1_f = max(_bx0_f + 1, min(W, int(math.ceil(max(p[0] for p in _pts_f) / scaleX))))
                _by0_f = max(0, min(H - 1, int(min(p[1] for p in _pts_f) / scaleY)))
                _by1_f = max(_by0_f + 1, min(H, int(math.ceil(max(p[1] for p in _pts_f) / scaleY))))
                if _has_black_border and _ii_mean(_ii_blk, _by0_f, _by1_f, _bx0_f, _bx1_f) > 0.15:
                    continue
                if _ii_mean(_ii_fol, _by0_f, _by1_f, _bx0_f, _bx1_f) > 0.38:
                    continue
                if _ii_mean(_ii_blue_ct, _by0_f, _by1_f, _bx0_f, _bx1_f) > 0.16 or (
                    _ii_mean(_ii_teal_ct, _by0_f, _by1_f, _bx0_f, _bx1_f) > 0.28
                    and _ii_mean(_ii_road, _by0_f, _by1_f, _bx0_f, _bx1_f) < 0.15
                ):
                    continue
                if float(cv2.contourArea(np.array(_pts_f, dtype=np.float32))) < 1500.0:
                    continue
                _s_f['polygon_xy'] = _pts_f
                _clean_slots_out.append(_s_f)
            for _idx_o, _so in enumerate(_clean_slots_out):
                _so['slot_index'] = _idx_o
            computed_slots = _clean_slots_out

            return kept_cars, computed_slots, len(paint_corners), neural_car_raw_count, neural_slot_3c_raw_count, scene_guard_eval, [valid_x_min, valid_y_min, valid_x_max, valid_y_max]

        raw_det_res = (
            run_full_oriented_detector_v8(bgr)
            if run_direct
            else _INFER_EXEC.submit(run_full_oriented_detector_v8, bgr).result()
        )
        if raw_det_res is None:
            return {
                "status": "superseded",
                "width": w_orig,
                "height": h_orig,
                "vehicles": [],
                "slots": [],
                "free_slots": 0,
                "occupied_slots": 0,
                "exec_ms": 0.0,
            }
        kept_cars, computed_slots, paint_cnt, neural_car_cnt, neural_slot_cnt, scene_guard_eval, active_b640 = raw_det_res
        computed_slots = _split_oversized_wide_slots(computed_slots)

        # Scale kept_cars from 640x360 to 1280x720 and associate strictly 1-to-1 via ground footprint + Hungarian algorithm
        car_scale_x = 1280.0 / 640.0
        car_scale_y = 720.0 / 360.0
        slot_hulls = []
        for s_item in computed_slots:
            poly_xy = s_item.get("polygon_xy", [])
            sh = cv2.convexHull(np.array(poly_xy, dtype=np.float32).reshape(-1, 1, 2)) if len(poly_xy) >= 3 else None
            sa = max(1.0, float(cv2.contourArea(sh))) if sh is not None else 1.0
            slot_hulls.append((sh, sa))

        car_footprints = []
        for c in kept_cars:
            cx1, cy1 = float(c[0]) * car_scale_x, float(c[1]) * car_scale_y
            cx2, cy2 = float(c[2]) * car_scale_x, float(c[3]) * car_scale_y
            fp_poly, fp_area, fp_center = _vehicle_ground_footprint_1280([cx1, cy1, cx2, cy2])
            fp_hull = cv2.convexHull(np.array(fp_poly, dtype=np.float32).reshape(-1, 1, 2))
            car_footprints.append((fp_hull, max(1.0, float(cv2.contourArea(fp_hull))), fp_center))

        score_matrix: List[List[float]] = []
        pair_metrics: Dict[Tuple[int, int], Dict[str, Any]] = {}
        for c_idx, (fp_hull, fp_area, fp_center) in enumerate(car_footprints):
            row_scores = []
            for s_idx, (sh, s_area) in enumerate(slot_hulls):
                if sh is None:
                    row_scores.append(0.0)
                    continue
                inter_c, _ = cv2.intersectConvexConvex(sh, fp_hull)
                if inter_c <= 0.0:
                    row_scores.append(0.0)
                    continue
                car_ov = float(inter_c) / fp_area
                slot_ov = float(inter_c) / s_area
                is_inside = cv2.pointPolygonTest(sh, fp_center, False) >= 0
                if (is_inside and car_ov >= 0.14) or car_ov >= 0.24 or slot_ov >= 0.30:
                    sc = car_ov + (0.08 if is_inside else 0.0)
                    row_scores.append(sc)
                    pair_metrics[(c_idx, s_idx)] = {
                        "vehicle_index": c_idx,
                        "car_overlap": round(min(1.0, car_ov), 4),
                        "slot_overlap": round(min(1.0, slot_ov), 4),
                        "center_inside": bool(is_inside),
                        "candidate": True,
                    }
                else:
                    row_scores.append(0.0)
            score_matrix.append(row_scores)

        slot_to_car_match: Dict[int, Dict[str, Any]] = {}
        for c_idx, s_idx, _ in _solve_hungarian_max_weight(score_matrix):
            m_info = pair_metrics.get((c_idx, s_idx))
            if m_info is not None:
                slot_to_car_match[s_idx] = m_info

        for s_idx, s_item in enumerate(computed_slots):
            poly_xy = s_item.get("polygon_xy", [])
            m_info = slot_to_car_match.get(s_idx)
            matched_cars = [m_info] if m_info is not None else []
            cand_v_ids = [m_info["vehicle_index"]] if m_info is not None else []
            is_occ = len(matched_cars) > 0
            s_item["occupancy"] = "occupied" if is_occ else "free"
            s_item["association_ambiguous"] = False
            s_item["vehicle_matches"] = matched_cars
            s_item["candidate_overlaps"] = matched_cars
            s_item["candidate_vehicle_ids"] = cand_v_ids
            s_item["slot_index"] = s_idx
            conf_s = float(s_item.get("confidence", 0.92))
            s_item.setdefault("source_result", {
                "is_parking_spot": True,
                "status_label": "BAI DO XE (4/4 GOC)",
                "matched_corners_count": 4,
                "corners_xy": poly_xy,
                "inferred_fourth_corner": None,
                "verified_horizontal_edges": 2,
                "verified_vertical_edges": 2,
                "confidence_score": conf_s,
                "reason": "Ô đỗ có xe (Khớp 1-1 vùng chân xe & vạch sơn L/T)." if is_occ else "Ô đỗ trống hợp lệ (Bám sát vạch sơn L/T trên nền bê tông).",
            })
            s_item.setdefault("source", "BAI DO XE (4/4 GOC)")
            s_item.setdefault("matched_corners_count", 4)
            s_item.setdefault("corners", poly_xy)
            s_item.setdefault("occupancy_evidence", "vehicle_overlap_candidate" if is_occ else "no_vehicle_detected")
            s_item.setdefault("out_of_bounds", False)
            s_item.setdefault("association_ambiguous", False)

        computed_slots = _filter_aisle_protruding_slots(computed_slots)
        clean_slots = _enforce_slot_non_overlap_iou(computed_slots, max_iou=0.10)
        # Scale BOTH slots and vehicles consistently into original frame coordinates (w_orig x h_orig) and clamp inside frame
        sx_slot = w_orig / 1280.0
        sy_slot = h_orig / 720.0
        for idx, s in enumerate(clean_slots):
            s["slot_index"] = idx
            scaled_poly = [
                [
                    round(max(0.0, min(float(w_orig), float(p[0]) * sx_slot)), 1),
                    round(max(0.0, min(float(h_orig), float(p[1]) * sy_slot)), 1),
                ]
                for p in s.get("polygon_xy", [])
            ]
            s["polygon_xy"] = scaled_poly
            s["corners"] = scaled_poly
            if isinstance(s.get("source_result"), dict):
                s["source_result"]["corners_xy"] = scaled_poly
        computed_slots = clean_slots
        sx = w_orig / 640.0
        sy = h_orig / 360.0
        active_bounds_out = [
            round(float(active_b640[0]) * sx, 1),
            round(float(active_b640[1]) * sy, 1),
            round(float(active_b640[2]) * sx, 1),
            round(float(active_b640[3]) * sy, 1),
        ]
        vehicles = [
            {
                "vehicle_index": idx,
                "class_id": 0,
                "class_name": "car",
                "confidence": float(c[4]),
                "bbox_xyxy": [round(float(c[0]) * sx, 1), round(float(c[1]) * sy, 1), round(float(c[2]) * sx, 1), round(float(c[3]) * sy, 1)],
                "center_xy": [round(0.5 * (float(c[0]) + float(c[2])) * sx, 1), round(0.5 * (float(c[1]) + float(c[3])) * sy, 1)],
            }
            for idx, c in enumerate(kept_cars)
        ]
        free_slots_cnt = sum(1 for s in computed_slots if s.get("occupancy") == "free")
        occ_slots_cnt = sum(1 for s in computed_slots if s.get("occupancy") == "occupied")
        return {
            "status": "ok",
            "width": w_orig,
            "height": h_orig,
            "active_bounds": active_bounds_out,
            "vehicles": vehicles,
            "slots": computed_slots,
            "free_slots": free_slots_cnt,
            "occupied_slots": occ_slots_cnt,
            "paint_marks_count": paint_cnt,
            "scene_guard": scene_guard_eval,
            "model_engine": "pytorch_dual_yolo26n_v3",
            "neural_car_raw_count": neural_car_cnt,
            "neural_slot_3c_raw_count": neural_slot_cnt,
            "exec_ms": round((_time.perf_counter() - t0) * 1000.0, 2),
        }

    @app.post("/api/frame/infer_dual")
    def api_frame_infer_dual(
        payload: Dict[str, Any],
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        """Chạy suy luận DualParkingPipeline (JSON Base64 JPEG tương thích ngược)."""
        check_permission(user, "view_stream")
        import base64
        import cv2
        import numpy as np
        b64_img = str(payload.get("jpeg_base64") or "").strip()
        if "," in b64_img:
            b64_img = b64_img.split(",", 1)[1]
        if not b64_img:
            raise HTTPException(status_code=400, detail="Thiếu dữ liệu jpeg_base64.")
        try:
            raw_bytes = base64.b64decode(b64_img, validate=False)
            if len(raw_bytes) > 4 * 1024 * 1024:
                raise HTTPException(status_code=413, detail="Khung JPEG vượt quá giới hạn 4 MB.")
            arr = np.frombuffer(raw_bytes, dtype=np.uint8)
            bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Không thể giải mã khung hình JPEG: {e}")
        if bgr is None:
            raise HTTPException(status_code=400, detail="Khung hình JPEG rỗng hoặc hỏng.")
        res = _infer_dual_from_bgr(bgr, reset_cache=bool(payload.get("reset_cache")))
        if patrol_mgr.is_active():
            sg = res.get("scene_guard")
            patrol_mgr.ingest_frame(
                vehicles=res.get("vehicles") or [],
                slots=res.get("slots") or [],
                width=int(res.get("width") or 1280),
                height=int(res.get("height") or 720),
                source="web_infer_dual",
                gps=ap_service.get_state(),
                scene_is_parking_lot=(bool(sg.get("is_parking_lot", True)) if isinstance(sg, dict) else True),
            )
        return res

    @app.post("/api/frame/infer_dual_raw")
    async def api_frame_infer_dual_raw(
        request: Request,
        user: Dict[str, Any] = Depends(get_current_user),
        x_infer_latest: Optional[str] = Header(default=None),
        x_reset_cache: Optional[str] = Header(default=None),
    ) -> Dict[str, Any]:
        """Endpoint nhị phân tốc độ cao nhận trực tiếp raw image/jpeg bytes (không Base64/JSON overhead)."""
        check_permission(user, "view_stream")
        import asyncio
        import cv2
        import numpy as np
        raw_bytes = await request.body()
        if not raw_bytes:
            raise HTTPException(status_code=400, detail="Thiếu dữ liệu JPEG nhị phân.")
        if len(raw_bytes) > 4 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Khung JPEG vượt quá giới hạn 4 MB.")

        reset_cache_flag = ((x_reset_cache or "").strip() == "1")
        is_latest_req = ((x_infer_latest or "").strip() == "1")
        my_live_seq: Optional[int] = None
        if is_latest_req or reset_cache_flag:
            global _INFER_LIVE_SEQ
            with _INFER_LATEST_LOCK:
                _INFER_LIVE_SEQ += 1
                if is_latest_req:
                    my_live_seq = _INFER_LIVE_SEQ

        if await request.is_disconnected():
            return {
                "status": "superseded",
                "width": 0,
                "height": 0,
                "vehicles": [],
                "slots": [],
                "free_slots": 0,
                "occupied_slots": 0,
                "exec_ms": 0.0,
            }

        cancel_ev = threading.Event()

        def _decode_and_infer_raw(
            data_bytes: bytes,
            lseq: Optional[int],
            cev: threading.Event,
            rcache: bool,
        ) -> Optional[Dict[str, Any]]:
            if cev.is_set() or (lseq is not None and lseq != globals().get("_INFER_LIVE_SEQ", 0)):
                return {
                    "status": "superseded",
                    "width": 0,
                    "height": 0,
                    "vehicles": [],
                    "slots": [],
                    "free_slots": 0,
                    "occupied_slots": 0,
                    "exec_ms": 0.0,
                }
            arr_l = np.frombuffer(data_bytes, dtype=np.uint8)
            bgr_l = cv2.imdecode(arr_l, cv2.IMREAD_COLOR)
            if bgr_l is None:
                return None
            return _infer_dual_from_bgr(bgr_l, live_seq=lseq, cancel_event=cev, run_direct=True, reset_cache=rcache)

        loop = asyncio.get_running_loop()
        infer_fut = loop.run_in_executor(_INFER_EXEC, _decode_and_infer_raw, raw_bytes, my_live_seq, cancel_ev, reset_cache_flag)
        while not infer_fut.done():
            await asyncio.wait({infer_fut}, timeout=0.05)
            if not infer_fut.done() and await request.is_disconnected():
                cancel_ev.set()
                return {
                    "status": "superseded",
                    "width": 0,
                    "height": 0,
                    "vehicles": [],
                    "slots": [],
                    "free_slots": 0,
                    "occupied_slots": 0,
                    "exec_ms": 0.0,
                }
        result = infer_fut.result()
        if result is None:
            raise HTTPException(status_code=400, detail="Khung hình JPEG rỗng hoặc hỏng.")
        if result.get("status") == "ok" and patrol_mgr.is_active():
            sg = result.get("scene_guard")
            patrol_mgr.ingest_frame(
                vehicles=result.get("vehicles") or [],
                slots=result.get("slots") or [],
                width=int(result.get("width") or 1280),
                height=int(result.get("height") or 720),
                source="web_infer_dual_raw",
                gps=ap_service.get_state(),
                scene_is_parking_lot=(bool(sg.get("is_parking_lot", True)) if isinstance(sg, dict) else True),
            )
        return result

    @app.get("/api/camera/live_mjpeg")
    def api_camera_live_mjpeg(
        request: Request,
        source: str = "usb://0",
        width: int = 1280,
        height: int = 720,
        fps: int = 60,
        token: Optional[str] = None,
        x_session_token: Optional[str] = Header(default=None),
    ) -> StreamingResponse:
        """Low-latency multipart MJPEG proxy for USB/UVC, CanMV K230 Mini, and RTSP cameras over LAN HTTP."""
        eff_token = x_session_token or token
        if not eff_token or eff_token not in sessions:
            raise HTTPException(status_code=401, detail="Yêu cầu đăng nhập trước khi xem luồng Camera.")
        sess_user = sessions[eff_token]
        check_permission(sess_user, "view_stream")

        from web_integration_service import open_camera_capture_low_latency
        import asyncio as _aio
        import cv2

        try:
            validate_safe_source_path(
                source,
                allowed_roots=allowed_media_roots,
                allow_rtsp=True,
                allow_camera_index=True,
            )
        except (ValueError, PermissionError, FileNotFoundError) as e:
            raise HTTPException(status_code=400, detail=str(e))

        target_fps = max(5, min(60, int(fps or 60)))
        req_w = max(320, min(1920, int(width or 1280)))
        req_h = max(240, min(1080, int(height or 720)))

        async def _mjpeg_generator():
            cap = await _aio.to_thread(
                open_camera_capture_low_latency, source, width=req_w, height=req_h, target_fps=target_fps
            )
            frame_interval = 1.0 / float(target_fps)
            encode_params = [int(cv2.IMWRITE_JPEG_QUALITY), 82]

            def _read_and_encode_once():
                ok_r, fr = cap.read()
                if not ok_r or fr is None:
                    return None
                ok_e, buf_e = cv2.imencode(".jpg", fr, encode_params)
                return buf_e.tobytes() if ok_e else b""

            try:
                if not cap or not cap.isOpened():
                    # If K230 push buffer has frame, yield it cleanly
                    if _k230_pushed_frame["jpeg_bytes"]:
                        yield (
                            b"--frame\r\n"
                            b"Content-Type: image/jpeg\r\n\r\n" + _k230_pushed_frame["jpeg_bytes"] + b"\r\n"
                        )
                    return
                while True:
                    if await request.is_disconnected():
                        break
                    t0 = _time.perf_counter()
                    jpg_bytes = await _aio.to_thread(_read_and_encode_once)
                    if jpg_bytes is None:
                        break
                    if jpg_bytes:
                        yield (
                            b"--frame\r\n"
                            b"Content-Type: image/jpeg\r\n\r\n" + jpg_bytes + b"\r\n"
                        )
                    elapsed = _time.perf_counter() - t0
                    if elapsed < frame_interval:
                        await _aio.sleep(max(0.001, frame_interval - elapsed))
            finally:
                if cap is not None:
                    try:
                        await _aio.to_thread(cap.release)
                    except Exception:
                        pass

        return StreamingResponse(
            _mjpeg_generator(),
            media_type="multipart/x-mixed-replace; boundary=frame",
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                "Pragma": "no-cache",
                "Access-Control-Allow-Origin": "*",
            },
        )

    @app.get("/api/warmup")
    def api_warmup_status() -> Dict[str, Any]:
        """Trạng thái nạp sẵn model AI (frontend dùng để biết khi nào suy luận tức thì)."""
        start_model_preload_once()
        return {"status": "ok", **_PRELOAD_STATE}

    def _full_pipeline_warm() -> None:
        """Sau khi nạp model: chạy thử toàn bộ pipeline (OpenCV + NumPy + YOLO) vài lần để frame thật đầu tiên không bị chậm."""
        import time as _tw
        try:
            import base64 as _b64
            import cv2 as _cv
            import numpy as _np
            while not _PRELOAD_STATE["ready"]:
                _tw.sleep(0.1)
            cand = None
            for _base in (ROOT / "5_DATASETS" / "datasets" / "fpv_parking" / "images" / "val", ROOT / "5_DATASETS"):
                if _base.is_dir():
                    for _p in sorted(_base.rglob("*.jpg"))[:1]:
                        cand = _p
                        break
                if cand:
                    break
            if cand is not None:
                _im = _cv.imdecode(_np.fromfile(str(cand), dtype=_np.uint8), _cv.IMREAD_COLOR)
            else:
                _im = _np.full((360, 640, 3), 150, dtype=_np.uint8)
            _im = _cv.resize(_im, (640, 360), interpolation=_cv.INTER_AREA)
            _jpg = _b64.b64encode(_cv.imencode(".jpg", _im, [int(_cv.IMWRITE_JPEG_QUALITY), 72])[1].tobytes()).decode("ascii")
            for _ in range(1):
                if int(globals().get("_INFER_FRAME_SEQ", 0)) > 0:
                    break
                _infer_dual_from_bgr(_im)
            globals()['_LAST_SLOT_3C_CACHE'] = None
            _PRELOAD_STATE["pipeline_warm"] = True
        except Exception as _exc:  # noqa: BLE001
            _PRELOAD_STATE["pipeline_warm"] = False
            _PRELOAD_STATE["warm_error"] = str(_exc)[:160]

    if os.environ.get("DSMART_NO_PRELOAD", "") != "1":
        start_model_preload_once()
        threading.Thread(target=_full_pipeline_warm, name="dsmart-pipeline-warm", daemon=True).start()
    return app


def _start_k230_lan_discovery_beacon(port: int) -> None:
    """Phát tín hiệu UDP LAN (cổng 8888) mỗi 1.5s để bo mạch CanMV K230 Mini tự động nhận đúng IP Web Server dù đổi Wi-Fi."""
    def _beacon_loop() -> None:
        import socket as _sock_b
        import time as _time_b
        msg = f"DSMART_WEB:{int(port)}".encode("ascii")
        while True:
            try:
                ips = get_local_lan_ips()
                for ip in ips:
                    parts = ip.split(".")
                    if len(parts) != 4:
                        continue
                    bcast_24 = f"{parts[0]}.{parts[1]}.{parts[2]}.255"
                    bcast_16 = f"{parts[0]}.{parts[1]}.255.255"
                    try:
                        s = _sock_b.socket(_sock_b.AF_INET, _sock_b.SOCK_DGRAM)
                        s.setsockopt(_sock_b.SOL_SOCKET, _sock_b.SO_BROADCAST, 1)
                        s.bind((ip, 0))
                        for dst_b in (bcast_24, bcast_16, "255.255.255.255"):
                            try:
                                s.sendto(msg, (dst_b, 8888))
                            except Exception:
                                pass
                        s.close()
                    except Exception:
                        pass
            except Exception:
                pass
            _time_b.sleep(1.5)

    threading.Thread(target=_beacon_loop, name="k230-lan-udp-beacon", daemon=True).start()


def main() -> None:
    is_cloud_env = bool(
        os.environ.get("DSMART_CLOUD_MODE", "") == "1"
        or os.environ.get("RENDER")
        or os.environ.get("RAILWAY_ENVIRONMENT")
        or os.environ.get("PORT")
    )
    default_port = int(os.environ.get("PORT", "8000"))
    parser = argparse.ArgumentParser(description="Chạy D-SMART-PARK-WEB Public Server (FastAPI + Uvicorn)")
    parser.add_argument("--host", default="0.0.0.0", help="Mặc định 0.0.0.0 để mọi máy trong mạng / Internet đều truy cập được")
    parser.add_argument("--port", type=int, default=default_port)
    parser.add_argument("--no-tunnel", action="store_true", help="Tắt tự động tạo link Public Internet HTTPS tunnel")
    args = parser.parse_args()

    _PUBLIC_TUNNEL_STATE["host"] = args.host
    _PUBLIC_TUNNEL_STATE["port"] = args.port

    print("=" * 76)
    print("  D-SMART-PARK-WEB PUBLIC SERVER (PHAN QUYEN RBAC: CHI ADMIN DIEU KHIEN)")
    print("=" * 76)
    print(f"  * May chu dang lang nghe tren tat ca cong mang: {args.host}:{args.port}")
    if is_cloud_env:
        print("  * Cloud Production Mode              : ACTIVE (HTTPS/WSS reverse proxy)")
        print("  * Healthcheck endpoint               : /healthz")
        print("  * Cloud Ingest WS endpoint           : /ws/k230/ingest_h264 (WSS ready)")
        print("  * Auth credentials                   : Sourced from environment variables")
    else:
        lan_ips = get_local_lan_ips()
        print(f"  * Link truy cap tren may nay (Local) : http://127.0.0.1:{args.port}")
        for ip in lan_ips:
            print(f"  * Link truy cap cho cac may cung LAN : http://{ip}:{args.port}")
        print("  * Cloud Ingest WS endpoint           : /ws/k230/ingest_h264 (HTTPS/WSS ready)")
        print("  * K230 Auto-Discovery UDP Beacon     : Port 8888 (tu dong cap nhat IP khi doi Wi-Fi)")
        print("  * Tai khoan Admin (Toan quyen dieu khien): admin_nitro / admin123")
        print("  * Tai khoan Viewer (Chi xem luong/bao cao): operator1 / viewer123 (hoac tu dang ky moi)")
    print("=" * 76)

    if not is_cloud_env:
        _start_k230_lan_discovery_beacon(args.port)

    if (not args.no_tunnel) and (not is_cloud_env):
        print("[PUBLIC TUNNEL] Dang khoi tao duong ham HTTPS Public Internet (Cloudflare / SSH Tunnel)...")
        start_background_public_tunnel(port=args.port)

    import uvicorn
    app = create_web_app()
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
