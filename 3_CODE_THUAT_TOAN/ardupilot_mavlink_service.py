"""ArduPilot MAVLink Service over COM / USB / SiK Telemetry / UDP / TCP / Mock SITL.

Provides single-reader thread-safe telemetry collection, safe command ACK handling,
mission upload protocol, and an integrated MOCK://SITL-DEMO simulator for testing
without physical Flight Controller hardware attached.
"""
from __future__ import annotations

from functools import wraps
import secrets
import math
import os
import re
import threading
import time
from collections import deque
from typing import Any, Dict, List, Optional, Tuple

from uav_gcs_mission import (
    MAV_CMD_NAV_LAND,
    MAV_CMD_NAV_RETURN_TO_LAUNCH,
    MAV_CMD_NAV_SPLINE_WAYPOINT,
    MAV_CMD_NAV_TAKEOFF,
    MAV_CMD_NAV_WAYPOINT,
    MAV_FRAME_GLOBAL,
    MAV_FRAME_GLOBAL_RELATIVE_ALT,
    MAV_FRAME_GLOBAL_RELATIVE_ALT_INT,
    make_home_item,
    mission_command_name,
    normalize_mission_structure,
    prepare_mission_upload,
    verify_uploaded_mission,
)

os.environ.setdefault("MAVLINK20", "1")

try:
    from pymavlink import mavutil  # type: ignore

    PYMAVLINK_AVAILABLE = True
except Exception:  # noqa: BLE001
    mavutil = None  # type: ignore
    PYMAVLINK_AVAILABLE = False

try:
    import serial  # type: ignore
    import serial.tools.list_ports  # type: ignore

    PYSERIAL_AVAILABLE = True
except Exception:  # noqa: BLE001
    serial = None  # type: ignore
    PYSERIAL_AVAILABLE = False

SUPPORTED_MODES = (
    "STABILIZE",
    "ALT_HOLD",
    "LOITER",
    "POSHOLD",
    "GUIDED",
    "AUTO",
    "RTL",
    "LAND",
    "BRAKE",
)

GPS_FIX_LABELS: Dict[int, str] = {
    0: "No GPS",
    1: "No Fix",
    2: "2D Fix",
    3: "3D Fix",
    4: "DGPS",
    5: "RTK Float",
    6: "RTK Fixed",
}

MAV_RESULT_LABELS: Dict[int, str] = {
    0: "ACCEPTED",
    1: "TEMPORARILY_REJECTED",
    2: "DENIED",
    3: "UNSUPPORTED",
    4: "FAILED",
    5: "IN_PROGRESS",
    6: "CANCELLED",
}

DEFAULT_HOME: Tuple[float, float] = (21.028511, 105.854167)

