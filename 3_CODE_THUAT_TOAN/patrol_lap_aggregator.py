"""
UAV Patrol Lap Aggregator & Spatiotemporal Bayesian Constellation Engine (v2)
==========================================================================
Suy luận & tổng hợp số lượng xe cuối cùng, tổng số ô đỗ, ô đã lấp đầy và ô
còn trống trên TOÀN BỘ bãi đỗ sau khi UAV chạy xong 1 vòng tuần tra:
  1. GPS ENU có bù góc hướng mũi UAV (heading_deg / yaw_deg) khi bay lượt đi-về.
  2. Tự động ước lượng dịch chuyển camera kiểu Constellation (1-to-1 median consensus
     + deadzone chống trôi khi đứng yên) ngay cả khi mất GPS & không có optical flow.
  3. Ghép 1-to-1 tối ưu theo chi phí + cập nhật tâm suy giảm Damped Welford.
  4. Suy luận Bayesian có trọng số thời gian & suy giảm niềm tin khi quay lại (revisit).
  5. Lọc xe đang chạy ngoài luồng (moving/transient filter), lọc nhiễu 1-frame nghiêm
     ngặt, gộp cụm chống trùng theo đồng-quan-sát (co-visibility), và đối soát chéo
     Xe <-> Ô đỗ (bao gồm xe đỗ ngoài vạch kẻ hợp lệ).
"""
from __future__ import annotations

import copy
import math
import threading
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple


def _slot_id_prefix(slot_id: str) -> str:
    s = str(slot_id or "").strip()
    if not s:
        return ""
    for sep in ("-", "_", ":"):
        if sep in s:
            return s.split(sep, 1)[0].strip()
    return s


def _median_float(vals: List[float]) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    n = len(s)
    mid = n // 2
    if n % 2 == 1:
        return float(s[mid])
    return 0.5 * (float(s[mid - 1]) + float(s[mid]))


def _identity_sim() -> Dict[str, float]:
    return {"a": 1.0, "b": 0.0, "tx": 0.0, "ty": 0.0}


def _compose_sim(s: Dict[str, float], m: Dict[str, float]) -> Dict[str, float]:
    return {
        "a": float(s["a"]) * float(m["a"]) - float(s["b"]) * float(m["b"]),
        "b": float(s["a"]) * float(m["b"]) + float(s["b"]) * float(m["a"]),
        "tx": float(s["a"]) * float(m["tx"]) - float(s["b"]) * float(m["ty"]) + float(s["tx"]),
        "ty": float(s["b"]) * float(m["tx"]) + float(s["a"]) * float(m["ty"]) + float(s["ty"]),
    }


def _invert_sim(m: Dict[str, float]) -> Dict[str, float]:
    a = float(m.get("a", 1.0))
    b = float(m.get("b", 0.0))
    tx = float(m.get("tx", 0.0))
    ty = float(m.get("ty", 0.0))
    det = a * a + b * b
    if det < 1e-6:
        return _identity_sim()
    ia = a / det
    ib = -b / det
    return {
        "a": ia,
        "b": ib,
        "tx": -(ia * tx - ib * ty),
        "ty": -(ib * tx + ia * ty),
    }


def _apply_sim(m: Dict[str, float], x: float, y: float) -> Tuple[float, float]:
    dx = x - 640.0
    dy = y - 360.0
    a = float(m.get("a", 1.0))
    b = float(m.get("b", 0.0))
    return (
        640.0 + a * dx - b * dy + float(m.get("tx", 0.0)),
        360.0 + b * dx + a * dy + float(m.get("ty", 0.0)),
    )


