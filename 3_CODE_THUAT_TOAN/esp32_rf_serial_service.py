"""
E01-2G4M27SX (nRF24L01P + PA/LNA 2.4GHz) Binary Protocol & ESP32 USB Bridge
============================================================================
Protocol chung (18 bytes cố định, Little-Endian) giữa:
  CanMV K230 Mini (E01-2G4M27SX TX) ---> ESP32 + E01-2G4M27SX RX ---> USB JSON ---> Web/Server

Layout (<BBBBHBBBBBBHHH = 18 bytes):
  0..1   : Sync header (0xAA, 0x55)
  2      : msg_type (1=live, 2=lap_complete)
  3      : lap_number (uint8)
  4..5   : frames_scanned (uint16 LE)
  6      : total_vehicles (uint8)
  7      : total_slots (uint8)
  8      : occupied_slots (uint8)
  9      : free_slots (uint8)
  10     : last_scan_vehicles (uint8)
  11     : last_scan_free (uint8)
  12..13 : duration_ds (uint16 LE, don vi 0.1s)
  14..15 : seq (uint16 LE)
  16..17 : crc16 (uint16 LE, CRC-16/CCITT-FALSE tren 16 bytes dau)
"""
from __future__ import annotations

import json
import re
import struct
import threading
import time
from collections import deque
from typing import Any, Callable, Dict, Optional

try:
    import serial  # type: ignore
except Exception:  # noqa: BLE001
    serial = None  # type: ignore


E01_SYNC_0 = 0xAA
E01_SYNC_1 = 0x55
E01_PACKET_SIZE = 18
E01_MSG_LIVE = 1
E01_MSG_LAP_COMPLETE = 2
E01_RF_CHANNEL = 118
E01_PIPE_ADDR = b"DSP01"

_VALID_COM_PORT_RE = re.compile(
    r"^(?:COM\d{1,3}|/dev/tty(?:USB|ACM|S)\d{1,3}|MOCK://E01-DEMO)$",
    re.IGNORECASE,
)


def crc16_ccitt_false(data: bytes) -> int:
    """Compute CRC-16/CCITT-FALSE (init=0xFFFF, poly=0x1021)."""
    crc = 0xFFFF
    for b in data:
        crc ^= (b & 0xFF) << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def _clamp_u8(val: Any) -> int:
    try:
        return max(0, min(255, int(round(float(val)))))
    except Exception:
        return 0


def _clamp_u16(val: Any) -> int:
    try:
        return max(0, min(65535, int(round(float(val)))))
    except Exception:
        return 0


def pack_e01_rf_packet(
    msg_type: int,
    lap_number: int,
    frames_scanned: int,
    total_vehicles: int,
    total_slots: int,
    occupied_slots: int,
    free_slots: int,
    last_scan_vehicles: int = 0,
    last_scan_free: int = 0,
    duration_sec: float = 0.0,
    seq: int = 0,
) -> bytes:
    """Pack fixed 18-byte binary frame with trailing 2-byte CRC-16/CCITT-FALSE."""
    dur_ds = _clamp_u16(max(0.0, float(duration_sec or 0.0)) * 10.0)
    body = struct.pack(
        "<BBBBHBBBBBBHH",
        E01_SYNC_0,
        E01_SYNC_1,
        _clamp_u8(msg_type),
        _clamp_u8(lap_number),
        _clamp_u16(frames_scanned),
        _clamp_u8(total_vehicles),
        _clamp_u8(total_slots),
        _clamp_u8(occupied_slots),
        _clamp_u8(free_slots),
        _clamp_u8(last_scan_vehicles),
        _clamp_u8(last_scan_free),
        dur_ds,
        _clamp_u16(seq),
    )
    crc = crc16_ccitt_false(body)
    return body + struct.pack("<H", crc)