_FC_PORT_KEYWORDS = (
    "pixhawk",
    "cube",
    "ardupilot",
    "px4",
    "sik",
    "ftdi",
    "cp210",
    "ch340",
    "stm32",
    "mavlink",
    "usb serial",
)


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        f = float(val)
        return f if math.isfinite(f) else default
    except Exception:  # noqa: BLE001
        return default


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute approximate ground distance in meters between two WGS84 coordinates."""
    r = 6371000.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp * 0.5) ** 2 + math.cos(p1) * math.cos(p2) * (math.sin(dl * 0.5) ** 2)
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def _bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def _move_lat_lon(lat: float, lon: float, vn_ms: float, ve_ms: float, dt: float) -> Tuple[float, float]:
    d_lat = (vn_ms * dt) / 111320.0
    cos_lat = max(0.1, math.cos(math.radians(lat)))
    d_lon = (ve_ms * dt) / (111320.0 * cos_lat)
    return lat + d_lat, lon + d_lon


def _score_serial_port(device: str, description: str, hwid: str) -> int:
    text = f"{device} {description} {hwid}".lower()
    score = 0
    for idx, kw in enumerate(_FC_PORT_KEYWORDS):
        if kw in text:
            score += 20 - min(idx, 10)
    if "mavlink" in text or "pixhawk" in text or "cube" in text or "ardupilot" in text:
        score += 30
    if "bluetooth" in text:
        score -= 50
    return score


def list_serial_ports() -> Dict[str, Any]:
    """List serial COM ports (sorted with FC/SiK adapters first) plus built-in mock SITL."""
    ports: List[Dict[str, Any]] = []
    seen_devs = set()
    if PYSERIAL_AVAILABLE and serial is not None:
        try:
            for p in serial.tools.list_ports.comports():
                dev = str(getattr(p, "device", "") or "")
                desc = str(getattr(p, "description", "") or dev)
                hwid = str(getattr(p, "hwid", "") or "")
                if not dev:
                    continue
                seen_devs.add(dev.upper())
                ports.append(
                    {
                        "device": dev,
                        "description": desc,
                        "hwid": hwid,
                        "is_mock": False,
                        "score": _score_serial_port(dev, desc, hwid),
                    }
                )
        except Exception:  # noqa: BLE001
            pass

    # Fallback: read Windows Registry SERIALCOMM when PnP list_ports misses virtual COM adapters
    if os.name == "nt":
        try:
            import winreg  # type: ignore

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\SERIALCOMM") as reg_key:
                idx = 0
                while True:
                    try:
                        val_name, dev_val, _ = winreg.EnumValue(reg_key, idx)
                        idx += 1
                    except OSError:
                        break
                    dev_s = str(dev_val or "").strip()
                    if dev_s and dev_s.upper() not in seen_devs:
                        seen_devs.add(dev_s.upper())
                        desc_s = f"Windows Serial ({val_name})"
                        ports.append(
                            {
                                "device": dev_s,
                                "description": desc_s,
                                "hwid": str(val_name),
                                "is_mock": False,
                                "score": _score_serial_port(dev_s, desc_s, str(val_name)),
                            }
                        )
        except Exception:  # noqa: BLE001
            pass

    ports.sort(key=lambda item: (-int(item.get("score", 0)), str(item.get("device", ""))))
    ports.append(
        {
            "device": "MOCK://SITL-DEMO",
            "description": "Mô phỏng ArduPilot SITL tích hợp (Test không cần cắm FC)",
            "hwid": "INTERNAL-SIM",
            "is_mock": True,
            "score": -1,
        }
    )
    is_cloud = bool(
        os.environ.get("DSMART_CLOUD_MODE", "") == "1"
        or os.environ.get("RENDER")
        or os.environ.get("RAILWAY_ENVIRONMENT")
    )
    return {
        "ports": ports,
        "recommended_bauds": [57600, 115200, 921600, 38400],
        "pymavlink_available": PYMAVLINK_AVAILABLE,
        "pyserial_available": PYSERIAL_AVAILABLE,
        "cloud_mode": is_cloud,
    }


def _exclusive(fn):
    """Reject overlapping requests instead of queuing stale commands across links."""
    @wraps(fn)
    def run(self, *args, **kwargs):
        if not self._operation.acquire(blocking=False):
            raise RuntimeError("Đang xử lý lệnh MAVLink khác. Hãy kiểm tra lại trạng thái FC.")
        try:
            return fn(self, *args, **kwargs)
        finally:
            self._operation.release()
    return run


def _copter_heartbeat(msg):
    return (getattr(msg, "autopilot", None) == 3  # MAV_AUTOPILOT_ARDUPILOTMEGA
            and getattr(msg, "type", None) in (2, 3, 4, 13, 14, 15, 29, 35)
            and msg.get_srcComponent() == 1 and 0 < msg.get_srcSystem() < 255)


class ArduPilotMavlinkService:
    """Thread-safe MAVLink controller and telemetry store for ArduPilot FCs."""

    def __init__(self) -> None:
        self._state_lock = threading.RLock()
        self._operation = threading.RLock()
        self._updates = threading.Condition(self._state_lock)
        self._last_hb_mono = self._last_fix_mono = self._last_seq_mono = 0.0
        self._tx_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None
        self._conn: Any = None

        # Pending synchronous acks resolved exclusively by _mavlink_reader_loop
        self._pending_cmd_lock = threading.Lock()
        self._pending_cmd_id: Optional[int] = None
        self._pending_cmd_result: Optional[int] = None
        self._pending_cmd_event = threading.Event()

        self._mission_lock = threading.Lock()
        self._pending_mission_items: List[Dict[str, Any]] = []
        self._mission_ack_result: Optional[int] = None
        self._mission_ack_event = threading.Event()
        self._mission_dl_lock = threading.Lock()
        self._mission_downloading: bool = False
        self._mission_dl_expected_count: Optional[int] = None
        self._mission_dl_count_event = threading.Event()
        self._mission_dl_items: Dict[int, Dict[str, Any]] = {}
        self._mission_dl_item_event = threading.Event()

        # GCS operator preferences preserved across reconnects
        self._observer_only: bool = False
        self._vehicle_name: str = "D-SMART UAV-01"
        self._vehicle_type: str = "Quadcopter"

        # Mock flight simulation internal state
        self._mock_target: Optional[Tuple[float, float, float]] = None
        self._mock_mission_idx: int = 0
        self._mock_auto_rtl: bool = True

        # GPS / GCS heartbeat tracking for real FC links
        self._connected_mono_ts: float = 0.0
        self._last_gcs_hb_ts: float = 0.0
        self._last_alt_ts = self._last_global_pos_ts = 0.0
        self._last_gps_raw_ts: float = 0.0
        self._last_stream_req_ts: float = 0.0
        self._mission_uploading: bool = False
        self._lap_reported_for_mission: bool = False
        self._on_lap_start_cb: Any = None
        self._on_lap_complete_cb: Any = None

        self._state: Dict[str, Any] = self._build_initial_state()
        self._last_prearm_sys = 0.0
        self._status_log: deque[Dict[str, Any]] = deque(maxlen=50)

    def set_patrol_callbacks(self, on_lap_start: Any = None, on_lap_complete: Any = None) -> None:
        self._on_lap_start_cb = on_lap_start
        self._on_lap_complete_cb = on_lap_complete

    def _emit_lap_start(self, reason: str) -> None:
        cb = self._on_lap_start_cb
        if callable(cb):
            try:
                cb(reason)
            except Exception:  # noqa: BLE001
                pass

    def _emit_lap_complete(self, reason: str) -> None:
        cb = self._on_lap_complete_cb
        if callable(cb):
            try:
                cb(reason, self.get_state())
            except Exception:  # noqa: BLE001
                pass

    @staticmethod
    def _build_initial_state() -> Dict[str, Any]:
        return {
            "connected": False,
            "is_mock": False,
            "port": "",
            "baud": 57600,
            "link_alive": False,
            "armed": False,
            "flight_mode": "UNKNOWN",
            "mav_type": 0,
            "system_status": 0,
            "target_system": 1,
            "target_component": 1,
            "lat": 0.0,
            "lon": 0.0,
            "alt_msl_m": 0.0,
            "alt_rel_m": 0.0,
            "home_lat": 0.0,
            "home_lon": 0.0,
            "home_alt_m": 0.0,
            "heading_deg": 0.0,
            "roll_deg": 0.0,
            "pitch_deg": 0.0,
            "yaw_deg": 0.0,
            "groundspeed_ms": 0.0,
            "airspeed_ms": 0.0,
            "climb_ms": 0.0,
            "throttle_pct": 0,
            "battery_v": 0.0,
            "battery_a": 0.0,
            "battery_pct": -1,
            "gps_fix_type": 0,
            "gps_fix_label": "No GPS",
            "satellites": 0,
            "eph_hdop": 99.9,
            "gps_ready": False,
            "last_heartbeat_ts": 0.0,
            "flight_path": [],
            "mission_waypoints": [],
            "mission_active": False,
            "mission_current_seq": 0,
            "mission_reached_count": 0,
            "mission_completed_count": 0,
            "last_mission_completed_ts": 0.0,
            "last_mission_trigger": "",
            "supported_modes": list(SUPPORTED_MODES),
            "observer_only": False,
            "rc_rssi": 255,
            "vehicle_name": "D-SMART UAV-01",
            "vehicle_type": "Quadcopter",
            "mission_home_item": make_home_item(0.0, 0.0, 0.0),
            "mission_status": "",
            "mission_verified": False,
            "mission_id": "",
            "link_id": "",
            "prearm_health": None,
            "sensor_report": None,
            "gps1_report": None,
            "home_reported": False,
            "radio_low_rate": False,
            "last_error": "",
        }

    def _apply_persistent_prefs_locked(self) -> None:
        self._state["observer_only"] = bool(self._observer_only)
        self._state["vehicle_name"] = self._vehicle_name
        self._state["vehicle_type"] = self._vehicle_type

    def _ensure_control_allowed(self, action: str) -> None:
        if self._observer_only:
            msg = f"👁 CHỈ GIÁM SÁT (Observer-only): đã chặn lệnh {action}."
            self._append_status(msg, severity=4)
            raise PermissionError(msg)

    def set_observer_only(self, enabled: bool) -> Dict[str, Any]:
        flag = bool(enabled)
        with self._state_lock:
            self._observer_only = flag
            self._state["observer_only"] = flag
        if flag:
            with self._mission_lock:
                self._pending_mission_items = []
                self._mission_uploading = False
            self._append_status("👁 Đã bật chế độ CHỈ GIÁM SÁT: mọi lệnh điều khiển MAVLink tới FC đã bị khóa.", severity=4)
        else:
            self._append_status("🔓 Đã tắt chế độ Chỉ giám sát: cho phép gửi lệnh điều khiển tới FC.", severity=6)
        return {"status": "ok", "observer_only": flag, "state": self.get_state()}

    def set_vehicle_profile(
        self,
        vehicle_name: Optional[str] = None,
        vehicle_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        allowed_types = ("Quadcopter", "Fixed-Wing", "VTOL")
        with self._state_lock:
            if vehicle_name is not None:
                clean_name = str(vehicle_name).strip()[:40] or "D-SMART UAV-01"
                self._vehicle_name = clean_name
                self._state["vehicle_name"] = clean_name
            if vehicle_type is not None:
                vtype = str(vehicle_type).strip()
                if vtype not in allowed_types:
                    raise ValueError(f"Loại UAV không hợp lệ. Chọn: {', '.join(allowed_types)}")
                self._vehicle_type = vtype
                self._state["vehicle_type"] = vtype
        self._append_status(f"Cập nhật phương tiện: {self._vehicle_name} ({self._vehicle_type}).", severity=6)
        return {"status": "ok", "state": self.get_state()}

    def _append_status(self, text: str, severity: int = 6) -> None:
        entry = {
            "ts": round(time.time(), 2),
            "severity": int(severity),
            "text": str(text)[:240],
        }
        with self._state_lock:
            self._status_log.append(entry)
            self._updates.notify_all()

    def _recent_prearm_reasons_locked(self, since_ts: float = 0.0, limit: int = 3) -> List[str]:
        cutoff = since_ts if since_ts > 0.0 else (time.time() - 15.0)
        out: List[str] = []
        seen: set[str] = set()
        for entry in reversed(self._status_log):
            if float(entry.get("ts", 0.0)) < cutoff:
                continue
            txt = str(entry.get("text", "") or "").strip()
            if not txt.startswith("[FC]"):
                continue
            low = txt.lower()
            sev = int(entry.get("severity", 6))
            if (re.search(r"\b(?:prearm|arm)\s*:", low) or
                    (sev <= 4 and any(word in low for word in ("gyro", "ekf", "compass", "battery", "throttle", "failsafe", "gps", "safety")))):

                if txt not in seen:
                    seen.add(txt)
                    out.append(txt)
                    if len(out) >= limit:
                        break
        return out

    def _recent_prearm_reasons(self, since_ts: float = 0.0, limit: int = 3) -> List[str]:
        with self._state_lock:
            return self._recent_prearm_reasons_locked(since_ts=since_ts, limit=limit)

    def _reset_state_disconnected(self, keep_error: str = "") -> None:
        with self._state_lock:
            self._state = self._build_initial_state()
            self._apply_persistent_prefs_locked()
            self._state["last_error"] = keep_error
            self._last_prearm_sys = 0.0
            self._status_log.clear()
            self._mock_target = None
            self._mock_mission_idx = 0
            self._last_hb_mono = self._last_fix_mono = self._last_seq_mono = 0.0
            self._connected_mono_ts = 0.0
            self._last_gcs_hb_ts = 0.0
            self._last_alt_ts = self._last_global_pos_ts = 0.0
            self._last_gps_raw_ts = 0.0
            self._last_stream_req_ts = 0.0
            self._mission_uploading = False
            self._mission_downloading = False

    @_exclusive
    def connect(
        self,
        port: str,
        baud: int = 57600,
        display_port: Optional[str] = None,
        heartbeat_timeout_sec: float = 6.0,
        link_id: str = "",
    ) -> Dict[str, Any]:
        port_clean = str(port or "").strip()
        if not port_clean:
            raise ValueError("Chưa chọn cổng COM hoặc địa chỉ MAVLink để kết nối.")
        allowed_port = (
            re.match(r"^MOCK://[A-Za-z0-9._-]{1,40}$", port_clean, re.IGNORECASE)
            or re.match(r"^COM\d{1,3}$", port_clean, re.IGNORECASE)
            or re.match(r"^/dev/tty(?:USB|ACM|S|AMA)\d{1,3}$", port_clean)
            or re.match(r"^(?:udp|udpin|udpout|tcp|tcpin):[A-Za-z0-9._-]{1,128}:\d{1,5}$", port_clean, re.IGNORECASE)
        )
        if not allowed_port:
            raise ValueError("Định dạng cổng COM / MAVLink không hợp lệ hoặc không được phép.")
        baud_int = int(baud or 57600)
        if baud_int <= 0:
            raise ValueError("Baudrate phải là số nguyên dương.")

        if self._state["connected"] and not self._state["is_mock"]:
            raise RuntimeError("Đã có FC đang kết nối. Hãy ngắt liên kết cũ trước khi đổi thiết bị.")
        self.disconnect(silent=True)

        if port_clean.lower().startswith("mock"):
            return self._connect_mock(port_clean, baud_int)

        if not PYMAVLINK_AVAILABLE or mavutil is None:
            raise RuntimeError("Thiếu thư viện pymavlink. Hãy cài bằng: pip install pymavlink pyserial")

        try:
            conn = mavutil.mavlink_connection(
                port_clean,
                baud=baud_int,
                source_system=255,
                source_component=190,
            )
        except PermissionError as exc:
            raise RuntimeError(
                f"Không mở được cổng {port_clean} (cổng đang bị chiếm dụng bởi Mission Planner / QGroundControl). "
                "Hãy đóng phần mềm đó hoặc kết nối qua UDP: udp:127.0.0.1:14550."
            ) from exc
        except Exception as exc:  # noqa: BLE001
            msg = str(exc)
            if "access is denied" in msg.lower() or "permission" in msg.lower():
                raise RuntimeError(
                    f"Cổng {port_clean} đang bị phần mềm khác chiếm (Access Denied). "
                    "Hãy đóng Mission Planner / QGC hoặc chuyển sang udp:127.0.0.1:14550."
                ) from exc
            raise RuntimeError(f"Lỗi mở cổng MAVLink '{port_clean}': {msg}") from exc

        if link_id and port_clean.startswith("tcp:127.0.0.1:"):
            # A WebSocket bridge has no TCP reconnect target. Stop pymavlink's tight EOF loop.
            def bridge_closed():
                raise EOFError("Cầu MAVLink đã đóng.")
            conn.handle_eof = bridge_closed
            conn.handle_disconnect = bridge_closed

        # Wait for a non-GCS HEARTBEAT (6s local, up to 12s for wireless bridges)
        hb = None
        hb_wait = max(2.0, min(15.0, float(heartbeat_timeout_sec or 6.0)))
        deadline = time.monotonic() + hb_wait
        try:
            while time.monotonic() < deadline:
                remain = max(0.1, deadline - time.monotonic())
                msg = conn.recv_match(type="HEARTBEAT", blocking=True, timeout=min(1.0, remain))
                if msg is None:
                    continue
                if not _copter_heartbeat(msg):
                    continue
                hb = msg
                break
        except Exception as exc:  # noqa: BLE001
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
            raise RuntimeError(f"Lỗi khi chờ HEARTBEAT từ FC trên {port_clean}: {exc}") from exc

        if hb is None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
            raise RuntimeError(
                f"Không nhận được HEARTBEAT từ ArduCopter (component 1) trên {port_clean} (baud {baud_int}). "
                "Kiểm tra lại baudrate (57600 cho SiK Telemetry, 115200 cho USB), dây TX/RX hoặc nguồn FC."
            )

        shown_port = str(display_port or port_clean).strip() or port_clean
        with self._state_lock:
            self._conn = conn
            self._state = self._build_initial_state()
            self._apply_persistent_prefs_locked()
            self._state["connected"] = True
            self._state["is_mock"] = False
            self._state["link_id"] = link_id or secrets.token_hex(12)
            self._state["port"] = shown_port
            self._state["radio_low_rate"] = shown_port == "WEBSERIAL://LORA"
            self._state["baud"] = baud_int
            src_sys = int(getattr(hb, "get_srcSystem", lambda: 1)() or conn.target_system or 1)
            src_comp = int(getattr(hb, "get_srcComponent", lambda: 1)() or conn.target_component or 1)
            conn.target_system = src_sys
            conn.target_component = src_comp
            self._state["link_alive"] = True
            self._state["target_system"] = src_sys
            self._state["target_component"] = src_comp
            self._apply_heartbeat_msg(hb)

        now_mono = time.monotonic()
        self._connected_mono_ts = now_mono
        self._last_gcs_hb_ts = 0.0
        self._last_alt_ts = self._last_global_pos_ts = 0.0
        self._last_gps_raw_ts = 0.0
        self._last_stream_req_ts = now_mono
        if not self._observer_only:
            self._request_telemetry_streams(conn)
            self._append_status(
                f"Đã kết nối ArduPilot trên {shown_port} @ {baud_int} baud (sys={self._state['target_system']}).",
                severity=6,
            )
        else:
            self._append_status(
                f"👁 Đã kết nối {shown_port} ở chế độ CHỈ GIÁM SÁT (receive-only, không gửi lệnh).",
                severity=4,
            )

        self._stop_event.clear()
        self._worker_thread = threading.Thread(
            target=self._mavlink_reader_loop,
            name="ardupilot-mavlink-reader",
            daemon=True,
        )
        self._worker_thread.start()
        return self.get_state()

    def _connect_mock(self, port_label: str, baud_int: int) -> Dict[str, Any]:
        with self._state_lock:
            self._conn = None
            self._state = self._build_initial_state()
            self._apply_persistent_prefs_locked()
            self._state["connected"] = True
            self._state["is_mock"] = True
            self._state["link_id"] = secrets.token_hex(12)
            self._state["port"] = port_label
            self._state["baud"] = baud_int
            self._state["link_alive"] = True
            self._state["armed"] = False
            self._state["flight_mode"] = "LOITER"
            self._state["lat"] = DEFAULT_HOME[0]
            self._state["lon"] = DEFAULT_HOME[1]
            self._state["home_lat"] = DEFAULT_HOME[0]
            self._state["home_lon"] = DEFAULT_HOME[1]
            self._state["home_alt_m"] = 12.0
            self._state["alt_msl_m"] = 12.0
            self._state["alt_rel_m"] = 0.0
            self._state["battery_v"] = 16.4
            self._state["battery_a"] = 1.2
            self._state["battery_pct"] = 96
            self._state["gps_fix_type"] = 3
            self._state["gps_fix_label"] = GPS_FIX_LABELS[3]
            self._state["satellites"] = 14
            self._state["eph_hdop"] = 0.72
            self._state["heading_deg"] = 45.0
            self._state["yaw_deg"] = 45.0
            self._state["gps_ready"] = True
            self._state["last_heartbeat_ts"] = time.time()
            self._state["flight_path"] = [[DEFAULT_HOME[0], DEFAULT_HOME[1]]]
            self._mock_target = None
            self._mock_mission_idx = 0

        self._append_status("Đã khởi chạy ArduPilot MOCK://SITL-DEMO (GPS 3D Fix • 14 vệ tinh).", severity=6)
        self._stop_event.clear()
        self._worker_thread = threading.Thread(
            target=self._mock_loop,
            name="ardupilot-mock-sitl",
            daemon=True,
        )
        self._worker_thread.start()
        return self.get_state()

    def disconnect(self, silent: bool = False) -> Dict[str, Any]:
        self._stop_event.set()
        worker = self._worker_thread
        if worker is not None and worker.is_alive() and worker is not threading.current_thread():
            worker.join(timeout=1.5)
        self._worker_thread = None

        with self._tx_lock:
            conn = self._conn
            self._conn = None
            if conn is not None:
                try:
                    conn.close()
                except Exception:  # noqa: BLE001
                    pass

        self._reset_state_disconnected()
        if not silent:
            self._append_status("Đã ngắt kết nối ArduPilot.", severity=6)
        return self.get_state()

    def _send_gcs_heartbeat(self, conn: Any) -> None:
        if conn is None or mavutil is None:
            return
        try:
            with self._tx_lock:
                conn.mav.heartbeat_send(
                    mavutil.mavlink.MAV_TYPE_GCS,
                    mavutil.mavlink.MAV_AUTOPILOT_INVALID,
                    0,
                    0,
                    mavutil.mavlink.MAV_STATE_ACTIVE,
                )
        except Exception:  # noqa: BLE001
            pass

    def _request_telemetry_streams(self, conn: Any) -> None:
        # A transparent narrowband modem must not be flooded with ALL + attitude requests.
        # Respect the rates configured by the pilot on the FC. Keep the GCS heartbeat.
        if self._state.get("radio_low_rate"):
            return
        try:
            with self._tx_lock:
                t_sys = int(self._state.get("target_system", 1))
                t_comp = int(self._state.get("target_component", 1))
                for stream_id in (
                    mavutil.mavlink.MAV_DATA_STREAM_ALL,
                    mavutil.mavlink.MAV_DATA_STREAM_POSITION,
                    mavutil.mavlink.MAV_DATA_STREAM_EXTENDED_STATUS,
                ):
                    conn.mav.request_data_stream_send(
                        t_sys,
                        t_comp,
                        stream_id,
                        4,
                        1,
                    )
                    time.sleep(0.01)
                # Explicit message intervals in microseconds for reliable ArduCopter streaming
                gps2_raw_id = getattr(mavutil.mavlink, "MAVLINK_MSG_ID_GPS2_RAW", 124)
                msg_rates = (
                    (mavutil.mavlink.MAVLINK_MSG_ID_ATTITUDE, 100_000),  # 10 Hz
                    (mavutil.mavlink.MAVLINK_MSG_ID_GLOBAL_POSITION_INT, 200_000),  # 5 Hz
                    (mavutil.mavlink.MAVLINK_MSG_ID_VFR_HUD, 200_000),  # 5 Hz
                    (mavutil.mavlink.MAVLINK_MSG_ID_SYS_STATUS, 500_000),  # 2 Hz
                    (mavutil.mavlink.MAVLINK_MSG_ID_GPS_RAW_INT, 500_000),  # 2 Hz
                    (gps2_raw_id, 1_000_000),  # 1 Hz
                    (mavutil.mavlink.MAVLINK_MSG_ID_HOME_POSITION, 1_000_000),  # 1 Hz
                )
                for msg_id, interval_us in msg_rates:
                    conn.mav.command_long_send(
                        t_sys,
                        t_comp,
                        mavutil.mavlink.MAV_CMD_SET_MESSAGE_INTERVAL,
                        0,
                        float(msg_id),
                        float(interval_us),
                        0,
                        0,
                        0,
                        0,
                        0,
                    )
                    time.sleep(0.01)
        except Exception:  # noqa: BLE001
            pass

    def _apply_heartbeat_msg(self, msg: Any) -> Tuple[Optional[str], Optional[str]]:
        base_mode = int(getattr(msg, "base_mode", 0))
        armed_flag = bool(base_mode & 128)  # MAV_MODE_FLAG_SAFETY_ARMED
        mode_name = "UNKNOWN"
        if mavutil is not None:
            try:
                mode_name = str(mavutil.mode_string_v10(msg) or "UNKNOWN")
            except Exception:  # noqa: BLE001
                mode_name = "UNKNOWN"
        prev_mode = str(self._state.get("flight_mode", "UNKNOWN"))
        prev_armed = bool(self._state.get("armed", False))
        if armed_flag != prev_armed:
            self._last_prearm_sys = 0.0
        self._state["armed"] = armed_flag
        self._state["flight_mode"] = mode_name
        self._state["mav_type"] = int(getattr(msg, "type", 0))
        self._state["system_status"] = int(getattr(msg, "system_status", 0))
        self._last_hb_mono = time.monotonic()
        self._state["last_heartbeat_ts"] = time.time()
        self._state["link_alive"] = True
        self._updates.notify_all()

        start_reason: Optional[str] = None
        complete_reason: Optional[str] = None
        if armed_flag and mode_name == "AUTO" and (prev_mode != "AUTO" or not prev_armed):
            self._state["mission_reached_count"] = 0
            self._state["mission_active"] = True
            self._lap_reported_for_mission = False
            start_reason = "ARDUPILOT_AUTO_START"
        elif self._state.get("mission_active") and not self._lap_reported_for_mission:
            if prev_mode == "AUTO" and mode_name in ("RTL", "LOITER", "LAND") and (
                int(self._state.get("mission_reached_count", 0)) > 0 or len(self._state.get("flight_path", [])) >= 3
            ):
                complete_reason = f"ARDUPILOT_AUTO_TO_{mode_name}"
            elif prev_armed and not armed_flag:
                complete_reason = "ARDUPILOT_LAND_DISARMED"
            if complete_reason is not None:
                self._lap_reported_for_mission = True
                self._state["mission_active"] = False
                self._state["mission_completed_count"] = int(self._state.get("mission_completed_count", 0)) + 1
                self._state["last_mission_completed_ts"] = time.time()
                self._state["last_mission_trigger"] = complete_reason
        if not armed_flag or mode_name != "AUTO":
            if prev_mode == "AUTO" and prev_armed:
                self._invalidate_mission_locked()
            self._state["mission_active"] = False
        return start_reason, complete_reason

    def _append_path_point_locked(self, lat: float, lon: float) -> None:
        if not (math.isfinite(lat) and math.isfinite(lon)):
            return
        if abs(lat) < 0.0001 and abs(lon) < 0.0001:
            return
        path: List[List[float]] = self._state["flight_path"]
        if path:
            last_lat, last_lon = path[-1]
            if _haversine_m(last_lat, last_lon, lat, lon) < 1.5:
                return
        path.append([round(lat, 7), round(lon, 7)])
        if len(path) > 400:
            del path[: len(path) - 400]

    def _handle_mavlink_message(self, msg: Any) -> None:
        mtype = msg.get_type()
        if mtype == "BAD_DATA":
            return
        if hasattr(msg, "get_srcSystem") and (
            msg.get_srcSystem() != self._state["target_system"]
            or msg.get_srcComponent() != self._state["target_component"]
        ):
            return
        if mtype == "COMMAND_ACK" or mtype.startswith("MISSION_"):
            if (getattr(msg, "target_system", 0) not in (0, 255)
                    or getattr(msg, "target_component", 0) not in (0, 190)
                    or getattr(msg, "mission_type", 0) != 0):
                return
        if mtype == "HEARTBEAT":
            if not _copter_heartbeat(msg):
                return
            with self._state_lock:
                start_reason, complete_reason = self._apply_heartbeat_msg(msg)
            if start_reason:
                self._emit_lap_start(start_reason)
            if complete_reason:
                self._append_status(f"[FC] Hoàn thành vòng bay ({complete_reason}) — Tổng hợp báo cáo về Web.", severity=6)
                self._emit_lap_complete(complete_reason)
            return

        if mtype == "ATTITUDE":
            roll = math.degrees(_safe_float(getattr(msg, "roll", 0.0)))
            pitch = math.degrees(_safe_float(getattr(msg, "pitch", 0.0)))
            yaw = (math.degrees(_safe_float(getattr(msg, "yaw", 0.0))) + 360.0) % 360.0
            with self._state_lock:
                self._state["roll_deg"] = round(roll, 2)
                self._state["pitch_deg"] = round(pitch, 2)
                self._state["yaw_deg"] = round(yaw, 2)
            return

        if mtype == "GLOBAL_POSITION_INT":
            lat = _safe_float(getattr(msg, "lat", 0)) / 1e7
            lon = _safe_float(getattr(msg, "lon", 0)) / 1e7
            alt_msl = _safe_float(getattr(msg, "alt", 0)) / 1000.0
            alt_rel = _safe_float(getattr(msg, "relative_alt", 0)) / 1000.0
            hdg_raw = int(getattr(msg, "hdg", 65535))
            has_pos = abs(lat) > 0.0001 or abs(lon) > 0.0001
            self._last_global_pos_ts = time.monotonic() if has_pos else 0.0
            with self._state_lock:
                if has_pos:
                    self._state["lat"] = round(lat, 7)
                    self._state["lon"] = round(lon, 7)
                    if abs(self._state["home_lat"]) < 0.0001 and abs(self._state["home_lon"]) < 0.0001:
                        self._state["home_lat"] = round(lat, 7)
                        self._state["home_lon"] = round(lon, 7)
                    self._append_path_point_locked(lat, lon)
                self._last_alt_ts = time.monotonic() if all(
                    isinstance(getattr(msg, key, None), int) for key in ("alt", "relative_alt")
                ) else 0.0
                self._state["alt_msl_m"] = round(alt_msl, 2)
                self._state["alt_rel_m"] = round(alt_rel, 2)
                if 0 <= hdg_raw < 36000:
                    self._state["heading_deg"] = round(hdg_raw / 100.0, 1)
                self._state["gps_ready"] = bool(int(self._state.get("gps_fix_type", 0)) >= 3)
            return

        if mtype == "VFR_HUD":
            air = _safe_float(getattr(msg, "airspeed", 0.0))
            gnd = _safe_float(getattr(msg, "groundspeed", 0.0))
            hdg = int(getattr(msg, "heading", 0))
            thr = int(getattr(msg, "throttle", 0))
            climb = _safe_float(getattr(msg, "climb", 0.0))
            with self._state_lock:
                self._state["airspeed_ms"] = round(air, 2)
                self._state["groundspeed_ms"] = round(gnd, 2)
                self._state["heading_deg"] = float(hdg % 360)
                self._state["throttle_pct"] = max(0, min(100, thr))
                self._state["climb_ms"] = round(climb, 2)
            return

        if mtype == "SYS_STATUS":
            mv = int(getattr(msg, "voltage_battery", 0))
            ca = int(getattr(msg, "current_battery", -1))
            rem = int(getattr(msg, "battery_remaining", -1))
            with self._state_lock:
                bit = 1 << 28  # MAV_SYS_STATUS_PREARM_CHECK
                present = int(getattr(msg, "onboard_control_sensors_present", 0))
                enabled = int(getattr(msg, "onboard_control_sensors_enabled", 0))
                health = int(getattr(msg, "onboard_control_sensors_health", 0))
                self._state["prearm_health"] = bool(health & bit) if present & enabled & bit else None
                def sensor(mask):
                    return bool(health & mask) if present & enabled & mask else None

                self._state["sensor_report"] = {
                    "compass": sensor(4), "rc": sensor(65536), "battery": sensor(33554432),
                    "volts": round(mv / 1000.0, 3) if 0 < mv < 65535 else None,
                }
                self._last_prearm_sys = time.monotonic()
                if mv > 0 and mv != 65535:
                    self._state["battery_v"] = round(mv / 1000.0, 2)
                if ca >= 0:
                    self._state["battery_a"] = round(ca / 100.0, 2)
                if 0 <= rem <= 100:
                    self._state["battery_pct"] = rem
            return

        if mtype in ("GPS_RAW_INT", "GPS2_RAW"):
            fix_t = int(getattr(msg, "fix_type", 0))
            sats = int(getattr(msg, "satellites_visible", 0))
            eph = int(getattr(msg, "eph", 65535))
            raw_lat = _safe_float(getattr(msg, "lat", 0)) / 1e7
            raw_lon = _safe_float(getattr(msg, "lon", 0)) / 1e7
            raw_alt = _safe_float(getattr(msg, "alt", 0)) / 1000.0
            now_mono = time.monotonic()
            with self._state_lock:
                if mtype == "GPS_RAW_INT":
                    self._last_gps_raw_ts = now_mono
                    self._state["gps1_report"] = {
                        "fix": GPS_FIX_LABELS.get(fix_t, f"Fix {fix_t}"),
                        "sat": sats if 0 <= sats < 255 else None,
                        "hdop": round(eph / 100, 2) if 0 < eph < 65535 else None,
                    }
                if mtype == "GPS2_RAW":
                    gps1_stale = self._last_gps_raw_ts == 0.0 or (now_mono - self._last_gps_raw_ts) > 3.0
                    cur_fix = int(self._state.get("gps_fix_type", 0))
                    if not gps1_stale and fix_t <= cur_fix:
                        return
                self._last_fix_mono = now_mono
                self._state["gps_fix_type"] = fix_t
                self._state["gps_fix_label"] = GPS_FIX_LABELS.get(fix_t, f"Fix {fix_t}")
                self._state["satellites"] = sats if sats != 255 else 0
                if 0 < eph < 65535:
                    self._state["eph_hdop"] = round(eph / 100.0, 2)
                self._state["gps_ready"] = bool(fix_t >= 3)
                # Fallback to raw GPS coordinates if EKF GLOBAL_POSITION_INT is not arriving yet
                no_recent_gpi = self._last_global_pos_ts == 0.0 or (now_mono - self._last_global_pos_ts) > 2.5
                if fix_t >= 2 and no_recent_gpi and (abs(raw_lat) > 0.0001 or abs(raw_lon) > 0.0001):
                    self._state["lat"] = round(raw_lat, 7)
                    self._state["lon"] = round(raw_lon, 7)
                    if raw_alt != 0.0:
                        self._state["alt_msl_m"] = round(raw_alt, 2)
                    if abs(self._state["home_lat"]) < 0.0001 and abs(self._state["home_lon"]) < 0.0001:
                        self._state["home_lat"] = round(raw_lat, 7)
                        self._state["home_lon"] = round(raw_lon, 7)
                    self._append_path_point_locked(raw_lat, raw_lon)
            return

        if mtype in ("HOME_POSITION", "GPS_GLOBAL_ORIGIN"):
            hlat = _safe_float(getattr(msg, "latitude", 0)) / 1e7
            hlon = _safe_float(getattr(msg, "longitude", 0)) / 1e7
            halt = _safe_float(getattr(msg, "altitude", 0)) / 1000.0
            if abs(hlat) > 0.0001 or abs(hlon) > 0.0001:
                with self._state_lock:
                    if mtype == "HOME_POSITION":
                        self._state["home_reported"] = True
                    if mtype == "GPS_GLOBAL_ORIGIN" and (
                        abs(self._state["home_lat"]) > 0.0001 or abs(self._state["home_lon"]) > 0.0001
                    ):
                        return
                    self._state["home_lat"] = round(hlat, 7)
                    self._state["home_lon"] = round(hlon, 7)
                    self._state["home_alt_m"] = round(halt, 2)
            return

        if mtype == "STATUSTEXT":
            raw_txt = getattr(msg, "text", "")
            if isinstance(raw_txt, bytes):
                raw_txt = raw_txt.decode("utf-8", errors="ignore")
            txt = str(raw_txt).rstrip("\x00 ").strip()
            if txt:
                self._append_status(f"[FC] {txt}", severity=int(getattr(msg, "severity", 6)))
            return

        if mtype == "COMMAND_ACK":
            cmd_id = int(getattr(msg, "command", -1))
            res = int(getattr(msg, "result", -1))
            with self._pending_cmd_lock:
                if self._pending_cmd_id == cmd_id and res != 5:
                    self._pending_cmd_result = res
                    self._pending_cmd_event.set()
            return

        if mtype in ("MISSION_REQUEST", "MISSION_REQUEST_INT"):
            seq = int(getattr(msg, "seq", -1))
            self._handle_mission_request(seq, use_int=(mtype == "MISSION_REQUEST_INT"))
            return

        if mtype == "MISSION_ACK":
            res = int(getattr(msg, "type", -1))
            with self._mission_lock:
                if not self._mission_uploading:
                    return
                self._mission_ack_result = res
                self._mission_ack_event.set()
            return

        if mtype == "RC_CHANNELS":
            rssi_val = int(getattr(msg, "rssi", 255))
            with self._state_lock:
                self._state["rc_rssi"] = rssi_val
            return

        if mtype == "MISSION_COUNT":
            cnt = int(getattr(msg, "count", 0))
            with self._mission_dl_lock:
                if self._mission_downloading:
                    self._mission_dl_expected_count = cnt
                    self._mission_dl_count_event.set()
            return

        if mtype in ("MISSION_ITEM", "MISSION_ITEM_INT"):
            rseq = int(getattr(msg, "seq", -1))
            is_int_item = mtype == "MISSION_ITEM_INT"
            lat_raw = _safe_float(getattr(msg, "x", 0.0))
            lon_raw = _safe_float(getattr(msg, "y", 0.0))
            item_dict = {
                "seq": rseq,
                "current": int(getattr(msg, "current", 0)),
                "frame": int(getattr(msg, "frame", MAV_FRAME_GLOBAL_RELATIVE_ALT)),
                "cmd": int(getattr(msg, "command", MAV_CMD_NAV_WAYPOINT)),
                "p1": _safe_float(getattr(msg, "param1", 0.0)),
                "p2": _safe_float(getattr(msg, "param2", 0.0)),
                "p3": _safe_float(getattr(msg, "param3", 0.0)),
                "p4": _safe_float(getattr(msg, "param4", 0.0)),
                "lat": (lat_raw / 1e7 if is_int_item else lat_raw),
                "lon": (lon_raw / 1e7 if is_int_item else lon_raw),
                "alt": _safe_float(getattr(msg, "z", 0.0)),
                "autocontinue": int(getattr(msg, "autocontinue", 1)),
            }
            with self._mission_dl_lock:
                if self._mission_downloading and rseq >= 0:
                    self._mission_dl_items[rseq] = item_dict
                    self._mission_dl_item_event.set()
            return

        if mtype == "MISSION_CURRENT":
            seq = int(getattr(msg, "seq", 0))
            changed = False
            with self._state_lock:
                if int(self._state.get("mission_current_seq", -1)) != seq:
                    changed = True
                self._state["mission_current_seq"] = seq
                self._last_seq_mono = time.monotonic()
                self._updates.notify_all()
            if changed:
                self._append_status(f"[FC] MISSION_CURRENT seq={seq}", severity=6)
            return

        if mtype == "MISSION_ITEM_REACHED":
            seq = int(getattr(msg, "seq", -1))
            emit_complete = False
            with self._state_lock:
                self._state["mission_reached_count"] = int(self._state.get("mission_reached_count", 0)) + 1
                self._state["mission_current_seq"] = seq
                wp_cnt = len(self._state.get("mission_waypoints", []))
                if (
                    self._state.get("mission_active")
                    and not self._lap_reported_for_mission
                    and wp_cnt > 0
                    and seq >= wp_cnt
                ):
                    self._lap_reported_for_mission = True
                    self._state["mission_active"] = False
                    self._invalidate_mission_locked()
                    self._state["mission_completed_count"] = int(self._state.get("mission_completed_count", 0)) + 1
                    self._state["last_mission_completed_ts"] = time.time()
                    self._state["last_mission_trigger"] = "ARDUPILOT_MISSION_COMPLETE"
                    emit_complete = True
            self._append_status(f"[FC] MISSION_ITEM_REACHED seq={seq}", severity=6)
            if emit_complete:
                self._append_status("[FC] Đã hoàn thành toàn bộ Waypoint vòng bay — Tổng hợp báo cáo về Web.", severity=6)
                self._emit_lap_complete("ARDUPILOT_MISSION_COMPLETE")
            return

    def _handle_mission_request(self, seq: int, use_int: bool = True) -> None:
        with self._mission_lock:
            if not self._mission_uploading or self._observer_only or seq < 0 or seq >= len(self._pending_mission_items):
                return
            item = dict(self._pending_mission_items[seq])
        conn = self._conn
        if conn is None or mavutil is None:
            return
        try:
            with self._tx_lock:
                t_sys = int(self._state.get("target_system", 1))
                t_comp = int(self._state.get("target_component", 1))
                if use_int:
                    conn.mav.mission_item_int_send(
                        t_sys,
                        t_comp,
                        seq,
                        int(item["frame"]),
                        int(item["command"]),
                        int(item["current"]),
                        int(item["autocontinue"]),
                        float(item["p1"]),
                        float(item["p2"]),
                        float(item["p3"]),
                        float(item["p4"]),
                        int(item["x"]),
                        int(item["y"]),
                        float(item["z"]),
                        mavutil.mavlink.MAV_MISSION_TYPE_MISSION,
                    )
                else:
                    frame_float = (
                        mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT
                        if int(item["frame"]) == mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT
                        else int(item["frame"])
                    )
                    conn.mav.mission_item_send(
                        t_sys,
                        t_comp,
                        seq,
                        frame_float,
                        int(item["command"]),
                        int(item["current"]),
                        int(item["autocontinue"]),
                        float(item["p1"]),
                        float(item["p2"]),
                        float(item["p3"]),
                        float(item["p4"]),
                        float(item.get("lat", item["x"] / 1e7)),
                        float(item.get("lon", item["y"] / 1e7)),
                        float(item["z"]),
                        mavutil.mavlink.MAV_MISSION_TYPE_MISSION,
                    )
        except Exception as exc:  # noqa: BLE001
            self._append_status(f"Lỗi gửi Mission Item #{seq}: {exc}", severity=3)

    def _mavlink_reader_loop(self) -> None:
        while not self._stop_event.is_set():
            conn = self._conn
            if conn is None:
                break
            try:
                now_mono = time.monotonic()
                if not self._observer_only:
                    if now_mono - self._last_gcs_hb_ts >= 1.0:
                        self._last_gcs_hb_ts = now_mono
                        self._send_gcs_heartbeat(conn)
                    if (
                        self._connected_mono_ts > 0
                        and (now_mono - self._connected_mono_ts) >= 6.0
                        and self._last_gps_raw_ts == 0.0
                        and (now_mono - self._last_stream_req_ts) >= 6.0
                    ):
                        self._last_stream_req_ts = now_mono
                        self._request_telemetry_streams(conn)
                msg = conn.recv_match(blocking=True, timeout=0.25)
                if msg is not None:
                    self._handle_mavlink_message(msg)
                with self._state_lock:
                    self._state["link_alive"] = time.monotonic() - self._last_hb_mono <= 4.0
                    if not self._state["link_alive"]:
                        self._invalidate_mission_locked()
            except EOFError:
                if self._conn is conn and not self._stop_event.is_set():
                    self.disconnect(silent=True)
                break
            except Exception as exc:  # noqa: BLE001
                with self._state_lock:
                    self._state["last_error"] = str(exc)[:200]
                    self._state["link_alive"] = False
                self._append_status(f"Lỗi đọc cổng MAVLink: {exc}", severity=3)
                time.sleep(0.5)

    def _mock_loop(self) -> None:
        dt = 0.1
        t0 = time.monotonic()
        while not self._stop_event.is_set():
            time.sleep(dt)
            elapsed = time.monotonic() - t0
            with self._state_lock:
                if not self._state["connected"] or not self._state["is_mock"]:
                    break
                self._state["last_heartbeat_ts"] = time.time()
                self._state["link_alive"] = True
                armed = bool(self._state["armed"])
                mode = str(self._state["flight_mode"])
                lat = float(self._state["lat"])
                lon = float(self._state["lon"])
                alt = float(self._state["alt_rel_m"])
                hlat = float(self._state["home_lat"])
                hlon = float(self._state["home_lon"])
                hdg = float(self._state["heading_deg"])

                target_alt = alt
                vn_ms = 0.0
                ve_ms = 0.0
                climb = 0.0
                roll = 0.4 * math.sin(elapsed * 1.4)
                pitch = 0.4 * math.cos(elapsed * 1.1)
                thr = 0
                emit_mock_lap_complete = False

                if armed:
                    thr = 52
                    if mode == "LAND":
                        if self._mock_target is not None:
                            tlat, tlon, _ = self._mock_target
                            dist_land = _haversine_m(lat, lon, tlat, tlon)
                            if dist_land > 1.2:
                                brg = _bearing_deg(lat, lon, tlat, tlon)
                                hdg = brg
                                spd = min(4.5, max(1.0, dist_land * 0.7))
                                vn_ms = spd * math.cos(math.radians(brg))
                                ve_ms = spd * math.sin(math.radians(brg))
                                lat, lon = _move_lat_lon(lat, lon, vn_ms, ve_ms, dt)
                                pitch = -5.0
                        target_alt = 0.0
                        climb = max(-1.8, -alt * 0.9)
                        alt = max(0.0, alt + climb * dt)
                        if alt <= 0.08:
                            alt = 0.0
                            climb = 0.0
                            self._state["armed"] = False
                            self._mock_target = None
                            thr = 0
                            self._append_status("[MOCK] Đã chạm đất và tự động DISARM.", severity=6)
                    elif mode == "RTL":
                        dist = _haversine_m(lat, lon, hlat, hlon)
                        if dist > 1.2:
                            alt_cruise = max(alt, 15.0)
                            climb = max(-1.5, min(2.0, (alt_cruise - alt) * 0.9))
                            alt = max(0.0, alt + climb * dt)
                            brg = _bearing_deg(lat, lon, hlat, hlon)
                            hdg = brg
                            spd = min(5.5, dist * 0.8)
                            vn_ms = spd * math.cos(math.radians(brg))
                            ve_ms = spd * math.sin(math.radians(brg))
                            lat, lon = _move_lat_lon(lat, lon, vn_ms, ve_ms, dt)
                            pitch = -7.5
                        else:
                            climb = max(-1.5, -alt * 0.8)
                            alt = max(0.0, alt + climb * dt)
                            if alt <= 0.08:
                                alt = 0.0
                                climb = 0.0
                                self._state["armed"] = False
                                thr = 0
                                self._append_status("[MOCK] RTL về Home & DISARM thành công.", severity=6)
                    elif mode == "AUTO" and self._state["mission_waypoints"]:
                        wps = self._state["mission_waypoints"]
                        if self._mock_mission_idx >= len(wps):
                            if not self._lap_reported_for_mission:
                                self._lap_reported_for_mission = True
                                self._state["mission_active"] = False
                                self._state["mission_completed_count"] = int(self._state.get("mission_completed_count", 0)) + 1
                                self._state["last_mission_completed_ts"] = time.time()
                                self._state["last_mission_trigger"] = "ARDUPILOT_MOCK_MISSION_COMPLETE"
                                self._append_status("[MOCK] Hoàn thành 1 vòng bay — Đang tổng hợp báo cáo bãi đỗ xe về Web!", severity=6)
                                emit_mock_lap_complete = True
                            if self._mock_auto_rtl:
                                self._state["flight_mode"] = "RTL"
                                self._append_status("[MOCK] Hoàn thành Mission -> chuyển RTL.", severity=6)
                            else:
                                self._state["flight_mode"] = "LOITER"
                                self._append_status("[MOCK] Hoàn thành Mission -> giữ vị trí LOITER.", severity=6)
                        else:
                            wp = wps[self._mock_mission_idx]
                            wp_cmd = int(wp.get("cmd", MAV_CMD_NAV_WAYPOINT))
                            wlat = float(wp.get("lat", 0.0))
                            wlon = float(wp.get("lon", 0.0))
                            walt = float(wp.get("alt", 15.0))
                            if wp_cmd == MAV_CMD_NAV_RETURN_TO_LAUNCH:
                                self._append_status(f"[MOCK] Đạt lệnh RTL (seq {self._mock_mission_idx + 1}).", severity=6)
                                self._mock_mission_idx = len(wps)
                                self._state["mission_reached_count"] = self._mock_mission_idx
                                self._state["mission_current_seq"] = self._mock_mission_idx
                                self._state["flight_mode"] = "RTL"
                            elif wp_cmd == MAV_CMD_NAV_TAKEOFF:
                                target_to_alt = max(2.0, walt if walt > 0 else 15.0)
                                climb = max(-2.0, min(2.5, (target_to_alt - alt) * 0.9))
                                alt = max(0.0, alt + climb * dt)
                                if abs(target_to_alt - alt) < 0.8:
                                    self._append_status(f"[MOCK] Đạt TAKEOFF độ cao {target_to_alt:.1f}m.", severity=6)
                                    self._mock_mission_idx += 1
                                    self._state["mission_reached_count"] = self._mock_mission_idx
                                    self._state["mission_current_seq"] = self._mock_mission_idx
                            elif wp_cmd == MAV_CMD_NAV_LAND:
                                if abs(wlat) > 0.0001 or abs(wlon) > 0.0001:
                                    dist = _haversine_m(lat, lon, wlat, wlon)
                                    if dist > 1.2:
                                        brg = _bearing_deg(lat, lon, wlat, wlon)
                                        hdg = brg
                                        spd = min(5.0, max(1.5, dist * 0.7))
                                        vn_ms = spd * math.cos(math.radians(brg))
                                        ve_ms = spd * math.sin(math.radians(brg))
                                        lat, lon = _move_lat_lon(lat, lon, vn_ms, ve_ms, dt)
                                    else:
                                        self._mock_mission_idx += 1
                                        self._state["mission_reached_count"] = self._mock_mission_idx
                                        self._state["mission_current_seq"] = self._mock_mission_idx
                                        self._mock_target = (wlat, wlon, 0.0)
                                        self._state["flight_mode"] = "LAND"
                                else:
                                    self._mock_mission_idx += 1
                                    self._state["mission_reached_count"] = self._mock_mission_idx
                                    self._state["mission_current_seq"] = self._mock_mission_idx
                                    self._state["flight_mode"] = "LAND"
                            else:
                                dist = _haversine_m(lat, lon, wlat, wlon)
                                climb = max(-2.0, min(2.5, (walt - alt) * 0.9))
                                alt = max(0.0, alt + climb * dt)
                                if dist > 1.2:
                                    brg = _bearing_deg(lat, lon, wlat, wlon)
                                    hdg = brg
                                    spd = min(5.0, max(1.5, dist * 0.7))
                                    vn_ms = spd * math.cos(math.radians(brg))
                                    ve_ms = spd * math.sin(math.radians(brg))
                                    lat, lon = _move_lat_lon(lat, lon, vn_ms, ve_ms, dt)
                                    pitch = -6.0
                                elif abs(walt - alt) < 0.8:
                                    self._append_status(
                                        f"[MOCK] Đã đạt Waypoint #{self._mock_mission_idx + 1}.",
                                        severity=6,
                                    )
                                    self._mock_mission_idx += 1
                                    self._state["mission_reached_count"] = self._mock_mission_idx
                                    self._state["mission_current_seq"] = self._mock_mission_idx
                    elif self._mock_target is not None:
                        tlat, tlon, talt = self._mock_target
                        dist = _haversine_m(lat, lon, tlat, tlon)
                        climb = max(-2.0, min(2.5, (talt - alt) * 0.9))
                        alt = max(0.0, alt + climb * dt)
                        if dist > 1.0:
                            brg = _bearing_deg(lat, lon, tlat, tlon)
                            hdg = brg
                            spd = min(5.0, max(1.0, dist * 0.75))
                            vn_ms = spd * math.cos(math.radians(brg))
                            ve_ms = spd * math.sin(math.radians(brg))
                            lat, lon = _move_lat_lon(lat, lon, vn_ms, ve_ms, dt)
                            pitch = -6.2
                        elif abs(talt - alt) < 0.35:
                            self._mock_target = None
                    else:
                        # Subtle hover micro-drift when LOITER/GUIDED
                        lat += 0.0000004 * math.sin(elapsed * 0.5)
                        lon += 0.0000004 * math.cos(elapsed * 0.4)

                gnd_spd = math.hypot(vn_ms, ve_ms)
                drain_a = 14.5 + gnd_spd * 1.4 if self._state["armed"] else 0.9
                bat_v = max(13.2, float(self._state["battery_v"]) - (0.0003 if self._state["armed"] else 0.0))
                bat_pct = max(0, min(100, int(round((bat_v - 13.2) / (16.8 - 13.2) * 100.0))))

                self._state["lat"] = round(lat, 7)
                self._state["lon"] = round(lon, 7)
                self._state["alt_rel_m"] = round(alt, 2)
                self._state["alt_msl_m"] = round(self._state["home_alt_m"] + alt, 2)
                self._state["groundspeed_ms"] = round(gnd_spd, 2)
                self._state["airspeed_ms"] = round(gnd_spd * 1.02, 2)
                self._state["climb_ms"] = round(climb, 2)
                self._state["heading_deg"] = round(hdg % 360.0, 1)
                self._state["yaw_deg"] = round(hdg % 360.0, 1)
                self._state["roll_deg"] = round(roll, 2)
                self._state["pitch_deg"] = round(pitch, 2)
                self._state["throttle_pct"] = thr
                self._state["battery_v"] = round(bat_v, 2)
                self._state["battery_a"] = round(drain_a, 2)
                self._state["battery_pct"] = bat_pct
                self._append_path_point_locked(lat, lon)
            if emit_mock_lap_complete:
                self._emit_lap_complete("ARDUPILOT_MOCK_MISSION_COMPLETE")

    def _require_connected(self) -> Tuple[bool, Any]:
        with self._state_lock:
            if not self._state["connected"]:
                raise RuntimeError("Chưa kết nối Flight Controller ArduPilot. Hãy chọn cổng COM hoặc Mock SITL trước.")
            if not self._state["is_mock"] and (
                self._conn is None or not self._state["link_alive"] or time.monotonic() - self._last_hb_mono > 4
            ):
                raise RuntimeError("Mất HEARTBEAT của FC. Kiểm tra nguồn, UART và đường truyền MAVLink.")
            return bool(self._state["is_mock"]), self._conn

    def _invalidate_mission_locked(self):
        self._state["mission_verified"] = False
        self._state["mission_id"] = ""

    def _navigation_ready(self):
        now = time.monotonic()
        return (self._state["gps_fix_type"] >= 3 and self._last_fix_mono > 0
                and now - self._last_fix_mono < 3 and self._last_global_pos_ts > 0
                and now - self._last_global_pos_ts < 3)

    def _wait_fc(self, field, expected, since, timeout=3.0):
        with self._updates:
            def matches():
                stamp = self._last_seq_mono if field == "mission_current_seq" else self._last_hb_mono
                return stamp > since and self._state[field] == expected
            if not self._updates.wait_for(matches, timeout=timeout):
                raise RuntimeError(f"FC chưa xác nhận {field}={expected}. Kiểm tra telemetry trước khi thao tác tiếp.")
            self._require_connected()

    def _guided_ready(self):
        self._require_connected()
        if not self._state["armed"] or not self._navigation_ready():
            raise RuntimeError("GUIDED cần FC đã ARM, GPS 3D và vị trí cập nhật.")
        if self._state["flight_mode"] != "GUIDED":
            self.set_mode("GUIDED")
        if not self._state["armed"] or not self._navigation_ready() or self._state["flight_mode"] != "GUIDED":
            raise RuntimeError("FC đã DISARM, đổi chế độ hoặc mất vị trí.")

    def _send_command_long_with_ack(
        self,
        command_id: int,
        p1: float = 0.0,
        p2: float = 0.0,
        p3: float = 0.0,
        p4: float = 0.0,
        p5: float = 0.0,
        p6: float = 0.0,
        p7: float = 0.0,
        timeout_sec: float = 1.5,
    ) -> Optional[str]:
        _, conn = self._require_connected()
        with self._pending_cmd_lock:
            self._pending_cmd_id = int(command_id)
            self._pending_cmd_result = None
            self._pending_cmd_event.clear()
        try:
            with self._tx_lock:
                self._ensure_control_allowed(str(command_id))
                conn.mav.command_long_send(self._state["target_system"], self._state["target_component"],
                                           int(command_id), 0, p1, p2, p3, p4, p5, p6, p7)
            if not self._pending_cmd_event.wait(timeout=timeout_sec):
                raise RuntimeError("Chưa nhận COMMAND_ACK từ FC. Kiểm tra trạng thái thực trước khi thử lại.")
            res_code = self._pending_cmd_result
            return MAV_RESULT_LABELS.get(res_code, f"RESULT_{res_code}")
        finally:
            with self._pending_cmd_lock:
                self._pending_cmd_id = None

    @_exclusive
    def set_mode(self, mode: str, confirm: bool = False, mission_id: str = "") -> Dict[str, Any]:
        self._ensure_control_allowed(f"SET_MODE {mode}")
        mode_u = str(mode or "").strip().upper()
        if mode_u not in SUPPORTED_MODES:
            raise ValueError(f"Chế độ bay '{mode}' không nằm trong danh sách hỗ trợ: {', '.join(SUPPORTED_MODES)}")

        is_mock, conn = self._require_connected()
        if is_mock:
            auto_armed = False
            with self._state_lock:
                self._state["flight_mode"] = mode_u
                if mode_u == "AUTO":
                    self._mock_mission_idx = 0
                    self._lap_reported_for_mission = False
                    self._state["mission_active"] = True
                    self._state["mission_reached_count"] = 0
                    self._state["mission_current_seq"] = 0
                    if self._state["mission_waypoints"] and not self._state["armed"]:
                        self._state["armed"] = True
                        self._state["throttle_pct"] = max(int(self._state.get("throttle_pct", 0)), 48)
                        auto_armed = True
                elif mode_u in ("LOITER", "POSHOLD", "BRAKE", "ALT_HOLD", "STABILIZE"):
                    self._mock_target = None
            if mode_u == "AUTO":
                self._emit_lap_start("ARDUPILOT_AUTO_START")
            suffix = " (tự ARM & cất cánh theo Mission)" if auto_armed else ""
            self._append_status(f"[MOCK] Chuyển chế độ bay -> {mode_u}{suffix}.", severity=6)
            return {"status": "ok", "mode": mode_u, "ack": "ACCEPTED", "state": self.get_state()}

        if mode_u == "AUTO":
            with self._state_lock:
                if not self._navigation_ready():
                    raise RuntimeError("AUTO cần GPS 3D và GLOBAL_POSITION_INT cập nhật trong 3 giây.")
                if not self._state["mission_verified"] or not mission_id or mission_id != self._state["mission_id"]:
                    raise RuntimeError("Mission chưa được nạp và kiểm chứng trong phiên kết nối này.")
                if not self._state["armed"]:
                    raise RuntimeError("FC chưa ARM. AUTO không tự ARM.")
                if not confirm or self._state["flight_mode"] == "AUTO":
                    raise RuntimeError("Cần xác nhận chuyển AUTO một lần cho nhiệm vụ đã kiểm chứng.")
                if self._state["mission_current_seq"] != 1:
                    raise RuntimeError("FC không ở đầu Mission. Kiểm tra lại nhiệm vụ trước khi chuyển AUTO.")

        # Use the selected ArduCopter profile even on a multi-system MAVLink bus.
        mapping = mavutil.mode_mapping_byname(self._state["mav_type"]) or {}
        if mode_u not in mapping:
            raise ValueError(f"FC không hỗ trợ chế độ '{mode_u}' (các mode khả dụng: {', '.join(sorted(mapping.keys()))}).")
        mode_id = int(mapping[mode_u])
        sent = time.monotonic()
        ack = self._send_command_long_with_ack(
            mavutil.mavlink.MAV_CMD_DO_SET_MODE,
            float(mavutil.mavlink.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED),
            float(mode_id),
            timeout_sec=3.0,
        )
        if ack != "ACCEPTED":
            raise RuntimeError(f"FC từ chối chuyển {mode_u} ({ack}).")
        self._wait_fc("flight_mode", mode_u, sent)
        if mode_u == "AUTO" and not self._state["armed"]:
            raise RuntimeError("FC đã DISARM trong lúc chuyển AUTO.")
        self._append_status(f"FC xác nhận chế độ {mode_u}.", severity=6)
        return {"status": "ok", "mode": mode_u, "ack": ack, "state": self.get_state()}

    def _check_arm_link(self, expected_link: Optional[str]) -> None:
        if expected_link is not None and expected_link != self._state["link_id"]:
            raise RuntimeError("Phiên FC đã đổi. Kiểm tra lại thiết bị và trạng thái trước khi xác nhận.")

    @_exclusive
    def check_prearm(self, link_id: str) -> Dict[str, Any]:
        """MAV_CMD_RUN_PREARM_CHECKS only. An ACK is not proof that the checks passed."""
        self._ensure_control_allowed("PREARM")
        mock, _ = self._require_connected()
        self._check_arm_link(link_id)
        if self._state["armed"]:
            raise RuntimeError("FC đang ARM. Không chạy kiểm tra PreArm.")
        if mock:
            return {"status": "ok", "ack": "MOCK", "state": self.get_state()}
        ack = self._send_command_long_with_ack(
            mavutil.mavlink.MAV_CMD_RUN_PREARM_CHECKS, timeout_sec=3.0)
        self._check_arm_link(link_id)
        self._require_connected()
        self._append_status(f"Kiểm tra PreArm • ACK 401 = {ack}. Xem SYS_STATUS và thông báo FC.")
        return {"status": "ok", "ack": ack, "state": self.get_state()}

    @_exclusive
    def arm_disarm(self, arm: bool, force: bool = False, confirm: bool = False,
                   link_id: Optional[str] = None) -> Dict[str, Any]:
        self._ensure_control_allowed("ARM" if arm else "DISARM")
        if not confirm:
            raise ValueError("Cần xác nhận thao tác ARM / DISARM.")
        if force:
            raise ValueError("Không cho phép bỏ qua kiểm tra an toàn của FC.")
        self._check_arm_link(link_id)
        is_mock, _ = self._require_connected()
        if is_mock:
            with self._state_lock:
                self._state["armed"] = bool(arm)
                if not arm:
                    self._state["alt_rel_m"] = 0.0
                    self._state["throttle_pct"] = 0
                    self._mock_target = None
            label = "ARM" if arm else "DISARM"
            self._append_status(f"[MOCK] Động cơ đã {label}.", severity=5 if arm else 6)
            return {"status": "ok", "armed": bool(arm), "ack": "ACCEPTED", "state": self.get_state()}

        p1 = 1.0 if arm else 0.0
        if self._state["armed"] == bool(arm):
            raise RuntimeError("Trạng thái FC đã thay đổi hoặc trùng với yêu cầu. Không gửi lại lệnh.")
        if arm and self._state["flight_mode"] == "AUTO":
            raise RuntimeError("FC ở AUTO. Web không ARM trong AUTO. Kiểm tra chế độ trên tay điều khiển.")
        sent = time.monotonic()
        p2 = 0.0
        cmd_ts = time.time() - 0.5
        ack = self._send_command_long_with_ack(
            mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM,
            p1,
            p2,
            timeout_sec=3.0,
        )
        label = "ARM" if arm else "DISARM"
        self._check_arm_link(link_id)
        if ack != "ACCEPTED":
            # On a slow radio STATUSTEXT can arrive after the ACK.
            with self._updates:
                reasons = self._updates.wait_for(
                    lambda: self._recent_prearm_reasons_locked(since_ts=cmd_ts, limit=3), timeout=0.8)
            detail = " | ".join(reasons) if reasons else "Xem thông báo PreArm mới nhất từ FC."
            raise RuntimeError(f"FC từ chối {label} ({ack}). {detail}")
        self._wait_fc("armed", bool(arm), sent)
        self._check_arm_link(link_id)
        self._append_status(f"FC xác nhận {label}.", severity=5 if arm else 6)
        return {"status": "ok", "armed": bool(arm), "ack": ack, "state": self.get_state()}

    @_exclusive
    def takeoff(self, altitude_m: float = 10.0, confirm: bool = False) -> Dict[str, Any]:
        self._ensure_control_allowed("TAKEOFF")
        if not confirm:
            raise ValueError("Yêu cầu xác nhận an toàn (confirm=True) trước khi cất cánh Takeoff.")
        alt = _safe_float(altitude_m, 10.0)
        if alt < 1.0 or alt > 120.0:
            raise ValueError("Độ cao Takeoff phải trong khoảng 1.0m đến 120.0m.")

        is_mock, _ = self._require_connected()
        if is_mock:
            with self._state_lock:
                self._state["flight_mode"] = "GUIDED"
                self._state["armed"] = True
                self._mock_target = (float(self._state["lat"]), float(self._state["lon"]), alt)
            self._append_status(f"[MOCK] Cất cánh GUIDED lên độ cao {alt:.1f}m.", severity=5)
            return {"status": "ok", "altitude_m": alt, "ack": "ACCEPTED", "state": self.get_state()}

        self._guided_ready()
        ack = self._send_command_long_with_ack(
            mavutil.mavlink.MAV_CMD_NAV_TAKEOFF,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            float(alt),
            timeout_sec=3.0,
        )
        if ack != "ACCEPTED":
            raise RuntimeError(f"FC từ chối lệnh Takeoff: {ack}.")
        self._append_status(f"Lệnh Takeoff {alt:.1f}m: {ack or 'SENT'}.", severity=5)
        return {"status": "ok", "altitude_m": alt, "ack": ack or "SENT", "state": self.get_state()}

    @_exclusive
    def goto(self, lat: float, lon: float, altitude_m: float = 15.0) -> Dict[str, Any]:
        self._ensure_control_allowed("GUIDED_GOTO")
        lat_f = _safe_float(lat, 999.0)
        lon_f = _safe_float(lon, 999.0)
        alt_f = _safe_float(altitude_m, 15.0)
        if not (-90.0 <= lat_f <= 90.0 and -180.0 <= lon_f <= 180.0):
            raise ValueError("Tọa độ GPS (lat/lon) không hợp lệ.")
        if alt_f < 1.0 or alt_f > 120.0:
            raise ValueError("Độ cao bay tới điểm phải trong khoảng 1.0m đến 120.0m.")

        is_mock, conn = self._require_connected()
        if is_mock:
            with self._state_lock:
                self._state["flight_mode"] = "GUIDED"
                if not self._state["armed"]:
                    self._state["armed"] = True
                self._mock_target = (lat_f, lon_f, alt_f)
            self._append_status(f"[MOCK] GUIDED Go-To ({lat_f:.6f}, {lon_f:.6f}) @ {alt_f:.1f}m.", severity=6)
            return {"status": "ok", "lat": lat_f, "lon": lon_f, "altitude_m": alt_f, "state": self.get_state()}

        self._guided_ready()
        with self._tx_lock:
            t_sys = int(self._state.get("target_system", 1))
            t_comp = int(self._state.get("target_component", 1))
            conn.mav.set_position_target_global_int_send(
                0,
                t_sys,
                t_comp,
                mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT,
                0b0000111111111000,
                int(round(lat_f * 1e7)),
                int(round(lon_f * 1e7)),
                float(alt_f),
                0.0,
                0.0,
                0.0,
                0.0,
                0.0,
                0.0,
                0.0,
                0.0,
            )
        self._append_status(f"Gửi GUIDED Go-To ({lat_f:.6f}, {lon_f:.6f}) @ {alt_f:.1f}m.", severity=6)
        return {"status": "ok", "lat": lat_f, "lon": lon_f, "altitude_m": alt_f, "state": self.get_state()}

    @_exclusive
    def land_at(self, lat: float, lon: float) -> Dict[str, Any]:
        """Land at specific GPS coordinates (ported from UAV_GCS)."""
        self._ensure_control_allowed("LAND_AT")
        lat_f = _safe_float(lat, 999.0)
        lon_f = _safe_float(lon, 999.0)
        if not (-90.0 <= lat_f <= 90.0 and -180.0 <= lon_f <= 180.0):
            raise ValueError("Tọa độ GPS hạ cánh không hợp lệ.")
        if abs(lat_f) < 0.0001 and abs(lon_f) < 0.0001:
            raise ValueError("Tọa độ hạ cánh không thể là (0, 0).")

        is_mock, _ = self._require_connected()
        if is_mock:
            with self._state_lock:
                self._state["flight_mode"] = "LAND"
                self._mock_target = (lat_f, lon_f, 0.0)
            self._append_status(f"[MOCK] Hạ cánh tại ({lat_f:.6f}, {lon_f:.6f}).", severity=5)
            return {"status": "ok", "lat": lat_f, "lon": lon_f, "ack": "ACCEPTED", "state": self.get_state()}

        ack = self._send_command_long_with_ack(
            mavutil.mavlink.MAV_CMD_NAV_LAND,
            0.0, 0.0, 0.0, 0.0,
            float(lat_f),
            float(lon_f),
            0.0,
        )
        if ack != "ACCEPTED":
            raise RuntimeError(f"FC từ chối lệnh hạ cánh LAND_AT: {ack}.")
        self._append_status(f"🛬 Đang hạ cánh tại ({lat_f:.6f}, {lon_f:.6f}) ({ack or 'SENT'}).", severity=5)
        return {"status": "ok", "lat": lat_f, "lon": lon_f, "ack": ack or "SENT", "state": self.get_state()}

    @_exclusive
    def set_mission_current(self, sequence: int) -> Dict[str, Any]:
        """Set active mission sequence index on FC."""
        self._ensure_control_allowed(f"MISSION_SET_CURRENT {sequence}")
        seq_i = max(0, int(sequence))
        is_mock, conn = self._require_connected()
        if is_mock:
            with self._state_lock:
                self._mock_mission_idx = max(0, seq_i - 1)
                self._state["mission_current_seq"] = seq_i
            return {"status": "ok", "seq": seq_i, "state": self.get_state()}
        if conn is None or mavutil is None:
            raise RuntimeError("Mất kết nối MAVLink.")
        with self._tx_lock:
            t_sys = int(self._state.get("target_system", 1))
            t_comp = int(self._state.get("target_component", 1))
            sent = time.monotonic()
            conn.mav.mission_set_current_send(t_sys, t_comp, seq_i)
        self._wait_fc("mission_current_seq", seq_i, sent)
        return {"status": "ok", "seq": seq_i, "state": self.get_state()}

    @_exclusive
    def download_mission(self, internal: bool = False) -> List[Dict[str, Any]]:
        """Download current mission items (seq 0 HOME + items) from FC or Mock."""
        is_mock, conn = self._require_connected()
        if is_mock:
            with self._state_lock:
                home = dict(self._state.get("mission_home_item") or make_home_item(
                    float(self._state.get("home_lat", 0.0)),
                    float(self._state.get("home_lon", 0.0)),
                    float(self._state.get("home_alt_m", 0.0)),
                ))
                wps = normalize_mission_structure(list(self._state.get("mission_waypoints", [])))
            home["seq"] = 0
            return [home] + wps

        if conn is None or mavutil is None:
            raise RuntimeError("Mất kết nối MAVLink.")

        with self._mission_dl_lock:
            self._mission_downloading = True
            self._mission_dl_expected_count = None
            self._mission_dl_items = {}
            self._mission_dl_count_event.clear()
            self._mission_dl_item_event.clear()

        try:
            t_sys = int(self._state.get("target_system", 1))
            t_comp = int(self._state.get("target_component", 1))
            expected_count = None
            for _attempt in range(3):
                self._mission_dl_count_event.clear()
                with self._tx_lock:
                    conn.mav.mission_request_list_send(t_sys, t_comp)
                if self._mission_dl_count_event.wait(timeout=2.0):
                    with self._mission_dl_lock:
                        expected_count = self._mission_dl_expected_count
                    if expected_count is not None:
                        break
            if expected_count is None:
                raise RuntimeError("Không đọc được MISSION_COUNT từ FC.")

            for req_seq in range(int(expected_count)):
                for _attempt in range(5):
                    with self._mission_dl_lock:
                        if req_seq in self._mission_dl_items:
                            break
                        self._mission_dl_item_event.clear()
                    with self._tx_lock:
                        conn.mav.mission_request_int_send(t_sys, t_comp, req_seq)
                    deadline = time.monotonic() + 2.0
                    while time.monotonic() < deadline:
                        with self._mission_dl_lock:
                            if req_seq in self._mission_dl_items:
                                break
                        remain = max(0.05, min(0.5, deadline - time.monotonic()))
                        self._mission_dl_item_event.wait(timeout=remain)
                    with self._mission_dl_lock:
                        if req_seq in self._mission_dl_items:
                            break
                with self._mission_dl_lock:
                    if req_seq not in self._mission_dl_items:
                        raise RuntimeError(
                            f"Không đọc lại được mission item {req_seq} sau 5 lần thử."
                        )

            with self._tx_lock:
                conn.mav.mission_ack_send(t_sys, t_comp, mavutil.mavlink.MAV_MISSION_ACCEPTED)

            with self._mission_dl_lock:
                result = [dict(self._mission_dl_items[i]) for i in range(int(expected_count))]
            if not internal:
                with self._state_lock:
                    self._invalidate_mission_locked()
                    self._state["mission_waypoints"] = []
                    self._state["mission_status"] = "Không có Mission trên FC."
            if not internal and result:
                with self._state_lock:
                    self._state["mission_home_item"] = dict(result[0])
                    if len(result) > 1:
                        self._state["mission_waypoints"] = [dict(item) for item in result[1:]]
                    self._state["mission_status"] = f"📥 Đã đọc {max(0, len(result) - 1)} mục Mission từ FC."
                self._append_status(f"📥 Đã tải {len(result)} mục Mission từ FC.", severity=6)
            return result
        finally:
            with self._mission_dl_lock:
                self._mission_downloading = False

    @_exclusive
    def upload_mission(
        self,
        waypoints: List[Dict[str, Any]],
        auto_rtl: bool = True,
        home_item: Optional[Dict[str, Any]] = None,
        verify_readback: bool = False,
    ) -> Dict[str, Any]:
        self._ensure_control_allowed("MISSION_UPLOAD")
        if not waypoints or len(waypoints) > 100:
            raise ValueError("Mission phải có từ 1 đến 100 điểm Waypoint.")

        has_explicit_qgc = any(
            isinstance(wp, dict) and (wp.get("cmd") is not None or wp.get("command") is not None)
            for wp in waypoints
        )

        if not has_explicit_qgc:
            if len(waypoints) > 50:
                raise ValueError("Mission phải có từ 1 đến 50 điểm Waypoint.")
            cleaned: List[Dict[str, Any]] = []
            for idx, wp in enumerate(waypoints):
                wlat = _safe_float(wp.get("lat"), 999.0)
                wlon = _safe_float(wp.get("lon"), 999.0)
                walt = _safe_float(wp.get("alt", 15.0), 15.0)
                if not (-90.0 <= wlat <= 90.0 and -180.0 <= wlon <= 180.0):
                    raise ValueError(f"Waypoint #{idx + 1} có tọa độ không hợp lệ.")
                if walt < 1.0 or walt > 120.0:
                    raise ValueError(f"Độ cao Waypoint #{idx + 1} phải trong khoảng 1.0m - 120.0m.")
                cleaned.append({"lat": round(wlat, 7), "lon": round(wlon, 7), "alt": round(walt, 1)})
        else:
            norm_wps = normalize_mission_structure(waypoints)
            if not norm_wps:
                raise ValueError("Mission chưa có lệnh bay hợp lệ.")
            for idx, wp in enumerate(norm_wps):
                cmd_i = int(wp["cmd"])
                wlat = _safe_float(wp.get("lat"), 999.0)
                wlon = _safe_float(wp.get("lon"), 999.0)
                walt = _safe_float(wp.get("alt", 15.0), 15.0)
                if not (-90.0 <= wlat <= 90.0 and -180.0 <= wlon <= 180.0):
                    raise ValueError(f"Waypoint #{idx + 1} có tọa độ không hợp lệ.")
                if walt < 0.0 or walt > 120.0:
                    raise ValueError(f"Độ cao Waypoint #{idx + 1} phải trong khoảng 0.0m - 120.0m.")
                if cmd_i in (MAV_CMD_NAV_WAYPOINT, MAV_CMD_NAV_SPLINE_WAYPOINT) and walt < 1.0:
                    raise ValueError(f"Độ cao {mission_command_name(cmd_i)} #{idx + 1} tối thiểu 1.0m.")
            if auto_rtl and int(norm_wps[-1]["cmd"]) not in (MAV_CMD_NAV_LAND, MAV_CMD_NAV_RETURN_TO_LAUNCH):
                norm_wps.append(
                    {
                        "seq": len(norm_wps) + 1,
                        "current": 0,
                        "frame": MAV_FRAME_GLOBAL_RELATIVE_ALT,
                        "cmd": MAV_CMD_NAV_RETURN_TO_LAUNCH,
                        "p1": 0.0,
                        "p2": 0.0,
                        "p3": 0.0,
                        "p4": 0.0,
                        "lat": 0.0,
                        "lon": 0.0,
                        "alt": 0.0,
                        "autocontinue": 1,
                    }
                )
            for idx, wp in enumerate(norm_wps, start=1):
                wp["seq"] = idx
            cleaned = norm_wps

        is_mock, conn = self._require_connected()
        with self._state_lock:
            fallback_lat = float(self._state.get("home_lat") or self._state.get("lat") or cleaned[0]["lat"])
            fallback_lon = float(self._state.get("home_lon") or self._state.get("lon") or cleaned[0]["lon"])
            fallback_alt = float(self._state.get("home_alt_m") or 0.0)
        if isinstance(home_item, dict) and (abs(_safe_float(home_item.get("lat"), 0.0)) > 1e-6 or abs(_safe_float(home_item.get("lon"), 0.0)) > 1e-6):
            resolved_home = make_home_item(
                float(home_item["lat"]),
                float(home_item["lon"]),
                _safe_float(home_item.get("alt", fallback_alt), fallback_alt),
            )
        else:
            resolved_home = make_home_item(fallback_lat, fallback_lon, fallback_alt)

        if is_mock:
            with self._state_lock:
                self._state["mission_home_item"] = dict(resolved_home)
                self._state["mission_waypoints"] = cleaned
                self._mock_mission_idx = 0
                self._mock_auto_rtl = bool(auto_rtl)
                self._state["mission_verified"] = bool(verify_readback)
                self._state["mission_status"] = (
                    "✅ Nạp và đọc lại Mission thành công (MOCK)!"
                    if verify_readback
                    else f"Đã nạp {len(cleaned)} Waypoint lên MOCK SITL."
                )
            self._append_status(
                f"[MOCK] Đã nạp {len(cleaned)} Waypoint lên FC (Auto-RTL={'BẬT' if auto_rtl else 'TẮT'}).",
                severity=6,
            )
            return {
                "status": "ok",
                "count": len(cleaned),
                "auto_rtl": bool(auto_rtl),
                "verified": bool(verify_readback),
                "mission_status": self._state["mission_status"],
                "state": self.get_state(),
            }

        if self._state["armed"]:
            raise RuntimeError("Chỉ nạp Mission khi FC đã DISARM.")
        if has_explicit_qgc:
            for wp in cleaned:
                if not all(math.isfinite(float(wp[key])) for key in ("lat", "lon", "alt", "p1", "p2", "p3", "p4")):
                    raise ValueError("Mission có giá trị không hợp lệ.")
        expected_qgc: List[Dict[str, Any]] = []
        if not has_explicit_qgc:
            with self._state_lock:
                need_takeoff = float(self._state.get("alt_rel_m", 0.0)) < 1.5
            frame = mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT
            items: List[Dict[str, Any]] = [
                {
                    "frame": frame,
                    "command": mavutil.mavlink.MAV_CMD_NAV_WAYPOINT,
                    "current": 0,
                    "autocontinue": 1,
                    "p1": 0.0,
                    "p2": 0.0,
                    "p3": 0.0,
                    "p4": 0.0,
                    "x": int(round(resolved_home["lat"] * 1e7)),
                    "y": int(round(resolved_home["lon"] * 1e7)),
                    "lat": resolved_home["lat"],
                    "lon": resolved_home["lon"],
                    "z": 0.0,
                }
            ]
            if need_takeoff:
                items.append(
                    {
                        "frame": frame,
                        "command": mavutil.mavlink.MAV_CMD_NAV_TAKEOFF,
                        "current": 1,
                        "autocontinue": 1,
                        "p1": 0.0,
                        "p2": 0.0,
                        "p3": 0.0,
                        "p4": 0.0,
                        "x": 0,
                        "y": 0,
                        "lat": 0.0,
                        "lon": 0.0,
                        "z": float(cleaned[0]["alt"]),
                    }
                )
            for idx, wp in enumerate(cleaned):
                items.append(
                    {
                        "frame": frame,
                        "command": mavutil.mavlink.MAV_CMD_NAV_WAYPOINT,
                        "current": 1 if (not need_takeoff and idx == 0) else 0,
                        "autocontinue": 1,
                        "p1": 1.0,
                        "p2": 0.0,
                        "p3": 0.0,
                        "p4": 0.0,
                        "x": int(round(wp["lat"] * 1e7)),
                        "y": int(round(wp["lon"] * 1e7)),
                        "lat": float(wp["lat"]),
                        "lon": float(wp["lon"]),
                        "z": float(wp["alt"]),
                    }
                )
            if auto_rtl:
                items.append(
                    {
                        "frame": frame,
                        "command": mavutil.mavlink.MAV_CMD_NAV_RETURN_TO_LAUNCH,
                        "current": 0,
                        "autocontinue": 1,
                        "p1": 0.0,
                        "p2": 0.0,
                        "p3": 0.0,
                        "p4": 0.0,
                        "x": 0,
                        "y": 0,
                        "lat": 0.0,
                        "lon": 0.0,
                        "z": 0.0,
                    }
                )
            expected_qgc = [
                {
                    "seq": idx,
                    "current": it["current"],
                    "frame": it["frame"],
                    "cmd": it["command"],
                    "p1": it["p1"],
                    "p2": it["p2"],
                    "p3": it["p3"],
                    "p4": it["p4"],
                    "lat": it["lat"],
                    "lon": it["lon"],
                    "alt": it["z"],
                    "autocontinue": it["autocontinue"],
                }
                for idx, it in enumerate(items)
            ]
        else:
            expected_qgc = prepare_mission_upload(resolved_home, cleaned, require_takeoff=False)
            items = []
            for seq_i, qitem in enumerate(expected_qgc):
                wframe = (
                    mavutil.mavlink.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT
                    if seq_i > 0 and int(qitem["frame"]) == MAV_FRAME_GLOBAL_RELATIVE_ALT
                    else int(qitem["frame"])
                )
                items.append(
                    {
                        "frame": wframe,
                        "command": int(qitem["cmd"]),
                        "current": int(qitem["current"]),
                        "autocontinue": int(qitem["autocontinue"]),
                        "p1": float(qitem["p1"]),
                        "p2": float(qitem["p2"]),
                        "p3": float(qitem["p3"]),
                        "p4": float(qitem["p4"]),
                        "x": int(round(float(qitem["lat"]) * 1e7)),
                        "y": int(round(float(qitem["lon"]) * 1e7)),
                        "lat": float(qitem["lat"]),
                        "lon": float(qitem["lon"]),
                        "z": float(qitem["alt"]),
                    }
                )

        if verify_readback:
            plan = expected_qgc[1:]
            if (not plan or int(plan[0]["cmd"]) != MAV_CMD_NAV_TAKEOFF
                    or not 1 <= float(plan[0]["alt"]) <= 120
                    or plan[-1]["cmd"] not in (MAV_CMD_NAV_RETURN_TO_LAUNCH, MAV_CMD_NAV_LAND)):
                raise ValueError("Mission AUTO cần TAKEOFF 1–120 m ở đầu và RTL hoặc LAND ở cuối.")
            if not any(it["cmd"] in (MAV_CMD_NAV_WAYPOINT, MAV_CMD_NAV_SPLINE_WAYPOINT) for it in plan):
                raise ValueError("Cần ít nhất một Waypoint sau TAKEOFF.")
            for it in plan[1:-1]:
                if it["cmd"] not in (MAV_CMD_NAV_WAYPOINT, MAV_CMD_NAV_SPLINE_WAYPOINT):
                    raise ValueError("Giữa TAKEOFF và RTL/LAND chỉ hỗ trợ WAYPOINT hoặc SPLINE.")
            for it in plan:
                if it["cmd"] != MAV_CMD_NAV_RETURN_TO_LAUNCH and it["frame"] not in (3, 6):
                    raise ValueError("Cần dùng độ cao tương đối so với Home cho nhiệm vụ AUTO.")
        with self._mission_lock:
            self._pending_mission_items = items
            self._mission_ack_result = None
            self._mission_ack_event.clear()
            self._mission_uploading = True
        with self._state_lock:
            self._invalidate_mission_locked()
            self._state["mission_status"] = f"Đang nạp {len(items)} mục Mission lên FC..."

        try:
            with self._tx_lock:
                t_sys = int(self._state.get("target_system", 1))
                t_comp = int(self._state.get("target_component", 1))
                conn.mav.mission_count_send(t_sys, t_comp, len(items), mavutil.mavlink.MAV_MISSION_TYPE_MISSION)

            ack_timeout = max(10.0, len(items) * 0.6)
            if not self._mission_ack_event.wait(timeout=ack_timeout):
                raise RuntimeError("Quá thời gian chờ FC xác nhận Mission (MISSION_ACK timeout).")
            ack_res = int(self._mission_ack_result if self._mission_ack_result is not None else -1)
            if ack_res != 0:  # MAV_MISSION_ACCEPTED == 0
                raise RuntimeError(f"FC từ chối Mission (MISSION_ACK={ack_res}).")
        finally:
            with self._mission_lock:
                self._mission_uploading = False
                self._pending_mission_items = []

        verified = False
        if verify_readback:
            with self._state_lock:
                self._state["mission_status"] = "Đã nạp, đang đọc lại Mission từ FC để kiểm chứng..."
            self._append_status("Đã nạp xong — đang đọc lại Mission từ FC để kiểm chứng...", severity=6)
            try:
                downloaded = self.download_mission(internal=True)
                verify_uploaded_mission(expected_qgc, downloaded)
                self.set_mission_current(1)
                verified = True
            except Exception as exc_v:
                err_txt = f"Kiểm chứng đọc lại Mission thất bại: {exc_v}"
                with self._state_lock:
                    self._state["mission_status"] = f"❌ {err_txt}"
                    self._state["mission_verified"] = False
                self._append_status(f"❌ {err_txt}", severity=3)
                raise RuntimeError(err_txt) from exc_v

        status_msg = (
            "✅ Nạp và đọc lại Mission thành công!"
            if verified
            else f"Đã nạp thành công {len(cleaned)} Waypoint lên FC."
        )
        with self._state_lock:
            self._state["mission_home_item"] = dict(resolved_home)
            self._state["mission_waypoints"] = expected_qgc[1:]
            self._state["mission_verified"] = verified
            self._state["mission_id"] = secrets.token_hex(12) if verified else ""
            self._state["mission_status"] = status_msg
        self._append_status(status_msg, severity=6)
        return {
            "status": "ok",
            "count": len(cleaned),
            "auto_rtl": bool(auto_rtl),
            "verified": verified,
            "mission_status": status_msg,
            "state": self.get_state(),
        }

    @_exclusive
    def set_home(self, lat: float, lon: float, alt_m: Optional[float] = None) -> Dict[str, Any]:
        self._ensure_control_allowed("SET_HOME")
        if not (math.isfinite(lat) and math.isfinite(lon)):
            raise ValueError("Tọa độ Home không hợp lệ.")
        if not (-90.0 <= float(lat) <= 90.0 and -180.0 <= float(lon) <= 180.0):
            raise ValueError("Tọa độ Home nằm ngoài phạm vi lat/lon hợp lệ.")
        if abs(lat) < 0.0001 and abs(lon) < 0.0001:
            raise ValueError("Tọa độ Home không thể là (0, 0).")

        is_mock, conn = self._require_connected()
        lat_r = round(float(lat), 7)
        lon_r = round(float(lon), 7)

        if is_mock:
            with self._state_lock:
                self._state["home_lat"] = lat_r
                self._state["home_lon"] = lon_r
                if alt_m is not None and math.isfinite(alt_m):
                    self._state["home_alt_m"] = round(float(alt_m), 2)
                if not self._state["armed"] and float(self._state.get("alt_rel_m", 0.0)) < 1.0:
                    self._state["lat"] = lat_r
                    self._state["lon"] = lon_r
                    self._state["flight_path"] = [[lat_r, lon_r]]
                self._state["gps_fix_type"] = 3
                self._state["gps_fix_label"] = "3D Fix"
                self._state["gps_ready"] = True
            self._append_status(f"[MOCK] Đã đặt Home/GPS tại {lat_r:.6f}, {lon_r:.6f}.", severity=6)
            return {"status": "ok", "home_lat": lat_r, "home_lon": lon_r, "ack": "ACCEPTED", "state": self.get_state()}

        if mavutil is None or conn is None:
            raise RuntimeError("Mất kết nối MAVLink tới FC.")
        with self._state_lock:
            halt = float(alt_m) if (alt_m is not None and math.isfinite(alt_m)) else float(self._state.get("home_alt_m", 0.0))
        ack = self._send_command_long_with_ack(
            mavutil.mavlink.MAV_CMD_DO_SET_HOME,
            0.0,  # 0 = use specified lat/lon/alt
            0.0,
            0.0,
            0.0,
            float(lat_r),
            float(lon_r),
            float(halt),
        )
        if ack != "ACCEPTED":
            raise RuntimeError(f"FC từ chối đặt Home mới ({ack}).")
        with self._state_lock:
            self._state["home_lat"] = lat_r
            self._state["home_lon"] = lon_r
            self._state["home_alt_m"] = round(halt, 2)
        self._append_status(f"Đã đặt Home tại {lat_r:.6f}, {lon_r:.6f} ({ack or 'SENT'}).", severity=6)
        return {"status": "ok", "home_lat": lat_r, "home_lon": lon_r, "ack": ack or "SENT", "state": self.get_state()}

    @_exclusive
    def clear_mission(self) -> Dict[str, Any]:
        self._ensure_control_allowed("MISSION_CLEAR")
        is_mock, conn = self._require_connected()
        if not is_mock:
            if self._state["armed"]:
                raise RuntimeError("Chỉ xóa Mission khi FC đã DISARM.")
            with self._state_lock:
                self._invalidate_mission_locked()
            with self._mission_lock:
                self._pending_mission_items = []
                self._mission_ack_result = None
                self._mission_ack_event.clear()
                self._mission_uploading = True
            try:
                with self._tx_lock:
                    conn.mav.mission_clear_all_send(self._state["target_system"], self._state["target_component"], 0)
                if not self._mission_ack_event.wait(3.0) or self._mission_ack_result != 0:
                    raise RuntimeError("FC chưa xác nhận xóa Mission.")
            finally:
                with self._mission_lock:
                    self._mission_uploading = False
        with self._state_lock:
            self._invalidate_mission_locked()
            self._state["mission_status"] = ""
            self._state["mission_waypoints"] = []
            self._mock_mission_idx = 0
        self._append_status("Đã xóa toàn bộ Mission Waypoints.", severity=6)
        return {"status": "ok", "state": self.get_state()}

    def clear_path(self) -> Dict[str, Any]:
        with self._state_lock:
            self._state["flight_path"] = []
        return {"status": "ok", "state": self.get_state()}

    def get_state(self) -> Dict[str, Any]:
        with self._state_lock:
            snap = dict(self._state)
            age = time.monotonic() - self._last_hb_mono
            snap["heartbeat_age_ms"] = round(age * 1000) if self._last_hb_mono else None
            if (snap["armed"] or not snap["link_alive"] or age > 4
                    or time.monotonic() - self._last_prearm_sys > 4):
                snap["prearm_health"] = None
            snap["navigation_ready"] = snap["is_mock"] or self._navigation_ready()
            if not snap["is_mock"]:
                snap["link_alive"] = snap["link_alive"] and time.monotonic() - self._last_hb_mono <= 4
            live = snap["connected"] and snap["link_alive"] and not snap["is_mock"]
            now = time.monotonic()
            if not live or not self._last_prearm_sys or now - self._last_prearm_sys > 4:
                snap["sensor_report"] = None
            if not live or not self._last_gps_raw_ts or now - self._last_gps_raw_ts > 3:
                snap["gps1_report"] = None
            snap["altitude_fresh"] = bool(live and self._last_alt_ts and now - self._last_alt_ts < 3)
            snap["home_reported"] = live and snap["home_reported"]
            snap["flight_path"] = [list(pt) for pt in self._state["flight_path"]]
            snap["mission_waypoints"] = [dict(wp) for wp in self._state["mission_waypoints"]]
            snap["mission_home_item"] = dict(self._state.get("mission_home_item") or make_home_item(0.0, 0.0, 0.0))
            snap["status_log"] = list(self._status_log)
            snap["prearm_warnings"] = self._recent_prearm_reasons_locked(since_ts=time.time() - 30.0, limit=4)
            # Sanitize numeric values against NaN/Inf
            for k in (
                "lat",
                "lon",
                "alt_msl_m",
                "alt_rel_m",
                "home_lat",
                "home_lon",
                "home_alt_m",
                "heading_deg",
                "roll_deg",
                "pitch_deg",
                "yaw_deg",
                "groundspeed_ms",
                "airspeed_ms",
                "climb_ms",
                "battery_v",
                "battery_a",
                "eph_hdop",
                "last_heartbeat_ts",
            ):
                snap[k] = _safe_float(snap.get(k, 0.0), 0.0)
            return snap
