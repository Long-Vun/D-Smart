"""QGroundControl WPL 110 mission model, parser, serializer, and readback verification.

Ported as pure Python (no PyQt dependencies) from UAV_GCS for D-SMART-PARK Web GCS.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union


MAV_CMD_NAV_WAYPOINT = 16
MAV_CMD_NAV_RETURN_TO_LAUNCH = 20
MAV_CMD_NAV_LAND = 21
MAV_CMD_NAV_TAKEOFF = 22
MAV_CMD_NAV_SPLINE_WAYPOINT = 82

MAV_FRAME_GLOBAL = 0
MAV_FRAME_GLOBAL_RELATIVE_ALT = 3
MAV_FRAME_GLOBAL_RELATIVE_ALT_INT = 6

MISSION_SLOT_DIR = Path(__file__).resolve().parent / "mission_slots"


def mission_command_name(command: Any) -> str:
    """Return a compact display name for a MAV_CMD value."""
    try:
        cmd_int = int(command)
    except (TypeError, ValueError):
        return "CMD ?"
    return {
        MAV_CMD_NAV_WAYPOINT: "WAYPOINT",
        MAV_CMD_NAV_RETURN_TO_LAUNCH: "RTL",
        MAV_CMD_NAV_LAND: "LAND",
        MAV_CMD_NAV_TAKEOFF: "TAKEOFF",
        MAV_CMD_NAV_SPLINE_WAYPOINT: "SPLINE_WAYPOINT",
    }.get(cmd_int, f"CMD {cmd_int}")


def make_home_item(lat: float, lon: float, alt: float = 0.0) -> Dict[str, Any]:
    """Create the QGC HOME row (sequence 0)."""
    return {
        "seq": 0,
        "current": 1,
        "frame": MAV_FRAME_GLOBAL,
        "cmd": MAV_CMD_NAV_WAYPOINT,
        "p1": 0.0,
        "p2": 0.0,
        "p3": 0.0,
        "p4": 0.0,
        "lat": float(lat),
        "lon": float(lon),
        "alt": float(alt),
        "autocontinue": 1,
    }


def make_waypoint_item(
    lat: float,
    lon: float,
    alt: float = 15.0,
    sequence: int = 1,
    command: Optional[int] = None,
) -> Dict[str, Any]:
    """Create a standard relative-altitude mission item."""
    return {
        "seq": int(sequence),
        "current": 0,
        "frame": MAV_FRAME_GLOBAL_RELATIVE_ALT,
        "cmd": MAV_CMD_NAV_WAYPOINT if command is None else int(command),
        "p1": 0.0,
        "p2": 0.0,
        "p3": 0.0,
        "p4": 0.0,
        "lat": float(lat),
        "lon": float(lon),
        "alt": float(alt),
        "autocontinue": 1,
    }


def _coerce_item(raw_item: Dict[str, Any], sequence: int) -> Dict[str, Any]:
    """Copy one full mission item and normalize its scalar field types."""
    item = dict(raw_item)
    item["seq"] = int(sequence)
    item["current"] = int(item.get("current", 0) or 0)
    item["frame"] = int(
        MAV_FRAME_GLOBAL_RELATIVE_ALT
        if item.get("frame") is None
        else item.get("frame")
    )
    cmd_val = item.get("cmd")
    if cmd_val is None and "command" in item:
        cmd_val = item.get("command")
    item["cmd"] = int(MAV_CMD_NAV_WAYPOINT if cmd_val is None else cmd_val)
    item["autocontinue"] = int(
        1 if item.get("autocontinue") is None else item.get("autocontinue")
    )
    for key in ("p1", "p2", "p3", "p4", "lat", "lon", "alt"):
        val = item.get(key, 0.0)
        item[key] = float(0.0 if val is None else val)
    return item


def normalize_mission_structure(points: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Renumber full mission items without discarding command semantics."""
    command_by_type = {
        "WAYPOINT": MAV_CMD_NAV_WAYPOINT,
        "RTL": MAV_CMD_NAV_RETURN_TO_LAUNCH,
        "LAND": MAV_CMD_NAV_LAND,
        "TAKEOFF": MAV_CMD_NAV_TAKEOFF,
        "SPLINE_WAYPOINT": MAV_CMD_NAV_SPLINE_WAYPOINT,
    }
    normalized: List[Dict[str, Any]] = []
    for raw_item in points or []:
        if not isinstance(raw_item, dict):
            continue
        item = dict(raw_item)
        if item.get("cmd") is None and item.get("command") is None:
            item["cmd"] = command_by_type.get(
                str(item.get("type", "WAYPOINT")).upper(),
                MAV_CMD_NAV_WAYPOINT,
            )
        try:
            normalized.append(_coerce_item(item, len(normalized) + 1))
        except (TypeError, ValueError):
            continue
    return normalized