class PatrolLapManager:
    """Thread-safe full-lot spatiotemporal inference engine across a UAV patrol lap."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._active: bool = False
        self._lap_number: int = 0
        self._lap_id: str = ""
        self._started_at: str = ""
        self._started_mono: float = 0.0
        self._source: str = "uav"
        self._trigger_start: str = "manual"
        self._frames_scanned: int = 0
        self._valid_frames: int = 0
        self._waypoints_visited: set[int] = set()
        self._origin_lat: Optional[float] = None
        self._origin_lon: Optional[float] = None
        self._world_cam_x: float = 0.0
        self._world_cam_y: float = 0.0
        self._world_sim: Dict[str, float] = _identity_sim()
        self._prev_frame_anchors: List[Tuple[float, float, str, str]] = []
        self._last_coord_mode: str = "world_px"
        self._last_scan: Dict[str, Any] = {
            "vehicles": 0,
            "total_slots": 0,
            "occupied_slots": 0,
            "free_slots": 0,
            "scene_is_parking_lot": True,
        }
        self._peak_frame: Dict[str, int] = {"vehicles": 0, "total_slots": 0}
        self._slot_registry: List[Dict[str, Any]] = []
        self._vehicle_registry: List[Dict[str, Any]] = []
        self._latest_report: Optional[Dict[str, Any]] = None

    def is_active(self) -> bool:
        with self._lock:
            return self._active

    def has_data(self) -> bool:
        with self._lock:
            return bool(self._frames_scanned > 0 or self._slot_registry or self._vehicle_registry)

    def _reset_lap_locked(self, source: str = "uav", trigger_start: str = "manual") -> str:
        self._lap_number += 1
        self._active = True
        self._lap_id = f"LAP-{self._lap_number:03d}-{int(time.time())}"
        self._started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self._started_mono = time.monotonic()
        self._source = str(source or "uav")
        self._trigger_start = str(trigger_start or "manual")
        self._frames_scanned = 0
        self._valid_frames = 0
        self._waypoints_visited = set()
        self._origin_lat = None
        self._origin_lon = None
        self._world_cam_x = 0.0
        self._world_cam_y = 0.0
        self._world_sim = _identity_sim()
        self._prev_frame_anchors = []
        self._last_coord_mode = "world_px"
        self._last_scan = {
            "vehicles": 0,
            "total_slots": 0,
            "occupied_slots": 0,
            "free_slots": 0,
            "scene_is_parking_lot": True,
        }
        self._peak_frame = {"vehicles": 0, "total_slots": 0}
        self._slot_registry = []
        self._vehicle_registry = []
        return self._lap_id

    def start_lap(self, source: str = "uav", trigger_start: str = "manual") -> Dict[str, Any]:
        """Start a fresh UAV patrol lap, resetting registries cleanly."""
        with self._lock:
            self._reset_lap_locked(source=source, trigger_start=trigger_start)
            return self.get_live_summary()

    @staticmethod
    def _extract_slot_centroid(slot: Dict[str, Any], sx: float, sy: float) -> Optional[Tuple[float, float]]:
        pts = slot.get("polygon_xy") or slot.get("corners") or slot.get("polygon") or []
        if not pts:
            return None
        xs = [float(p[0]) * sx for p in pts if len(p) >= 2]
        ys = [float(p[1]) * sy for p in pts if len(p) >= 2]
        if not xs:
            return None
        return (sum(xs) / len(xs), sum(ys) / len(ys))

    @staticmethod
    def _extract_vehicle_centroid(veh: Dict[str, Any], sx: float, sy: float) -> Optional[Tuple[float, float]]:
        cxy = veh.get("center_xy")
        if isinstance(cxy, (list, tuple)) and len(cxy) >= 2:
            return (float(cxy[0]) * sx, float(cxy[1]) * sy)
        bbox = veh.get("bbox_xyxy") or veh.get("bbox")
        if isinstance(bbox, (list, tuple)) and len(bbox) >= 4:
            return (
                0.5 * (float(bbox[0]) + float(bbox[2])) * sx,
                0.5 * (float(bbox[1]) + float(bbox[3])) * sy,
            )
        return None

    @staticmethod
    def _has_valid_gps(gps: Optional[Dict[str, Any]]) -> bool:
        if not isinstance(gps, dict):
            return False
        try:
            lat = float(gps.get("lat") or 0.0)
            lon = float(gps.get("lon") or 0.0)
        except (TypeError, ValueError):
            return False
        return bool(
            math.isfinite(lat)
            and math.isfinite(lon)
            and (abs(lat) > 0.0001 or abs(lon) > 0.0001)
        )

    @staticmethod
    def _estimate_constellation_step(
        prev_anchors: List[Tuple[float, float, str, str]],
        cur_anchors: List[Tuple[float, float, str, str]],
    ) -> Tuple[float, float]:
        """Estimate rigid image-space translation (dx, dy) between consecutive frames via 1-to-1 consensus."""
        if len(prev_anchors) < 2 or len(cur_anchors) < 2:
            return (0.0, 0.0)

        candidates: List[Tuple[float, float]] = []
        for px, py, p_pref, p_trk in prev_anchors:
            for qx, qy, q_pref, q_trk in cur_anchors:
                if p_pref and q_pref and p_pref != q_pref:
                    continue
                dx = qx - px
                dy = qy - py
                if abs(dx) > 125.0 or abs(dy) > 125.0:
                    continue
                if math.hypot(dx, dy) > 135.0:
                    continue
                candidates.append((dx, dy))
        if not candidates:
            return (0.0, 0.0)

        tol = 18.0
        req_inliers = max(2, math.ceil(0.45 * min(len(prev_anchors), len(cur_anchors))))

        def _consensus_for_vec(vx: float, vy: float) -> Tuple[int, float, List[float], List[float]]:
            pairs: List[Tuple[float, int, int, float, float]] = []
            for pi, (px, py, p_pref, _) in enumerate(prev_anchors):
                for qi, (qx, qy, q_pref, _) in enumerate(cur_anchors):
                    if p_pref and q_pref and p_pref != q_pref:
                        continue
                    ex = (qx - px) - vx
                    ey = (qy - py) - vy
                    err = math.hypot(ex, ey)
                    if err <= tol:
                        pairs.append((err, pi, qi, qx - px, qy - py))
            pairs.sort(key=lambda item: item[0])
            used_p: set[int] = set()
            used_q: set[int] = set()
            dxs: List[float] = []
            dys: List[float] = []
            err_sum = 0.0
            for err, pi, qi, dx_v, dy_v in pairs:
                if pi in used_p or qi in used_q:
                    continue
                used_p.add(pi)
                used_q.add(qi)
                dxs.append(dx_v)
                dys.append(dy_v)
                err_sum += err
            return len(dxs), err_sum, dxs, dys

        best_cnt = 0
        best_err = 1e18
        best_dxs: List[float] = []
        best_dys: List[float] = []

        # Deduplicate close candidate hypotheses to keep runtime fast in dense lots
        sampled_vecs: List[Tuple[float, float]] = []
        for vx, vy in candidates:
            if not any(abs(vx - sx) < 6.0 and abs(vy - sy) < 6.0 for sx, sy in sampled_vecs):
                sampled_vecs.append((vx, vy))
            if len(sampled_vecs) >= 48:
                break

        for vx, vy in sampled_vecs:
            cnt, esum, dxs, dys = _consensus_for_vec(vx, vy)
            if cnt > best_cnt or (cnt == best_cnt and esum < best_err):
                best_cnt = cnt
                best_err = esum
                best_dxs = dxs
                best_dys = dys

        if best_cnt < req_inliers or not best_dxs:
            return (0.0, 0.0)

        med_dx = _median_float(best_dxs)
        med_dy = _median_float(best_dys)
        if math.hypot(med_dx, med_dy) < 10.0:
            return (0.0, 0.0)

        zero_cnt, _, _, _ = _consensus_for_vec(0.0, 0.0)
        if zero_cnt >= best_cnt - 1:
            return (0.0, 0.0)

        return (med_dx, med_dy)

    def _to_world_coords_locked(
        self,
        cx_1280: float,
        cy_1280: float,
        gps: Optional[Dict[str, Any]],
        world_offset: Tuple[float, float],
    ) -> Tuple[str, float, float]:
        if self._has_valid_gps(gps):
            lat = float(gps["lat"])
            lon = float(gps["lon"])
            if self._origin_lat is None or self._origin_lon is None:
                self._origin_lat = lat
                self._origin_lon = lon
            cos_lat = max(0.15, math.cos(math.radians(self._origin_lat)))
            east_m = (lon - self._origin_lon) * 111320.0 * cos_lat
            north_m = (lat - self._origin_lat) * 111320.0
            alt_rel = float(gps.get("alt_rel_m") or 12.0)
            m_per_px = max(0.015, max(5.0, alt_rel) * 0.0022)
            raw_hdg = gps.get("heading_deg")
            if raw_hdg is None:
                raw_hdg = gps.get("yaw_deg")
            hdg_rad = math.radians(float(raw_hdg or 0.0))
            cam_right = (cx_1280 - 640.0) * m_per_px
            cam_fwd = -(cy_1280 - 360.0) * m_per_px
            wx = east_m + cam_right * math.cos(hdg_rad) + cam_fwd * math.sin(hdg_rad)
            wy = north_m - cam_right * math.sin(hdg_rad) + cam_fwd * math.cos(hdg_rad)
            self._last_coord_mode = "gps_m"
            return ("gps_m", wx, wy)

        ox = float(world_offset[0]) if world_offset and len(world_offset) >= 2 else 0.0
        oy = float(world_offset[1]) if world_offset and len(world_offset) >= 2 else 0.0
        self._last_coord_mode = "world_px"
        if ox == 0.0 and oy == 0.0:
            wx, wy = _apply_sim(self._world_sim, cx_1280, cy_1280)
            return ("world_px", wx, wy)
        return (
            "world_px",
            cx_1280 - self._world_cam_x + ox,
            cy_1280 - self._world_cam_y + oy,
        )

    def ingest_frame(
        self,
        vehicles: List[Dict[str, Any]],
        slots: List[Dict[str, Any]],
        *,
        width: int = 1280,
        height: int = 720,
        source: str = "",
        gps: Optional[Dict[str, Any]] = None,
        world_offset: Tuple[float, float] = (0.0, 0.0),
        cam_step: Optional[Tuple[float, float]] = None,
        cam_step_sim: Optional[Dict[str, float]] = None,
        scene_is_parking_lot: bool = True,
        waypoint_seq: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Ingest one detection frame into the spatiotemporal inference registries."""
        with self._lock:
            if not self._active:
                self._reset_lap_locked(source=source or "uav", trigger_start="auto_stream")
            elif source:
                self._source = str(source)

            sx = 1280.0 / max(1.0, float(width or 1280))
            sy = 720.0 / max(1.0, float(height or 720))

            v_list = list(vehicles or [])
            s_list = list(slots or [])
            cur_occ = sum(
                1
                for s in s_list
                if s.get("occupancy") == "occupied" or bool(s.get("candidate_vehicle_ids"))
            )
            cur_total_slots = len(s_list)
            cur_free = max(0, cur_total_slots - cur_occ)

            self._frames_scanned += 1
            if waypoint_seq is not None:
                self._waypoints_visited.add(int(waypoint_seq))

            if not scene_is_parking_lot:
                self._prev_frame_anchors = []
                self._last_scan = {
                    "vehicles": 0,
                    "total_slots": 0,
                    "occupied_slots": 0,
                    "free_slots": 0,
                    "scene_is_parking_lot": False,
                }
                return self.get_live_summary()

            self._last_scan = {
                "vehicles": len(v_list),
                "total_slots": cur_total_slots,
                "occupied_slots": cur_occ,
                "free_slots": cur_free,
                "scene_is_parking_lot": True,
            }
            self._valid_frames += 1
            frame_idx = self._valid_frames
            if len(v_list) > self._peak_frame["vehicles"]:
                self._peak_frame["vehicles"] = len(v_list)
            if cur_total_slots > self._peak_frame["total_slots"]:
                self._peak_frame["total_slots"] = cur_total_slots

            # Pre-extract centroids and update Constellation camera motion when GPS is absent
            cur_slot_items: List[Dict[str, Any]] = []
            cur_anchors: List[Tuple[float, float, str, str]] = []
            for s in s_list:
                cent = self._extract_slot_centroid(s, sx, sy)
                if cent is None:
                    continue
                sid_str = str(s.get("slot_id") or "").strip()
                trk_id = s.get("track_id")
                trk_str = str(trk_id).strip() if trk_id is not None else ""
                cur_anchors.append((cent[0], cent[1], _slot_id_prefix(sid_str), trk_str))
                cur_slot_items.append({"raw": s, "cx": cent[0], "cy": cent[1], "sid": sid_str, "trk": trk_str})

            cur_veh_items: List[Dict[str, Any]] = []
            for v in v_list:
                cent = self._extract_vehicle_centroid(v, sx, sy)
                if cent is None:
                    continue
                trk_id = v.get("track_id") or v.get("vehicle_index")
                trk_str = str(trk_id).strip() if trk_id is not None else ""
                cur_veh_items.append({"raw": v, "cx": cent[0], "cy": cent[1], "trk": trk_str})

            has_gps = self._has_valid_gps(gps)
            ox = float(world_offset[0]) if world_offset and len(world_offset) >= 2 else 0.0
            oy = float(world_offset[1]) if world_offset and len(world_offset) >= 2 else 0.0
            if not has_gps:
                if cam_step_sim is not None and (
                    abs(float(cam_step_sim.get("b", 0.0))) > 0.002
                    or abs(float(cam_step_sim.get("a", 1.0)) - 1.0) > 0.002
                    or math.hypot(float(cam_step_sim.get("tx", 0.0)), float(cam_step_sim.get("ty", 0.0))) > 0.2
                ):
                    next_w = _compose_sim(self._world_sim, _invert_sim(cam_step_sim))
                    sc_w = math.hypot(next_w["a"], next_w["b"]) or 1.0
                    c_sc = max(0.65, min(1.55, sc_w))
                    fac = c_sc / sc_w
                    self._world_sim = {
                        "a": next_w["a"] * fac,
                        "b": next_w["b"] * fac,
                        "tx": next_w["tx"],
                        "ty": next_w["ty"],
                    }
                    self._world_cam_x = -self._world_sim["tx"]
                    self._world_cam_y = -self._world_sim["ty"]
                elif cam_step is not None and (abs(float(cam_step[0])) + abs(float(cam_step[1])) > 0.2):
                    self._world_sim = _compose_sim(self._world_sim, {"a": 1.0, "b": 0.0, "tx": -float(cam_step[0]), "ty": -float(cam_step[1])})
                    self._world_cam_x = -self._world_sim["tx"]
                    self._world_cam_y = -self._world_sim["ty"]
                elif ox == 0.0 and oy == 0.0:
                    step_dx, step_dy = self._estimate_constellation_step(self._prev_frame_anchors, cur_anchors)
                    if step_dx != 0.0 or step_dy != 0.0:
                        self._world_sim = _compose_sim(self._world_sim, {"a": 1.0, "b": 0.0, "tx": -step_dx, "ty": -step_dy})
                        self._world_cam_x = -self._world_sim["tx"]
                        self._world_cam_y = -self._world_sim["ty"]

            self._prev_frame_anchors = cur_anchors

            # Project current detections into world coordinates
            for item in cur_slot_items:
                cm, wx, wy = self._to_world_coords_locked(item["cx"], item["cy"], gps, world_offset)
                item["coord_mode"] = cm
                item["wx"] = wx
                item["wy"] = wy

            for item in cur_veh_items:
                cm, wx, wy = self._to_world_coords_locked(item["cx"], item["cy"], gps, world_offset)
                item["coord_mode"] = cm
                item["wx"] = wx
                item["wy"] = wy

            # 1-to-1 optimal spatial matching for Slots + Bayesian occupancy belief update
            slot_pairs: List[Tuple[float, int, int]] = []
            for di, item in enumerate(cur_slot_items):
                cm = item["coord_mode"]
                wx, wy = item["wx"], item["wy"]
                slot_dist_thr = 2.4 if cm == "gps_m" else 52.0
                same_id_thr = 2.0 if cm == "gps_m" else 42.0
                trk_str = item["trk"]
                sid_str = item["sid"]
                for ri, rec in enumerate(self._slot_registry):
                    if rec["coord_mode"] != cm:
                        continue
                    d = math.hypot(wx - rec["wx"], wy - rec["wy"])
                    if trk_str and rec["track_id"] == trk_str and d < slot_dist_thr * 2.5:
                        slot_pairs.append((d * 0.6, di, ri))
                    elif sid_str and rec["slot_id"] == sid_str and d < same_id_thr:
                        slot_pairs.append((d * 0.7, di, ri))
                    elif d < slot_dist_thr:
                        slot_pairs.append((d, di, ri))

            slot_pairs.sort(key=lambda x: x[0])
            used_slot_det: set[int] = set()
            used_slot_rec: set[int] = set()

            for _, di, ri in slot_pairs:
                if di in used_slot_det or ri in used_slot_rec:
                    continue
                used_slot_det.add(di)
                used_slot_rec.add(ri)
                item = cur_slot_items[di]
                s = item["raw"]
                rec = self._slot_registry[ri]
                is_occ = (s.get("occupancy") == "occupied") or bool(s.get("candidate_vehicle_ids"))
                conf_s = min(
                    0.98,
                    max(
                        0.55,
                        float(s.get("confidence") or (s.get("source_result") or {}).get("confidence_score") or 0.90),
                    ),
                )
                w_ev = 0.65 + 1.15 * (conf_s - 0.50)
                has_car_link = bool(s.get("candidate_vehicle_ids") or s.get("vehicle_matches"))
                if frame_idx - rec["last_frame"] >= 6:
                    rec["occ_log_odds"] *= 0.55
                    rec["pass_count"] += 1
                if is_occ:
                    rec["occ_log_odds"] = min(6.0, rec["occ_log_odds"] + w_ev + (0.35 if has_car_link else 0.0))
                else:
                    rec["occ_log_odds"] = max(-6.0, rec["occ_log_odds"] - w_ev)

                n = rec["seen_count"] + 1
                rec["seen_count"] = n
                rec["occ_votes"] += 1 if is_occ else 0
                rec["free_votes"] += 0 if is_occ else 1
                alpha = max(0.08, 1.0 / float(min(n, 12)))
                rec["wx"] = rec["wx"] * (1.0 - alpha) + item["wx"] * alpha
                rec["wy"] = rec["wy"] * (1.0 - alpha) + item["wy"] * alpha
                rec["last_frame"] = frame_idx
                if len(rec["seen_frames"]) < 512:
                    rec["seen_frames"].add(frame_idx)
                if conf_s > rec["max_conf"]:
                    rec["max_conf"] = conf_s
                if n == 2 and rec["initial_occ"] is None:
                    rec["initial_occ"] = rec["occ_log_odds"] > 0.08

            for di, item in enumerate(cur_slot_items):
                if di in used_slot_det:
                    continue
                s = item["raw"]
                is_occ = (s.get("occupancy") == "occupied") or bool(s.get("candidate_vehicle_ids"))
                conf_s = min(
                    0.98,
                    max(
                        0.55,
                        float(s.get("confidence") or (s.get("source_result") or {}).get("confidence_score") or 0.90),
                    ),
                )
                w_ev = 0.65 + 1.15 * (conf_s - 0.50)
                has_car_link = bool(s.get("candidate_vehicle_ids") or s.get("vehicle_matches"))
                init_ll = (w_ev + (0.35 if has_car_link else 0.0)) if is_occ else -w_ev
                self._slot_registry.append(
                    {
                        "coord_mode": item["coord_mode"],
                        "wx": item["wx"],
                        "wy": item["wy"],
                        "seen_count": 1,
                        "occ_votes": 1 if is_occ else 0,
                        "free_votes": 0 if is_occ else 1,
                        "occ_log_odds": init_ll,
                        "initial_occ": None,
                        "max_conf": conf_s,
                        "slot_id": item["sid"],
                        "track_id": item["trk"],
                        "first_frame": frame_idx,
                        "last_frame": frame_idx,
                        "pass_count": 1,
                        "seen_frames": {frame_idx},
                    }
                )

            # Determine which vehicles in THIS frame sit inside a slot bay (linked_slot_hits)
            cur_veh_linked: set[int] = set()
            for vi, vitem in enumerate(cur_veh_items):
                cm = vitem["coord_mode"]
                link_thr = 1.95 if cm == "gps_m" else 48.0
                for sitem in cur_slot_items:
                    if sitem["coord_mode"] == cm and math.hypot(vitem["wx"] - sitem["wx"], vitem["wy"] - sitem["wy"]) <= link_thr:
                        cur_veh_linked.add(vi)
                        break

            # 1-to-1 optimal spatial matching for Vehicles
            veh_pairs: List[Tuple[float, int, int]] = []
            for di, item in enumerate(cur_veh_items):
                cm = item["coord_mode"]
                wx, wy = item["wx"], item["wy"]
                veh_dist_thr = 2.2 if cm == "gps_m" else 48.0
                trk_str = item["trk"]
                for ri, rec in enumerate(self._vehicle_registry):
                    if rec["coord_mode"] != cm:
                        continue
                    d_mean = math.hypot(wx - rec["wx"], wy - rec["wy"])
                    d_last = math.hypot(wx - rec["last_wx"], wy - rec["last_wy"])
                    d = min(d_mean, d_last)
                    if trk_str and rec["track_id"] == trk_str and d < veh_dist_thr * 2.5:
                        veh_pairs.append((d * 0.65, di, ri))
                    elif d < veh_dist_thr:
                        veh_pairs.append((d, di, ri))

            veh_pairs.sort(key=lambda x: x[0])
            used_veh_det: set[int] = set()
            used_veh_rec: set[int] = set()

            for _, di, ri in veh_pairs:
                if di in used_veh_det or ri in used_veh_rec:
                    continue
                used_veh_det.add(di)
                used_veh_rec.add(ri)
                item = cur_veh_items[di]
                v = item["raw"]
                rec = self._vehicle_registry[ri]
                conf_v = min(0.99, max(0.15, float(v.get("confidence") or 0.85)))
                n = rec["seen_count"] + 1
                rec["seen_count"] = n
                alpha = max(0.08, 1.0 / float(min(n, 12)))
                rec["wx"] = rec["wx"] * (1.0 - alpha) + item["wx"] * alpha
                rec["wy"] = rec["wy"] * (1.0 - alpha) + item["wy"] * alpha
                rec["last_wx"] = item["wx"]
                rec["last_wy"] = item["wy"]
                rec["last_frame"] = frame_idx
                if di in cur_veh_linked:
                    rec["linked_slot_hits"] += 1
                if len(rec["seen_frames"]) < 512:
                    rec["seen_frames"].add(frame_idx)
                if conf_v > rec["max_conf"]:
                    rec["max_conf"] = conf_v

            for di, item in enumerate(cur_veh_items):
                if di in used_veh_det:
                    continue
                v = item["raw"]
                conf_v = min(0.99, max(0.15, float(v.get("confidence") or 0.85)))
                self._vehicle_registry.append(
                    {
                        "coord_mode": item["coord_mode"],
                        "wx": item["wx"],
                        "wy": item["wy"],
                        "first_wx": item["wx"],
                        "first_wy": item["wy"],
                        "last_wx": item["wx"],
                        "last_wy": item["wy"],
                        "seen_count": 1,
                        "max_conf": conf_v,
                        "track_id": item["trk"],
                        "linked_slot_hits": 1 if di in cur_veh_linked else 0,
                        "first_frame": frame_idx,
                        "last_frame": frame_idx,
                        "seen_frames": {frame_idx},
                    }
                )

            return self.get_live_summary()

    def _compute_counts_locked(self) -> Dict[str, Any]:
        min_seen = 2 if self._valid_frames >= 3 else 1

        # 1. Strict noise rejection for slots
        confirmed_slots_raw = [rec for rec in self._slot_registry if rec["seen_count"] >= min_seen]
        noise_rejected = len(self._slot_registry) - len(confirmed_slots_raw)
        if not confirmed_slots_raw and self._slot_registry and self._valid_frames < 3:
            confirmed_slots_raw = list(self._slot_registry)
            noise_rejected = 0

        # 2. Co-visibility-aware slot cluster merge (never merge simultaneously visible adjacent slots)
        slots_sorted = sorted(
            confirmed_slots_raw,
            key=lambda r: (r["seen_count"], r["max_conf"]),
            reverse=True,
        )
        merged_slots: List[Dict[str, Any]] = []
        duplicates_merged = 0
        for rec in slots_sorted:
            cm = rec["coord_mode"]
            merge_thr = 2.1 if cm == "gps_m" else 48.0
            merged = False
            for mrec in merged_slots:
                if mrec["coord_mode"] != cm:
                    continue
                if not mrec["seen_frames"].isdisjoint(rec["seen_frames"]):
                    continue
                if math.hypot(rec["wx"] - mrec["wx"], rec["wy"] - mrec["wy"]) < merge_thr:
                    tot_w = float(mrec["seen_count"] + rec["seen_count"])
                    mrec["wx"] = (mrec["wx"] * mrec["seen_count"] + rec["wx"] * rec["seen_count"]) / max(1.0, tot_w)
                    mrec["wy"] = (mrec["wy"] * mrec["seen_count"] + rec["wy"] * rec["seen_count"]) / max(1.0, tot_w)
                    mrec["seen_count"] += rec["seen_count"]
                    mrec["occ_votes"] += rec["occ_votes"]
                    mrec["free_votes"] += rec["free_votes"]
                    mrec["seen_frames"].update(rec["seen_frames"])
                    mrec["max_conf"] = max(mrec["max_conf"], rec["max_conf"])
                    if rec["last_frame"] > mrec["last_frame"]:
                        mrec["occ_log_odds"] = rec["occ_log_odds"] + 0.35 * mrec["occ_log_odds"]
                        mrec["last_frame"] = rec["last_frame"]
                    else:
                        mrec["occ_log_odds"] = mrec["occ_log_odds"] + 0.35 * rec["occ_log_odds"]
                    duplicates_merged += 1
                    merged = True
                    break
            if not merged:
                merged_slots.append(
                    {
                        **rec,
                        "seen_frames": set(rec["seen_frames"]),
                    }
                )

        # 3. Filter vehicles: strict min_seen + moving/transient aisle vehicle removal
        confirmed_vehs_raw = [rec for rec in self._vehicle_registry if rec["seen_count"] >= min_seen]
        noise_rejected += len(self._vehicle_registry) - len(confirmed_vehs_raw)
        if not confirmed_vehs_raw and self._vehicle_registry and self._valid_frames < 3:
            confirmed_vehs_raw = list(self._vehicle_registry)

        stationary_vehs: List[Dict[str, Any]] = []
        transient_filtered = 0
        for rec in confirmed_vehs_raw:
            cm = rec["coord_mode"]
            move_thr = 4.5 if cm == "gps_m" else 110.0
            disp = math.hypot(rec["last_wx"] - rec["first_wx"], rec["last_wy"] - rec["first_wy"])
            if rec["linked_slot_hits"] == 0 and disp > move_thr:
                transient_filtered += 1
                continue
            stationary_vehs.append(rec)

        vehs_sorted = sorted(
            stationary_vehs,
            key=lambda r: (r["seen_count"], r["max_conf"]),
            reverse=True,
        )
        merged_vehs: List[Dict[str, Any]] = []
        for rec in vehs_sorted:
            cm = rec["coord_mode"]
            merge_thr = 2.0 if cm == "gps_m" else 44.0
            merged = False
            for mrec in merged_vehs:
                if mrec["coord_mode"] != cm:
                    continue
                if not mrec["seen_frames"].isdisjoint(rec["seen_frames"]):
                    continue
                if math.hypot(rec["wx"] - mrec["wx"], rec["wy"] - mrec["wy"]) < merge_thr:
                    tot_w = float(mrec["seen_count"] + rec["seen_count"])
                    mrec["wx"] = (mrec["wx"] * mrec["seen_count"] + rec["wx"] * rec["seen_count"]) / max(1.0, tot_w)
                    mrec["wy"] = (mrec["wy"] * mrec["seen_count"] + rec["wy"] * rec["seen_count"]) / max(1.0, tot_w)
                    mrec["seen_count"] += rec["seen_count"]
                    mrec["seen_frames"].update(rec["seen_frames"])
                    mrec["max_conf"] = max(mrec["max_conf"], rec["max_conf"])
                    duplicates_merged += 1
                    merged = True
                    break
            if not merged:
                merged_vehs.append({**rec, "seen_frames": set(rec["seen_frames"])})

        # 4. Joint Vehicle <-> Slot Cross-Verification
        unslotted_vehicles = 0
        for vrec in merged_vehs:
            cm = vrec["coord_mode"]
            match_thr = 1.95 if cm == "gps_m" else 48.0
            best_s = None
            best_d = match_thr
            for srec in merged_slots:
                if srec["coord_mode"] != cm:
                    continue
                d = math.hypot(vrec["wx"] - srec["wx"], vrec["wy"] - srec["wy"])
                if d < best_d:
                    best_d = d
                    best_s = srec
            if best_s is not None:
                if -1.0 < best_s["occ_log_odds"] <= 0.12 and vrec["seen_count"] >= min_seen and vrec["max_conf"] >= 0.65:
                    best_s["occ_log_odds"] += 0.9
            elif float(vrec.get("max_conf", 0.0)) >= 0.60:
                unslotted_vehicles += 1

        occ_slots = sum(1 for rec in merged_slots if rec["occ_log_odds"] > 0.08)
        total_slots = len(merged_slots)
        free_slots = max(0, total_slots - occ_slots)
        total_vehicles = occ_slots + unslotted_vehicles
        occ_rate = round((occ_slots / total_slots) * 100.0, 1) if total_slots > 0 else 0.0

        revisit_state_changes = sum(
            1
            for rec in merged_slots
            if rec.get("initial_occ") is not None and (rec["occ_log_odds"] > 0.08) != bool(rec["initial_occ"])
        )
        avg_obs = (
            round(sum(r["seen_count"] for r in merged_slots) / float(total_slots), 1)
            if total_slots > 0
            else 0.0
        )
        if total_slots > 0:
            mean_post = sum(1.0 / (1.0 + math.exp(-min(6.0, abs(r["occ_log_odds"])))) for r in merged_slots) / float(total_slots)
            conf_pct = round(min(99.5, mean_post * 100.0), 1)
        else:
            conf_pct = 0.0

        return {
            "total_vehicles": int(total_vehicles),
            "total_slots": int(total_slots),
            "occupied_slots": int(occ_slots),
            "free_slots": int(free_slots),
            "occupancy_rate_pct": float(occ_rate),
            "reasoning": {
                "coord_frame": self._last_coord_mode,
                "duplicates_merged": int(duplicates_merged),
                "noise_rejected": int(noise_rejected),
                "transient_filtered": int(transient_filtered),
                "revisit_state_changes": int(revisit_state_changes),
                "unslotted_vehicles": int(unslotted_vehicles),
                "avg_slot_observations": float(avg_obs),
                "confidence_pct": float(conf_pct),
            },
        }

    def get_live_summary(self) -> Dict[str, Any]:
        with self._lock:
            agg = self._compute_counts_locked()
            dur = round(max(0.0, time.monotonic() - self._started_mono), 1) if self._started_mono > 0 else 0.0
            return {
                "active": bool(self._active),
                "lap_number": int(self._lap_number),
                "lap_id": self._lap_id,
                "started_at": self._started_at,
                "source": self._source,
                "trigger_start": self._trigger_start,
                "duration_sec": dur,
                "frames_scanned": int(self._frames_scanned),
                "valid_frames": int(self._valid_frames),
                "waypoints_visited": sorted(self._waypoints_visited),
                **agg,
                "last_scan": dict(self._last_scan),
                "peak_frame": dict(self._peak_frame),
            }

    def set_latest_report(self, report: Dict[str, Any]) -> None:
        with self._lock:
            self._latest_report = copy.deepcopy(report)

    def get_latest_report(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self._latest_report) if self._latest_report else None

    def complete_lap(
        self,
        trigger_reason: str = "manual",
        external_summary: Optional[Dict[str, Any]] = None,
        source_override: str = "",
    ) -> Dict[str, Any]:
        """Finalize current lap into a canonical consolidated full-lot report."""
        with self._lock:
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            if self._lap_number == 0:
                self._lap_number = 1
            lap_id = self._lap_id or f"LAP-{self._lap_number:03d}-{int(time.time())}"
            dur = round(max(0.0, time.monotonic() - self._started_mono), 1) if self._started_mono > 0 else 0.0
            agg = self._compute_counts_locked()
            last_scan = dict(self._last_scan)
            peak_frame = dict(self._peak_frame)
            frames_scanned = int(self._frames_scanned)
            valid_frames = int(self._valid_frames)
            waypoints = sorted(self._waypoints_visited)
            src = str(source_override or self._source or "uav")
            reasoning = dict(agg.get("reasoning") or {})
            agg_method = "spatiotemporal_bayesian_constellation_v2"

            if isinstance(external_summary, dict):
                ext_occ = max(0, int(external_summary.get("occupied_slots", agg["occupied_slots"]) or 0))
                ext_free = max(0, int(external_summary.get("free_slots", agg["free_slots"]) or 0))
                ext_tot_s = max(ext_occ + ext_free, int(external_summary.get("total_slots", 0) or 0))
                ext_free = max(0, ext_tot_s - ext_occ)
                ext_veh = max(ext_occ, int(external_summary.get("total_vehicles", agg["total_vehicles"]) or 0))
                agg = {
                    "total_vehicles": ext_veh,
                    "total_slots": ext_tot_s,
                    "occupied_slots": ext_occ,
                    "free_slots": ext_free,
                    "occupancy_rate_pct": round((ext_occ / ext_tot_s) * 100.0, 1) if ext_tot_s > 0 else 0.0,
                }
                if isinstance(external_summary.get("reasoning"), dict):
                    reasoning = dict(external_summary["reasoning"])
                if external_summary.get("aggregation_method"):
                    agg_method = str(external_summary["aggregation_method"])
                if external_summary.get("lap_id"):
                    lap_id = str(external_summary["lap_id"])
                if external_summary.get("duration_sec") is not None:
                    dur = round(max(0.0, float(external_summary["duration_sec"])), 1)
                if external_summary.get("frames_scanned") is not None:
                    frames_scanned = max(0, int(external_summary["frames_scanned"]))
                if external_summary.get("valid_frames") is not None:
                    valid_frames = max(0, int(external_summary["valid_frames"]))
                if isinstance(external_summary.get("last_scan"), dict):
                    ls = external_summary["last_scan"]
                    last_scan = {
                        "vehicles": max(0, int(ls.get("vehicles", 0) or 0)),
                        "total_slots": max(0, int(ls.get("total_slots", 0) or 0)),
                        "occupied_slots": max(0, int(ls.get("occupied_slots", 0) or 0)),
                        "free_slots": max(0, int(ls.get("free_slots", 0) or 0)),
                        "scene_is_parking_lot": bool(ls.get("scene_is_parking_lot", True)),
                    }
                if isinstance(external_summary.get("peak_frame"), dict):
                    pf = external_summary["peak_frame"]
                    peak_frame = {
                        "vehicles": max(0, int(pf.get("vehicles", 0) or 0)),
                        "total_slots": max(0, int(pf.get("total_slots", 0) or 0)),
                    }
                if isinstance(external_summary.get("waypoints_visited"), list):
                    waypoints = [int(w) for w in external_summary["waypoints_visited"]]

            report = {
                "schema": "dsmart.uav.patrol_report.v1",
                "lap_id": lap_id,
                "lap_number": int(self._lap_number),
                "completed_at": now_str,
                "source": src,
                "trigger_reason": str(trigger_reason or "manual"),
                "duration_sec": dur,
                "frames_scanned": frames_scanned,
                "valid_frames": valid_frames,
                "waypoints_visited": waypoints,
                "total_vehicles": agg["total_vehicles"],
                "total_slots": agg["total_slots"],
                "occupied_slots": agg["occupied_slots"],
                "free_slots": agg["free_slots"],
                "occupancy_rate_pct": agg["occupancy_rate_pct"],
                "last_scan": last_scan,
                "peak_frame": peak_frame,
                "aggregation_method": agg_method,
                "reasoning": reasoning,
            }
            self._active = False
            self._latest_report = copy.deepcopy(report)
            return report