def unpack_e01_rf_packet(raw: bytes) -> Optional[Dict[str, Any]]:
    """Decode and verify 18-byte E01 binary frame. Returns None on bad header or CRC."""
    if not isinstance(raw, (bytes, bytearray)) or len(raw) != E01_PACKET_SIZE:
        return None
    raw_b = bytes(raw)
    if raw_b[0] != E01_SYNC_0 or raw_b[1] != E01_SYNC_1:
        return None
    calc_crc = crc16_ccitt_false(raw_b[:16])
    rx_crc = struct.unpack("<H", raw_b[16:18])[0]
    if calc_crc != rx_crc:
        return None
    (
        _s0,
        _s1,
        msg_type,
        lap_num,
        frames_scanned,
        tot_veh,
        tot_slots,
        occ_slots,
        free_slots,
        ls_veh,
        ls_free,
        dur_ds,
        seq,
    ) = struct.unpack("<BBBBHBBBBBBHH", raw_b[:16])
    if msg_type == 4:
        flags,lat,lon,rel,battery,mode = struct.unpack("<BiihBB",raw_b[3:16])
        hb=bool(flags&1)
        gps=hb and bool(flags&4)
        return dict(type="fc",crc_ok=True,heartbeat=hb,armed=bool(flags&2) if hb else None,
                    mode=mode if hb and mode!=255 else None,
                    lat_e7=lat if gps else None,lon_e7=lon if gps else None,
                    rel_dm=rel if gps and rel!=-32768 else None,
                    batt_dv=battery if hb and battery!=255 else None)
    type_str = "lap" if int(msg_type) == E01_MSG_LAP_COMPLETE else "live"
    return {
        "schema": "dsmart.rf.e01.v1",
        "type": type_str,
        "msg_type": int(msg_type),
        "scan_only": int(msg_type)==3,
        "lap_number": int(lap_num),
        "frames_scanned": int(frames_scanned),
        "total_vehicles": int(tot_veh),
        "total_slots": int(tot_slots),
        "occupied_slots": int(occ_slots),
        "free_slots": int(free_slots),
        "last_scan": {
            "vehicles": int(ls_veh),
            "free_slots": int(ls_free),
        },
        "duration_sec": round(float(dur_ds) / 10.0, 1),
        "seq": int(seq),
        "crc_ok": True,
    }