def select_takeoff_item(points: List[Dict[str, Any]], selected_index: int) -> List[Dict[str, Any]]:
    """Promote one waypoint to be mission item 1 TAKEOFF while keeping its coordinates."""
    items = normalize_mission_structure(points)
    idx = int(selected_index)
    if not 0 <= idx < len(items):
        raise IndexError("Điểm TAKEOFF được chọn không tồn tại")

    selected = items.pop(idx)
    for item in items:
        if int(item["cmd"]) == MAV_CMD_NAV_TAKEOFF:
            item["cmd"] = MAV_CMD_NAV_WAYPOINT
            item["p1"] = 0.0
            item["p2"] = 0.0
            item["p3"] = 0.0
            item["p4"] = 0.0
            if item["alt"] <= 0:
                item["alt"] = 15.0

    selected["cmd"] = MAV_CMD_NAV_TAKEOFF
    selected["p1"] = 0.0
    selected["p2"] = 0.0
    selected["p3"] = 0.0
    selected["p4"] = 0.0
    if selected["alt"] <= 0:
        selected["alt"] = 15.0
    items.insert(0, selected)
    for sequence, item in enumerate(items, start=1):
        item["seq"] = sequence
    return items


def parse_qgc_waypoints_text(text: str) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Parse QGC WPL 110 text (12 tab-separated columns) without losing command metadata."""
    lines = str(text or "").lstrip("\ufeff").splitlines()
    if not lines or not lines[0].strip().startswith("QGC WPL"):
        raise ValueError("File không có header QGC WPL hợp lệ")

    parsed: List[Dict[str, Any]] = []
    for line_number, line in enumerate(lines[1:], start=2):
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 12:
            raise ValueError(
                f"Dòng {line_number} chỉ có {len(parts)} cột, cần đủ 12 cột"
            )
        try:
            parsed.append(
                {
                    "seq": int(parts[0]),
                    "current": int(parts[1]),
                    "frame": int(parts[2]),
                    "cmd": int(parts[3]),
                    "p1": float(parts[4]),
                    "p2": float(parts[5]),
                    "p3": float(parts[6]),
                    "p4": float(parts[7]),
                    "lat": float(parts[8]),
                    "lon": float(parts[9]),
                    "alt": float(parts[10]),
                    "autocontinue": int(parts[11]),
                }
            )
        except ValueError as error:
            raise ValueError(
                f"Dòng {line_number} có giá trị không hợp lệ: {error}"
            ) from error

    parsed.sort(key=lambda item: item["seq"])
    if not parsed or parsed[0]["seq"] != 0:
        raise ValueError("Mission thiếu dòng HOME seq 0")
    expected_sequences = list(range(len(parsed)))
    actual_sequences = [item["seq"] for item in parsed]
    if actual_sequences != expected_sequences:
        raise ValueError(f"Sequence mission không liên tục: {actual_sequences}")

    return dict(parsed[0]), [dict(item) for item in parsed[1:]]


def format_qgc_waypoints_text(
    home_item: Optional[Dict[str, Any]],
    mission_items: List[Dict[str, Any]],
) -> str:
    """Serialize HOME + mission items into QGC WPL 110 text."""
    base_home = dict(home_item) if isinstance(home_item, dict) else make_home_item(0.0, 0.0, 0.0)
    items = [base_home] + [dict(item) for item in (mission_items or [])]
    lines = ["QGC WPL 110"]
    for sequence, raw_item in enumerate(items):
        item = _coerce_item(raw_item, sequence)
        if sequence == 0:
            item["current"] = int(raw_item.get("current", 1))
            item["frame"] = int(raw_item.get("frame", MAV_FRAME_GLOBAL))
        lines.append(
            "\t".join(
                [
                    str(sequence),
                    str(item["current"]),
                    str(item["frame"]),
                    str(item["cmd"]),
                    f"{item['p1']:.8f}",
                    f"{item['p2']:.8f}",
                    f"{item['p3']:.8f}",
                    f"{item['p4']:.8f}",
                    f"{item['lat']:.7f}",
                    f"{item['lon']:.7f}",
                    f"{item['alt']:.3f}",
                    str(item["autocontinue"]),
                ]
            )
        )
    return "\n".join(lines) + "\n"


def parse_qgc_waypoints(file_path: Union[str, Path]) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Read a QGC WPL file from disk."""
    with open(file_path, "r", encoding="utf-8-sig") as mission_file:
        return parse_qgc_waypoints_text(mission_file.read())


def save_qgc_waypoints(
    file_path: Union[str, Path],
    home_item: Optional[Dict[str, Any]],
    mission_items: List[Dict[str, Any]],
) -> None:
    """Write a QGC WPL 110 file to disk."""
    text = format_qgc_waypoints_text(home_item, mission_items)
    with open(file_path, "w", encoding="utf-8", newline="\n") as mission_file:
        mission_file.write(text)


def prepare_mission_upload(
    home_item: Optional[Dict[str, Any]],
    mission_items: List[Dict[str, Any]],
    require_takeoff: bool = True,
) -> List[Dict[str, Any]]:
    """Validate and renumber a QGC Copter mission (seq 0 HOME + items) before upload."""
    if not mission_items:
        raise ValueError("Mission chưa có lệnh bay")
    if require_takeoff and int(mission_items[0].get("cmd", -1)) != MAV_CMD_NAV_TAKEOFF:
        command = mission_command_name(mission_items[0].get("cmd", -1))
        raise ValueError(
            f"Lệnh đầu tiên phải là TAKEOFF (22), hiện là {command}"
        )

    base_home = dict(home_item) if isinstance(home_item, dict) else make_home_item(0.0, 0.0, 0.0)
    result = [base_home] + [dict(item) for item in mission_items]
    prepared: List[Dict[str, Any]] = []
    for sequence, raw_item in enumerate(result):
        item = _coerce_item(raw_item, sequence)
        if (
            sequence > 0
            and item["cmd"] in (MAV_CMD_NAV_WAYPOINT, MAV_CMD_NAV_SPLINE_WAYPOINT)
            and abs(item["lat"]) < 1e-9
            and abs(item["lon"]) < 1e-9
        ):
            raise ValueError(
                f"Seq {sequence} là {mission_command_name(item['cmd'])} tại tọa độ 0,0"
            )
        prepared.append(item)
    return prepared


def horizontal_distance_m(lat_a: float, lon_a: float, lat_b: float, lon_b: float) -> float:
    """Short-distance WGS84 approximation used for mission readback verification."""
    mean_lat_rad = math.radians((float(lat_a) + float(lat_b)) / 2.0)
    north_m = (float(lat_b) - float(lat_a)) * 111320.0
    east_m = (float(lon_b) - float(lon_a)) * 111320.0 * math.cos(mean_lat_rad)
    return math.hypot(north_m, east_m)


def mission_frames_equivalent(first: int, second: int) -> bool:
    """ArduPilot may normalize RELATIVE_ALT (3) to RELATIVE_ALT_INT (6)."""
    f = int(first)
    s = int(second)
    if f == s:
        return True
    rel_frames = {MAV_FRAME_GLOBAL_RELATIVE_ALT, MAV_FRAME_GLOBAL_RELATIVE_ALT_INT}
    return f in rel_frames and s in rel_frames


def verify_uploaded_mission(expected: List[Dict[str, Any]], actual: List[Dict[str, Any]]) -> None:
    """Verify mission readback from Flight Controller matches expected items."""
    if len(actual) != len(expected):
        raise ValueError(
            f"Số item trên FC={len(actual)}, dự kiến={len(expected)}"
        )
    for sequence, (wanted, received) in enumerate(zip(expected, actual)):
        if int(received["cmd"]) != int(wanted["cmd"]):
            raise ValueError(
                f"Seq {sequence}: command FC={received['cmd']}, file={wanted['cmd']}"
            )
        # ArduPilot owns HOME (seq 0) and may normalize its frame/position.
        if sequence == 0:
            continue
        # RTL has no coordinate or altitude fields. The FC may return frame GLOBAL.
        if int(wanted["cmd"]) == MAV_CMD_NAV_RETURN_TO_LAUNCH:
            continue
        if not mission_frames_equivalent(received["frame"], wanted["frame"]):
            raise ValueError(
                f"Seq {sequence}: frame FC={received['frame']}, file={wanted['frame']}"
            )
        if abs(float(received["alt"]) - float(wanted["alt"])) > 0.5:
            raise ValueError(
                f"Seq {sequence}: alt FC={float(received['alt']):.2f}, file={float(wanted['alt']):.2f}"
            )
        for key in ("p1", "p2", "p3", "p4"):
            if abs(float(received.get(key, 0.0)) - float(wanted.get(key, 0.0))) > 1e-3:
                raise ValueError(
                    f"Seq {sequence}: {key} FC={received.get(key)}, file={wanted.get(key)}"
                )
        if int(wanted["cmd"]) not in (MAV_CMD_NAV_TAKEOFF, MAV_CMD_NAV_RETURN_TO_LAUNCH):
            distance_m = horizontal_distance_m(
                float(received["lat"]),
                float(received["lon"]),
                float(wanted["lat"]),
                float(wanted["lon"]),
            )
            if distance_m > 0.5:
                raise ValueError(
                    f"Seq {sequence}: tọa độ đọc lại lệch {distance_m:.2f} m"
                )