def normalize_esp32_json_payload(obj: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Validate and normalize one JSON packet emitted by ESP32 USB receiver."""
    if not isinstance(obj, dict):
        return None
    if obj.get("crc_ok") is False:
        return None
    raw_type = str(obj.get("type") or "").strip().lower()
    if raw_type not in ("live", "lap", "lap_complete"):
        return None
    norm_type = "lap" if raw_type in ("lap", "lap_complete") else "live"

    occ_slots = max(0, int(obj.get("occupied_slots") or 0))
    free_slots = max(0, int(obj.get("free_slots") or 0))
    tot_slots = max(occ_slots + free_slots, int(obj.get("total_slots") or 0))
    free_slots = max(0, tot_slots - occ_slots)
    tot_veh = max(occ_slots, int(obj.get("total_vehicles") or 0))

    ls_raw = obj.get("last_scan") if isinstance(obj.get("last_scan"), dict) else {}
    ls_veh = max(0, int(ls_raw.get("vehicles", obj.get("last_scan_vehicles", 0)) or 0))
    ls_free = max(0, int(ls_raw.get("free_slots", obj.get("last_scan_free", 0)) or 0))

    return {
        "schema": str(obj.get("schema") or "dsmart.rf.e01.v1"),
        "type": norm_type,
        "scan_only": obj.get("scan_only") is True,
        "lap_number": max(1, int(obj.get("lap_number") or 1)),
        "frames_scanned": max(0, int(obj.get("frames_scanned") or 0)),
        "total_vehicles": tot_veh,
        "total_slots": tot_slots,
        "occupied_slots": occ_slots,
        "free_slots": free_slots,
        "last_scan": {
            "vehicles": ls_veh,
            "free_slots": ls_free,
        },
        "duration_sec": round(max(0.0, float(obj.get("duration_sec") or 0.0)), 1),
        "seq": max(0, int(obj.get("seq") or 0)),
        "crc_ok": True,
    }


class Esp32RfSerialService:
    """Thread-safe USB Serial reader + dedup dispatcher for ESP32 E01-2G4M27SX RX."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._stop_evt = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._serial_conn: Any = None
        self._on_live_cb: Optional[Callable[[Dict[str, Any]], None]] = None
        self._on_lap_cb: Optional[Callable[[Dict[str, Any]], None]] = None
        self._seen_lap_keys: deque[tuple[int, int]] = deque(maxlen=64)
        self._state: Dict[str, Any] = {
            "connected": False,
            "is_mock": False,
            "port": "",
            "baud": 115200,
            "rx_packets": 0,
            "rx_lap_reports": 0,
            "crc_errors": 0,
            "last_rx_ts": 0.0,
            "last_packet": None,
            "last_error": "",
        }

    def set_callbacks(
        self,
        on_live: Optional[Callable[[Dict[str, Any]], None]] = None,
        on_lap_complete: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> None:
        self._on_live_cb = on_live
        self._on_lap_cb = on_lap_complete

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            out = dict(self._state)
            if out.get("fc_ts"):
                out["fc_age_sec"]=max(0,time.time()-out["fc_ts"])
            out["rx_age_sec"] = max(0,time.time()-out["last_rx_ts"]) if out["last_rx_ts"] else None
            if isinstance(out.get("last_packet"), dict):
                out["last_packet"] = dict(out["last_packet"])
            return out

    def connect(self, port: str, baud: int = 115200) -> Dict[str, Any]:
        clean_port = str(port or "").strip()
        if not clean_port or not _VALID_COM_PORT_RE.match(clean_port):
            raise ValueError(
                f"Cổng COM không hợp lệ ('{clean_port}'). Chỉ chấp nhận COMx, /dev/ttyUSBx, /dev/ttyACMx hoặc MOCK://E01-DEMO."
            )
        baud_i = int(baud or 115200)
        self.disconnect(silent=True)
        self._stop_evt.clear()

        if clean_port.upper() == "MOCK://E01-DEMO":
            with self._lock:
                self._state.update({
                    "connected": True,
                    "is_mock": True,
                    "port": "MOCK://E01-DEMO",
                    "baud": baud_i,
                    "last_error": "",
                })
            th = threading.Thread(target=self._mock_loop, name="esp32-rf-mock", daemon=True)
            self._thread = th
            th.start()
            return self.get_status()

        if serial is None:
            raise RuntimeError("Thiếu thư viện pyserial để đọc cổng COM ESP32. Hãy cài `pip install pyserial` hoặc dùng Web Serial trên Chrome/Edge.")
        try:
            conn = serial.Serial(clean_port, baudrate=baud_i, timeout=0.5)
        except Exception as exc:
            raise RuntimeError(f"Không mở được cổng ESP32 '{clean_port}': {exc}") from exc

        with self._lock:
            self._serial_conn = conn
            self._state.update({
                "connected": True,
                "is_mock": False,
                "port": clean_port,
                "baud": baud_i,
                "last_error": "",
            })
        th = threading.Thread(target=self._serial_loop, name="esp32-rf-serial", daemon=True)
        self._thread = th
        th.start()
        return self.get_status()

    def disconnect(self, silent: bool = False) -> Dict[str, Any]:
        self._stop_evt.set()
        conn = None
        th = None
        with self._lock:
            conn = self._serial_conn
            self._serial_conn = None
            th = self._thread
            self._thread = None
            self._state["connected"] = False
            self._state["is_mock"] = False
            if not silent:
                self._state["last_error"] = ""
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        if th is not None and th.is_alive() and th is not threading.current_thread():
            th.join(timeout=1.0)
        return self.get_status()

    def ingest_json_payload(self, obj: Dict[str, Any], source_port: str = "") -> Dict[str, Any]:
        if isinstance(obj, dict) and obj.get("crc_ok") is False:
            with self._lock:
                self._state["crc_errors"] = int(self._state.get("crc_errors", 0)) + 1
            raise ValueError("Gói RF từ ESP32 báo lỗi CRC16 (crc_ok=false).")

        if isinstance(obj,dict) and obj.get("type")=="fc":
            if obj.get("crc_ok") is not True or type(obj.get("heartbeat")) is not bool:
                raise ValueError("Invalid FC packet")
            pkt={key:obj.get(key) for key in ("type","crc_ok","heartbeat","armed","mode","lat_e7","lon_e7","rel_dm","batt_dv")}
            with self._lock:
                self._state["fc_monitor"]=pkt
                self._state["fc_ts"]=time.time()
            return {"packet":pkt,"duplicate_ignored":False}
        pkt = normalize_esp32_json_payload(obj)
        if pkt is None:
            raise ValueError("Payload JSON từ ESP32 RF không đúng định dạng dsmart.rf.e01.v1.")

        is_dup_lap = False
        with self._lock:
            pkt_out = dict(pkt)
            pkt_out["port"] = source_port or self._state.get("port") or "usb_webserial"
            self._state["rx_packets"] = int(self._state.get("rx_packets", 0)) + 1
            self._state["last_rx_ts"] = round(time.time(), 2)
            self._state["last_packet"] = pkt_out
            if pkt["type"] == "lap":
                dedup_k = (int(pkt["lap_number"]), int(pkt["seq"]))
                if dedup_k in self._seen_lap_keys:
                    is_dup_lap = True
                else:
                    self._seen_lap_keys.append(dedup_k)
                    self._state["rx_lap_reports"] = int(self._state.get("rx_lap_reports", 0)) + 1

        if pkt["type"] == "live" and callable(self._on_live_cb):
            self._on_live_cb(pkt_out)
        elif pkt["type"] == "lap" and (not is_dup_lap) and callable(self._on_lap_cb):
            self._on_lap_cb(pkt_out)

        return {"packet": pkt_out, "duplicate_ignored": is_dup_lap}

    def _serial_loop(self) -> None:
        while not self._stop_evt.is_set():
            with self._lock:
                conn = self._serial_conn
            if conn is None:
                break
            try:
                raw_line = conn.readline()
                if not raw_line:
                    continue
                line = raw_line.decode("utf-8", errors="ignore").strip()
                if not line or not line.startswith("{"):
                    continue
                obj = json.loads(line)
                try:
                    self.ingest_json_payload(obj)
                except ValueError:
                    pass
            except Exception as exc:
                if self._stop_evt.is_set():
                    break
                with self._lock:
                    self._state["last_error"] = str(exc)[:180]
                    self._state["connected"] = False
                break

    def _mock_loop(self) -> None:
        # Emit 2 realistic RF live packets (18B binary pack/unpack verified) then 1 lap_complete
        demo_frames = [
            pack_e01_rf_packet(E01_MSG_LIVE, 1, 120, 5, 6, 5, 1, 5, 1, 12.0, 101),
            pack_e01_rf_packet(E01_MSG_LIVE, 1, 240, 9, 12, 9, 3, 4, 2, 24.5, 102),
            pack_e01_rf_packet(E01_MSG_LAP_COMPLETE, 1, 360, 9, 12, 9, 3, 0, 0, 36.2, 103),
        ]
        for raw in demo_frames:
            if self._stop_evt.wait(0.25):
                return
            decoded = unpack_e01_rf_packet(raw)
            if decoded is not None:
                try:
                    self.ingest_json_payload(decoded, source_port="MOCK://E01-DEMO")
                except Exception:
                    pass
        while not self._stop_evt.wait(0.5):
            pass
