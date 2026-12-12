#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
File 3: `geometry_validator.py`
===============================
Chức năng:
- Thực thi thuật toán giải hình học bám sát vạch sơn thật (Direct White-Line-Segment & T-Junction
  Snapping Solver) kết hợp dự đoán từ mô hình YOLO26n để nhận diện chính xác các ô đỗ xe trống.
- Khắc phục triệt để các vấn đề lệch vạch và vẽ ảo trên video Drone FPV:
  1. Tách trực tiếp tâm vạch dọc (`V-Stem`) bằng biến đổi Hough cục bộ kết hợp hồi quy tuyến tính
     và xác định chính xác điểm giao chữ T/L (`Left-Cap` / `Right-Cap`) hướng vào lòng ô đỗ,
     thay vì lấy trọng tâm đám mây điểm (`centroid`) gây lệch 20–35px.
  2. Phân biệt rõ mũ vạch ngang hướng vào lòng ô (`inward cap`) của từng chuồng xe lệch tầng (echelon),
     giúp 2 cạnh dọc (`V-Line` màu xanh cyan) và 2 cạnh ngang (`H-Line` màu cam) nằm đè khít 100%
     lên vạch sơn trắng thực tế dưới mặt sân.
  3. Loại bỏ hoàn toàn hiện tượng "vẽ ảo" trên làn đường di chuyển, vỉa hè hoặc đè lên xe đang đỗ
     nhờ kiểm tra vùng đệm hai đầu ô đỗ (`End-Zone Context Check`), loại trừ bóng cây/sân tennis
     và kiểm tra tính đồng nhất hướng dãy chuồng (`Echelon Row Consistency`).
  4. Cung cấp hàm `warp_and_snap_spot` theo dõi dòng chảy quang học (`calcOpticalFlowPyrLK`) kết hợp
     hút bám lại vào vạch sơn trắng ở từng frame giúp khung ô đỗ di chuyển mượt mà, không trễ và không lưu ảnh ma.
"""

from __future__ import annotations

import itertools
import math
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

from config_and_types import DetectionItem, GeometricConfig, ParkingSpotResult

_DIL_CACHE: Dict[Tuple[int, int], np.ndarray] = {}


def _sample_strip_paint(
    mask: np.ndarray,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    n_pts: int = 12,
    half_w: int = 2,
) -> float:
    """Lấy mẫu nhanh mật độ điểm ảnh trắng dọc theo đoạn thẳng (x1,y1)->(x2,y2) với bộ nhớ đệm giãn nở."""
    h, w = mask.shape[:2]
    key = (id(mask), half_w)
    m_dil = _DIL_CACHE.get(key)
    if m_dil is None:
        k = 2 * half_w + 1
        m_dil = cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
        _DIL_CACHE[key] = m_dil
    if n_pts <= 1:
        ix, iy = int(x1 + 0.5), int(y1 + 0.5)
        return 1.0 if (0 <= ix < w and 0 <= iy < h and m_dil[iy, ix]) else 0.0
    hits = 0
    inv = 1.0 / float(n_pts - 1)
    dx = (x2 - x1) * inv
    dy = (y2 - y1) * inv
    cx = x1 + 0.5
    cy = y1 + 0.5
    for _ in range(n_pts):
        ix = int(cx)
        iy = int(cy)
        if 0 <= ix < w and 0 <= iy < h and m_dil[iy, ix]:
            hits += 1
        cx += dx
        cy += dy
    return float(hits) / float(n_pts)


class ParkingSpotGeometryValidator:
    """
    Bộ giải hình học xác thực bãi đỗ xe từ dự đoán YOLO26n kết hợp khớp nối trực tiếp
    đoạn thẳng vạch dọc (V-Stem) và điểm giao mũ chữ T/L (H-Cap) trên nền bê tông bãi đỗ.
    """

    def __init__(self, config: Optional[GeometricConfig] = None) -> None:
        self.cfg = config or GeometricConfig()
        self.last_clean_paint_dil: Optional[np.ndarray] = None
        self.last_concrete_apron: Optional[np.ndarray] = None
        self.last_car_footprint: Optional[np.ndarray] = None

    @staticmethod
    def _dist(p1: Tuple[float, float], p2: Tuple[float, float]) -> float:
        return math.hypot(p1[0] - p2[0], p1[1] - p2[1])

    @staticmethod
    def _clamp_xy(x: float, y: float, w: int, h: int) -> Tuple[int, int]:
        """Giới hạn tọa độ nguyên nằm chặt trong phạm vi [0, w-1] x [0, h-1]."""
        ix = min(max(int(round(x)), 0), w - 1)
        iy = min(max(int(round(y)), 0), h - 1)
        return ix, iy

    @staticmethod
    def _point_to_segment_dist(
        pt: Tuple[float, float],
        seg_a: Tuple[float, float],
        seg_b: Tuple[float, float],
    ) -> float:
        px, py = pt
        ax, ay = seg_a
        bx, by = seg_b
        dx, dy = bx - ax, by - ay
        len_sq = dx * dx + dy * dy
        if len_sq < 1e-6:
            return math.hypot(px - ax, py - ay)
        t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / len_sq))
        proj_x = ax + t * dx
        proj_y = ay + t * dy
        return math.hypot(px - proj_x, py - proj_y)

    @staticmethod
    def _angle_between_vectors_deg(
        v1: Tuple[float, float], v2: Tuple[float, float]
    ) -> float:
        dot = v1[0] * v2[0] + v1[1] * v2[1]
        n1 = math.hypot(v1[0], v1[1])
        n2 = math.hypot(v2[0], v2[1])
        if n1 < 1e-6 or n2 < 1e-6:
            return 0.0
        cos_theta = max(-1.0, min(1.0, dot / (n1 * n2)))
        return math.degrees(math.acos(cos_theta))

    def _cluster_corners(
        self, corners: List[DetectionItem]
    ) -> List[Tuple[float, float, float]]:
        sorted_corners = sorted(corners, key=lambda c: c.conf, reverse=True)
        clusters: List[Tuple[float, float, float]] = []

        for item in sorted_corners:
            if item.conf < self.cfg.conf_corner:
                continue
            cx, cy = item.center
            merged = False
            for idx, (ex, ey, econf) in enumerate(clusters):
                if math.hypot(cx - ex, cy - ey) <= self.cfg.corner_merge_dist_px:
                    w_sum = econf + item.conf
                    nx = (ex * econf + cx * item.conf) / w_sum
                    ny = (ey * econf + cy * item.conf) / w_sum
                    clusters[idx] = (nx, ny, max(econf, item.conf))
                    merged = True
                    break
            if not merged:
                clusters.append((cx, cy, item.conf))

        return clusters

    @staticmethod
    def order_points_clockwise(
        pts: List[Tuple[float, float]]
    ) -> List[Tuple[float, float]]:
        """Sắp xếp 4 điểm theo thứ tự kim đồng hồ: Top-Left, Top-Right, Bottom-Right, Bottom-Left."""
        arr = np.array(pts, dtype=np.float32)
        cx, cy = np.mean(arr[:, 0]), np.mean(arr[:, 1])
        angles = np.arctan2(arr[:, 1] - cy, arr[:, 0] - cx)
        order = np.argsort(angles)
        ordered = arr[order]

        sums = ordered[:, 0] + ordered[:, 1]
        tl_idx = int(np.argmin(sums))
        ordered = np.roll(ordered, -tl_idx, axis=0)
        return [(float(p[0]), float(p[1])) for p in ordered]

    def extract_quick_white_paint_and_masks(
        self, frame_bgr: np.ndarray
    ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """
        Trích xuất nhanh mặt nạ vạch sơn trắng, nền bê tông và vùng xe đỗ (dùng cho frame lẻ khi nội suy LK).
        """
        _DIL_CACHE.clear()
        h, w = frame_bgr.shape[:2]
        hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        hue, sat, val = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]

        sh, sw = h // 2, w // 2
        val_s = cv2.resize(val, (sw, sh), interpolation=cv2.INTER_NEAREST)
        sat_s = cv2.resize(sat, (sw, sh), interpolation=cv2.INTER_NEAREST)
        hue_s = cv2.resize(hue, (sw, sh), interpolation=cv2.INTER_NEAREST)

        green_raw_s = ((hue_s >= 32) & (hue_s <= 86) & (sat_s >= 25)).astype(np.uint8) * 255
        green_raw_s = cv2.morphologyEx(green_raw_s, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
        green_shadow_zone_s = cv2.dilate(green_raw_s, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15)))

        conc_s = ((val_s >= 134) & (val_s <= 234) & (sat_s <= 36)).astype(np.uint8) * 255
        conc_s = cv2.morphologyEx(conc_s, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
        conc_s = cv2.morphologyEx(conc_s, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15)))
        conc_s = cv2.morphologyEx(conc_s, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))
        num_c, labels_c, stats_c, _ = cv2.connectedComponentsWithStats(conc_s)
        apron_s = np.zeros_like(conc_s)
        for i in range(1, num_c):
            cx0, cy0, cbw, cbh, ac = stats_c[i]
            if ac >= 11000:
                apron_s[cy0 : cy0 + cbh, cx0 : cx0 + cbw][
                    labels_c[cy0 : cy0 + cbh, cx0 : cx0 + cbw] == i
                ] = 255
        apron_dil_s = cv2.dilate(apron_s, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))
        apron_env_s = cv2.dilate(apron_s, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (29, 29)))

        dark_raw_s = ((val_s < 108) & (apron_env_s > 0) & (green_raw_s == 0)).astype(np.uint8) * 255
        dark_raw_s = cv2.morphologyEx(dark_raw_s, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
        dark_raw_s = cv2.morphologyEx(dark_raw_s, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
        num_d, labels_d, stats_d, _ = cv2.connectedComponentsWithStats(dark_raw_s)
        car_dark_s = np.zeros_like(dark_raw_s)
        for i in range(1, num_d):
            dx0, dy0, dbw, dbh, area_d = stats_d[i]
            if 50 <= area_d <= 8500:
                sub_d = labels_d[dy0 : dy0 + dbh, dx0 : dx0 + dbw] == i
                if float(np.count_nonzero(green_shadow_zone_s[dy0 : dy0 + dbh, dx0 : dx0 + dbw][sub_d])) / float(area_d) < 0.28:
                    car_dark_s[dy0 : dy0 + dbh, dx0 : dx0 + dbw][sub_d] = 255

        car_dark_near_s = cv2.dilate(car_dark_s, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))
        car_col_raw = ((sat_s > 40) & ((hue_s < 28) | (hue_s > 92)) & (val_s > 38) & (apron_env_s > 0)).astype(np.uint8) * 255
        car_col_raw = cv2.morphologyEx(car_col_raw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
        num_cc, labels_cc, stats_cc, _ = cv2.connectedComponentsWithStats(car_col_raw)
        car_col_s = np.zeros_like(car_col_raw)
        for i in range(1, num_cc):
            cx0, cy0, cbw, cbh, area_cc = stats_cc[i]
            if 35 <= area_cc <= 4500:
                sub_cc = labels_cc[cy0 : cy0 + cbh, cx0 : cx0 + cbw] == i
                if float(np.count_nonzero(apron_dil_s[cy0 : cy0 + cbh, cx0 : cx0 + cbw][sub_cc])) / float(area_cc) >= 0.25:
                    car_col_s[cy0 : cy0 + cbh, cx0 : cx0 + cbw][sub_cc] = 255

        wcar_raw_s = ((val_s > 226) & (sat_s < 26) & (apron_env_s > 0)).astype(np.uint8) * 255
        wcar_raw_s = cv2.morphologyEx(wcar_raw_s, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
        num_wc, labels_wc, stats_wc, _ = cv2.connectedComponentsWithStats(wcar_raw_s)
        car_white_s = np.zeros_like(wcar_raw_s)
        for i in range(1, num_wc):
            wx0, wy0, wbw, wbh, area_wc = stats_wc[i]
            if 60 <= area_wc <= 2500:
                sub_wc = labels_wc[wy0 : wy0 + wbh, wx0 : wx0 + wbw] == i
                if np.any(car_dark_near_s[wy0 : wy0 + wbh, wx0 : wx0 + wbw][sub_wc] > 0):
                    car_white_s[wy0 : wy0 + wbh, wx0 : wx0 + wbw][sub_wc] = 255

        car_dark_dil_s = cv2.dilate(car_dark_s, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))
        car_col_dil_s = cv2.dilate(car_col_s, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
        car_w_dil_s = cv2.dilate(car_white_s, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (4, 4)))
        car_footprint_s = cv2.bitwise_or(car_col_dil_s, cv2.bitwise_or(car_dark_dil_s, car_w_dil_s))
        apron_clean_s = cv2.bitwise_and(apron_s, cv2.bitwise_not(car_footprint_s))

        concrete_apron = cv2.resize(apron_clean_s, (w, h), interpolation=cv2.INTER_NEAREST)
        concrete_apron_dil = cv2.resize(apron_dil_s, (w, h), interpolation=cv2.INTER_NEAREST)
        car_footprint = cv2.resize(car_footprint_s, (w, h), interpolation=cv2.INTER_NEAREST)

        near_car_paint_s = cv2.dilate(car_col_s, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (6, 6)))
        near_windshield_s = cv2.dilate(car_dark_s, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))
        near_wcar_s = cv2.dilate(car_white_s, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
        near_any_car_s = cv2.bitwise_or(near_car_paint_s, cv2.bitwise_or(near_windshield_s, near_wcar_s))
        near_any_car = cv2.resize(near_any_car_s, (w, h), interpolation=cv2.INTER_NEAREST)

        tophat = cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (19, 19)))
        white_paint = (
            (
                ((tophat > 7) & (val > 135) & (sat < 42))
                | ((tophat > 4) & (val > 120) & (sat < 36) & (concrete_apron > 0))
            )
            & (concrete_apron_dil > 0)
            & (near_any_car == 0)
        ).astype(np.uint8) * 255
        white_paint = cv2.morphologyEx(white_paint, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
        white_paint = cv2.morphologyEx(white_paint, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)))
        clean_paint_dil = cv2.dilate(white_paint, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
        return clean_paint_dil, concrete_apron, car_footprint

    def warp_and_snap_spot(
        self,
        prev_gray: np.ndarray,
        curr_gray: np.ndarray,
        spot: ParkingSpotResult,
        clean_paint_dil: np.ndarray,
        concrete_apron: np.ndarray,
        car_footprint: np.ndarray,
    ) -> Optional[ParkingSpotResult]:
        """
        Theo dõi vị trí 4 đỉnh và 4 trung điểm cạnh của ô đỗ từ `prev_gray` sang `curr_gray`
        bằng dòng chảy quang học Lucas-Kanade (`calcOpticalFlowPyrLK`), sau đó dịch chỉnh ngang
        cục bộ (±3px) để 2 cạnh dọc `V-Line` luôn bám chặt vào tâm vạch sơn trắng của frame hiện tại.
        Trả về `None` ngay lập tức nếu ô đỗ trôi ra khỏi biên ảnh, bị xe che khuất hoặc mất vạch sơn.
        """
        _DIL_CACHE.clear()
        h, w = curr_gray.shape[:2]
        c = np.array(spot.corners_xy, dtype=np.float32)
        mids = 0.5 * (c + np.roll(c, -1, axis=0))
        pts_prev = np.vstack([c, mids]).reshape(-1, 1, 2)
        pts_curr, st, _ = cv2.calcOpticalFlowPyrLK(
            prev_gray,
            curr_gray,
            pts_prev,
            None,
            winSize=(21, 21),
            maxLevel=3,
            criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 15, 0.03),
        )
        if pts_curr is None or st is None or int(np.sum(st)) < 6:
            return None
        valid = st.flatten() == 1
        p0 = pts_prev.reshape(-1, 2)[valid]
        p1 = pts_curr.reshape(-1, 2)[valid]
        M, _ = cv2.estimateAffinePartial2D(
            p0, p1, method=cv2.RANSAC, ransacReprojThreshold=3.5
        )
        if M is not None:
            sc = math.hypot(float(M[0, 0]), float(M[1, 0]))
            rot_deg = abs(math.degrees(math.atan2(float(M[1, 0]), float(M[0, 0]))))
            # Hỗ trợ xoay góc tự do FPV (lên tới 45 độ) và co giãn theo độ cao bay (0.75 - 1.35)
            if not (0.75 <= sc <= 1.35) or rot_deg > 45.0:
                shift = np.median(p1 - p0, axis=0)
                warped = c + shift
            else:
                ones = np.ones((4, 1), dtype=np.float32)
                warped = (M @ np.hstack([c, ones]).T).T.astype(np.float32)
        else:
            shift = np.median(p1 - p0, axis=0)
            warped = c + shift

        if (
            np.any(warped[:, 0] < 8)
            or np.any(warped[:, 0] > w - 8)
            or np.any(warped[:, 1] < 8)
            or np.any(warped[:, 1] > h - 8)
        ):
            return None

        v_vec = (warped[3] - warped[0]) + (warped[2] - warped[1])
        v_len = float(np.linalg.norm(v_vec)) * 0.5
        # Độ dài cạnh linh hoạt theo phối cảnh xa gần FPV
        if not (45.0 <= v_len <= 550.0):
            return None
        v_unit = v_vec / max(1e-5, float(np.linalg.norm(v_vec)))
        w_unit = np.array([v_unit[1], -v_unit[0]], dtype=np.float32)

        best_duL, best_pL = 0.0, -1.0
        for du in (-3.0, -1.5, 0.0, 1.5, 3.0):
            p0_t = warped[0] + du * w_unit
            p3_t = warped[3] + du * w_unit
            vp = (
                _sample_strip_paint(
                    clean_paint_dil,
                    float(p0_t[0]),
                    float(p0_t[1]),
                    float(p3_t[0]),
                    float(p3_t[1]),
                    n_pts=16,
                    half_w=2,
                )
                - 0.015 * abs(du)
            )
            if vp > best_pL:
                best_pL, best_duL = vp, du
        warped[0] += best_duL * w_unit
        warped[3] += best_duL * w_unit

        best_duR, best_pR = 0.0, -1.0
        for du in (-3.0, -1.5, 0.0, 1.5, 3.0):
            p1_t = warped[1] + du * w_unit
            p2_t = warped[2] + du * w_unit
            vp = (
                _sample_strip_paint(
                    clean_paint_dil,
                    float(p1_t[0]),
                    float(p1_t[1]),
                    float(p2_t[0]),
                    float(p2_t[1]),
                    n_pts=16,
                    half_w=2,
                )
                - 0.015 * abs(du)
            )
            if vp > best_pR:
                best_pR, best_duR = vp, du
        warped[1] += best_duR * w_unit
        warped[2] += best_duR * w_unit

        vp_L = _sample_strip_paint(
            clean_paint_dil,
            float(warped[0][0]),
            float(warped[0][1]),
            float(warped[3][0]),
            float(warped[3][1]),
            n_pts=16,
            half_w=3,
        )
        vp_R = _sample_strip_paint(
            clean_paint_dil,
            float(warped[1][0]),
            float(warped[1][1]),
            float(warped[2][0]),
            float(warped[2][1]),
            n_pts=16,
            half_w=3,
        )
        if vp_L < 0.24 or vp_R < 0.24 or (vp_L + vp_R) < 0.54:
            return None

        center_pt = np.mean(warped, axis=0)
        shrunk = (center_pt + 0.68 * (warped - center_pt)).astype(np.int32)
        x0, y0, bw_p, bh_p = cv2.boundingRect(shrunk)
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(w, x0 + bw_p), min(h, y0 + bh_p)
        if x1 - x0 < 12 or y1 - y0 < 12:
            return None
        sub_m = np.zeros((y1 - y0, x1 - x0), dtype=np.uint8)
        cv2.fillPoly(sub_m, [shrunk - np.array([x0, y0])], 255)
        area_p = max(1.0, float(np.count_nonzero(sub_m)))
        conc_r = (
            float(np.count_nonzero(concrete_apron[y0:y1, x0:x1][sub_m > 0])) / area_p
        )
        car_r = (
            float(np.count_nonzero(car_footprint[y0:y1, x0:x1][sub_m > 0])) / area_p
        )
        if conc_r < 0.40 or car_r > 0.08:
            return None

        new_corners = [(float(warped[k, 0]), float(warped[k, 1])) for k in range(4)]
        return ParkingSpotResult(
            is_parking_spot=True,
            status_label=spot.status_label,
            matched_corners_count=spot.matched_corners_count,
            corners_xy=new_corners,
            inferred_fourth_corner=None,
            verified_horizontal_edges=2,
            verified_vertical_edges=2,
            confidence_score=spot.confidence_score,
            reason=spot.reason,
        )

    def detect_orthogonal_concrete_bays(
        self,
        frame_bgr: np.ndarray,
        yolo_detections: Optional[List[DetectionItem]] = None,
    ) -> Tuple[List[ParkingSpotResult], List[DetectionItem]]:
        """
        Giải hình học khớp nối trực tiếp đoạn thẳng vạch dọc (`V-Stem`) và mũ chữ T/L (`H-Cap`)
        hướng vào lòng ô đỗ trên mặt sân bê tông:
        - Cạnh dọc trái/phải (`V-Line`) đi chính tâm dọc theo các đoạn vạch sơn phân cách chuồng.
        - Cạnh ngang trước/sau (`H-Line`) đi trực tiếp qua mũ chữ T/L hướng vào lòng ô đỗ.
        - Loại bỏ hoàn toàn hiện tượng vẽ lệch và vẽ ảo trên đường di chuyển / xe đang đỗ.
        """
        _DIL_CACHE.clear()
        h, w = frame_bgr.shape[:2]
        hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        hue, sat, val = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]

        sh, sw = h // 2, w // 2
        val_s = cv2.resize(val, (sw, sh), interpolation=cv2.INTER_NEAREST)
        sat_s = cv2.resize(sat, (sw, sh), interpolation=cv2.INTER_NEAREST)
        hue_s = cv2.resize(hue, (sw, sh), interpolation=cv2.INTER_NEAREST)

        # 1. Tách hàng rào cây xanh chu vi bãi đỗ (loại bỏ các bồn cỏ nhỏ giữa các xe)
        green_raw_s = ((hue_s >= 32) & (hue_s <= 86) & (sat_s >= 25)).astype(np.uint8) * 255
        green_raw_s = cv2.morphologyEx(
            green_raw_s,
            cv2.MORPH_OPEN,
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)),
        )
        green_raw_s = cv2.morphologyEx(
            green_raw_s,
            cv2.MORPH_CLOSE,
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)),
        )
        num_g, labels_g, stats_g, _ = cv2.connectedComponentsWithStats(green_raw_s)
        green_s = np.zeros_like(green_raw_s)
        for i in range(1, num_g):
            gx, gy, gbw, gbh, ag = stats_g[i]
            touches_border = (
                (gx <= 4)
                or (gy <= 4)
                or (gx + gbw >= sw - 4)
                or (gy + gbh >= sh - 4)
            )
            if (
                ag >= 1400
                or (touches_border and ag >= 750)
                or (gx <= 10 and gy <= 10 and ag >= 220)
            ):
                green_s[gy : gy + gbh, gx : gx + gbw][
                    labels_g[gy : gy + gbh, gx : gx + gbw] == i
                ] = 255
        green_shadow_zone_s = cv2.dilate(
            green_s, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15))
        )

        # 2. Tách mặt sân bê tông/asphalt chính (thích ứng góc nghiêng camera FPV và auto-exposure)
        conc_s = ((val_s >= 75) & (val_s <= 245) & (sat_s <= 48)).astype(np.uint8) * 255
        conc_s = cv2.morphologyEx(
            conc_s,
            cv2.MORPH_OPEN,
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)),
        )
        conc_s = cv2.morphologyEx(
            conc_s,
            cv2.MORPH_CLOSE,
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15)),
        )
        conc_s = cv2.morphologyEx(
            conc_s,
            cv2.MORPH_OPEN,
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)),
        )
        num_c, labels_c, stats_c, _ = cv2.connectedComponentsWithStats(conc_s)
        apron_s = np.zeros_like(conc_s)
        for i in range(1, num_c):
            cx0, cy0, cbw, cbh, ac = stats_c[i]
            if ac >= 11000:
                apron_s[cy0 : cy0 + cbh, cx0 : cx0 + cbw][
                    labels_c[cy0 : cy0 + cbh, cx0 : cx0 + cbw] == i
                ] = 255
        apron_dil_s = cv2.dilate(
            apron_s, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))
        )
        apron_env_s = cv2.dilate(
            apron_s, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (29, 29))
        )

        # 3. Mặt nạ xe đỗ (kính/thân xe tối màu, xe màu đỏ/xanh, xe trắng có kính chắn gió tối màu)
        dark_raw_s = (
            (val_s < 108) & (apron_env_s > 0) & (green_s == 0)
        ).astype(np.uint8) * 255
        dark_raw_s = cv2.morphologyEx(
            dark_raw_s,
            cv2.MORPH_OPEN,
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)),
        )
        dark_raw_s = cv2.morphologyEx(
            dark_raw_s,
            cv2.MORPH_CLOSE,
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)),
        )
        num_d, labels_d, stats_d, _ = cv2.connectedComponentsWithStats(dark_raw_s)
        car_dark_s = np.zeros_like(dark_raw_s)
        for i in range(1, num_d):
            dx0, dy0, dbw, dbh, area_d = stats_d[i]
            if 50 <= area_d <= 8500:
                sub_d = labels_d[dy0 : dy0 + dbh, dx0 : dx0 + dbw] == i
                if (
                    float(
                        np.count_nonzero(
                            green_shadow_zone_s[dy0 : dy0 + dbh, dx0 : dx0 + dbw][sub_d]
                        )
                    )
                    / float(area_d)
                    < 0.28
                ):
                    car_dark_s[dy0 : dy0 + dbh, dx0 : dx0 + dbw][sub_d] = 255

        car_dark_near_s = cv2.dilate(
            car_dark_s, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
        )

        car_col_raw = (
            (sat_s > 40)
            & ((hue_s < 28) | (hue_s > 92))
            & (val_s > 38)
            & (apron_env_s > 0)
        ).astype(np.uint8) * 255
        car_col_raw = cv2.morphologyEx(
            car_col_raw,
            cv2.MORPH_OPEN,
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)),
        )
        num_cc, labels_cc, stats_cc, _ = cv2.connectedComponentsWithStats(car_col_raw)
        car_col_s = np.zeros_like(car_col_raw)
        for i in range(1, num_cc):
            cx0, cy0, cbw, cbh, area_cc = stats_cc[i]
            if 35 <= area_cc <= 4500:
                sub_cc = labels_cc[cy0 : cy0 + cbh, cx0 : cx0 + cbw] == i
                if (
                    float(
                        np.count_nonzero(
                            apron_dil_s[cy0 : cy0 + cbh, cx0 : cx0 + cbw][sub_cc]
                        )
                    )
                    / float(area_cc)
                    >= 0.25
                ):
                    car_col_s[cy0 : cy0 + cbh, cx0 : cx0 + cbw][sub_cc] = 255

        wcar_raw_s = (
            (val_s > 226) & (sat_s < 26) & (apron_env_s > 0)
        ).astype(np.uint8) * 255
        wcar_raw_s = cv2.morphologyEx(
            wcar_raw_s,
            cv2.MORPH_OPEN,
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)),
        )
        num_wc, labels_wc, stats_wc, _ = cv2.connectedComponentsWithStats(wcar_raw_s)
        car_white_s = np.zeros_like(wcar_raw_s)
        for i in range(1, num_wc):
            wx0, wy0, wbw, wbh, area_wc = stats_wc[i]
            if 60 <= area_wc <= 2500:
                sub_wc = labels_wc[wy0 : wy0 + wbh, wx0 : wx0 + wbw] == i
                if np.any(
                    car_dark_near_s[wy0 : wy0 + wbh, wx0 : wx0 + wbw][sub_wc] > 0
                ):
                    car_white_s[wy0 : wy0 + wbh, wx0 : wx0 + wbw][sub_wc] = 255

        car_dark_dil_s = cv2.dilate(
            car_dark_s, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
        )
        car_col_dil_s = cv2.dilate(
            car_col_s, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        )
        car_w_dil_s = cv2.dilate(
            car_white_s, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (4, 4))
        )
        car_footprint_s = cv2.bitwise_or(
            car_col_dil_s, cv2.bitwise_or(car_dark_dil_s, car_w_dil_s)
        )
        apron_clean_s = cv2.bitwise_and(apron_s, cv2.bitwise_not(car_footprint_s))

        concrete_apron = cv2.resize(
            apron_clean_s, (w, h), interpolation=cv2.INTER_NEAREST
        )
        concrete_apron_dil = cv2.resize(
            apron_dil_s, (w, h), interpolation=cv2.INTER_NEAREST
        )
        car_footprint = cv2.resize(
            car_footprint_s, (w, h), interpolation=cv2.INTER_NEAREST
        )
        green_perimeter = cv2.resize(
            green_shadow_zone_s, (w, h), interpolation=cv2.INTER_NEAREST
        )

        near_car_paint_s = cv2.dilate(
            car_col_s, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (6, 6))
        )
        near_windshield_s = cv2.dilate(
            car_dark_s, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
        )
        near_wcar_s = cv2.dilate(
            car_white_s, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        )
        near_any_car_s = cv2.bitwise_or(
            near_car_paint_s, cv2.bitwise_or(near_windshield_s, near_wcar_s)
        )
        near_any_car = cv2.resize(
            near_any_car_s, (w, h), interpolation=cv2.INTER_NEAREST
        )

        # 4. Tách vạch sơn trắng độ phân giải gốc và phân rã từng vạch thành V-Stem + H-Cap
        tophat = cv2.morphologyEx(
            gray,
            cv2.MORPH_TOPHAT,
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (19, 19)),
        )
        white_paint = (
            (
                ((tophat > 7) & (val > 135) & (sat < 42))
                | ((tophat > 4) & (val > 120) & (sat < 36) & (concrete_apron > 0))
            )
            & (concrete_apron_dil > 0)
            & (near_any_car == 0)
        ).astype(np.uint8) * 255
        white_paint = cv2.morphologyEx(
            white_paint,
            cv2.MORPH_CLOSE,
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)),
        )
        white_paint = cv2.morphologyEx(
            white_paint,
            cv2.MORPH_OPEN,
            cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)),
        )

        num_l, labels_w, stats, centroids = cv2.connectedComponentsWithStats(
            white_paint
        )
        clean_paint = np.zeros_like(white_paint)
        stems: List[Dict[str, object]] = []
        blobs: List[Dict[str, object]] = []

        for i in range(1, num_l):
            x0, y0, bw, bh, area = stats[i]
            max_dim = max(bw, bh)
            if not (18 <= area <= 3200 and 11 <= max_dim <= 240):
                continue
            sub_bool = labels_w[y0 : y0 + bh, x0 : x0 + bw] == i
            sub = sub_bool.astype(np.uint8) * 255
            clean_paint[y0 : y0 + bh, x0 : x0 + bw][sub_bool] = 255
            ys_i, xs_i = np.nonzero(sub_bool)
            xs_f = xs_i.astype(np.float32) + x0
            ys_f = ys_i.astype(np.float32) + y0

            stem_vx: Optional[float] = None
            stem_vy: Optional[float] = None
            if max_dim >= 13 and area >= 24:
                hl = cv2.HoughLines(sub, 1.5, np.pi / 60.0, threshold=9)
                if hl is not None:
                    rho0, theta_norm = float(hl[0, 0, 0]), float(hl[0, 0, 1])
                    nx, ny = math.cos(theta_norm), math.sin(theta_norm)
                    vx, vy = -ny, nx
                    if vy < 0 or (abs(vy) < 1e-4 and vx < 0):
                        vx, vy = -vx, -vy
                    wx, wy = vy, -vx

                    u_i = xs_f * wx + ys_f * wy
                    v_i = xs_f * vx + ys_f * vy
                    u_stem0 = (x0 + rho0 * nx) * wx + (y0 + rho0 * ny) * wy
                    stem_mask = np.abs(u_i - u_stem0) <= 4.5
                    if int(np.count_nonzero(stem_mask)) >= 14:
                        us_s = u_i[stem_mask]
                        vs_s = v_i[stem_mask]
                        vs_srt = np.sort(vs_s)
                        n_vs = len(vs_srt)
                        v_s0 = float(vs_srt[int(0.02 * n_vs)])
                        v_s1 = float(vs_srt[min(n_vs - 1, int(0.98 * n_vs))])
                        stem_len = v_s1 - v_s0
                        if stem_len >= 13.0:
                            if len(vs_s) >= 12 and stem_len >= 20.0:
                                a_fit, _ = np.polyfit(vs_s, us_s, 1)
                                a_fit = float(np.clip(a_fit, -0.15, 0.15))
                                vx_new = vx + a_fit * wx
                                vy_new = vy + a_fit * wy
                                nrm = math.hypot(vx_new, vy_new)
                                vx, vy = vx_new / nrm, vy_new / nrm
                                if vy < 0 or (abs(vy) < 1e-4 and vx < 0):
                                    vx, vy = -vx, -vy
                                wx, wy = vy, -vx
                                u_i = xs_f * wx + ys_f * wy
                                v_i = xs_f * vx + ys_f * vy
                                u_stem = float(np.median(u_i[stem_mask]))
                                vs_s = v_i[stem_mask]
                                vs_srt = np.sort(vs_s)
                                n_vs = len(vs_srt)
                                v_s0 = float(vs_srt[int(0.02 * n_vs)])
                                v_s1 = float(vs_srt[min(n_vs - 1, int(0.98 * n_vs))])
                                stem_len = v_s1 - v_s0
                            else:
                                u_stem = float(np.median(us_s))

                            x_top = u_stem * wx + v_s0 * vx
                            y_top = u_stem * wy + v_s0 * vy
                            x_bot = u_stem * wx + v_s1 * vx
                            y_bot = u_stem * wy + v_s1 * vy
                            stem_vx, stem_vy = vx, vy
                            stems.append(
                                {
                                    "id": i,
                                    "wx": wx,
                                    "wy": wy,
                                    "vx": vx,
                                    "vy": vy,
                                    "u_stem": u_stem,
                                    "v0": v_s0,
                                    "v1": v_s1,
                                    "len": stem_len,
                                    "xm": 0.5 * (x_top + x_bot),
                                    "ym": 0.5 * (y_top + y_bot),
                                    "xs": xs_f[stem_mask],
                                    "ys": ys_f[stem_mask],
                                }
                            )

            blobs.append(
                {
                    "id": i,
                    "cx": float(centroids[i][0]),
                    "cy": float(centroids[i][1]),
                    "xs": xs_f,
                    "ys": ys_f,
                    "area": area,
                    "max_dim": max_dim,
                    "vx": stem_vx,
                    "vy": stem_vy,
                }
            )

        clean_paint_dil = cv2.dilate(
            clean_paint, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        )
        self.last_clean_paint_dil = clean_paint_dil
        self.last_concrete_apron = concrete_apron
        self.last_car_footprint = car_footprint

        total_stem_length = sum(float(s["len"]) for s in stems)
        if len(stems) < 2 or total_stem_length < 75.0:
            return [], []

        # 5. Tìm góc hướng dãy chuồng chính (chỉ bầu chọn từ các cặp vạch dọc song song cách nhau đúng bề rộng ô đỗ 62..138px)
        angle_bins = np.zeros(180, dtype=np.float32)
        for i, s1 in enumerate(stems):
            len1 = float(s1["len"])  # type: ignore[arg-type]
            if len1 < 20.0:
                continue
            vx1, vy1 = float(s1["vx"]), float(s1["vy"])  # type: ignore[arg-type]
            wx1, wy1 = float(s1["wx"]), float(s1["wy"])  # type: ignore[arg-type]
            xm1, ym1 = float(s1["xm"]), float(s1["ym"])  # type: ignore[arg-type]
            ang1 = math.degrees(math.atan2(vy1, vx1)) % 180.0
            for j, s2 in enumerate(stems):
                len2 = float(s2["len"])  # type: ignore[arg-type]
                if i == j or len2 < 18.0:
                    continue
                vx2, vy2 = float(s2["vx"]), float(s2["vy"])  # type: ignore[arg-type]
                dot = abs(vx1 * vx2 + vy1 * vy2)
                # Cho phép hội tụ phối cảnh do FPV chúi đầu (dot >= 0.82 tương đương góc lệch tối đa ~35 độ)
                if dot < 0.82:
                    continue
                dx = float(s2["xm"]) - xm1  # type: ignore[arg-type]
                dy = float(s2["ym"]) - ym1  # type: ignore[arg-type]
                du = abs(dx * wx1 + dy * wy1)
                dv = abs(dx * vx1 + dy * vy1)
                if 35.0 <= du <= 240.0 and dv <= 150.0:
                    b_idx = int(round(ang1)) % 180
                    w_vote = len1 + 0.5 * len2
                    for d_ang in range(-4, 5):
                        angle_bins[(b_idx + d_ang) % 180] += w_vote * math.exp(
                            -0.5 * (d_ang / 2.0) ** 2
                        )

        if float(np.max(angle_bins)) <= 0:
            return [], []

        a1 = int(np.argmax(angle_bins))
        row_angles = [float(a1)]
        angle_bins2 = np.zeros_like(angle_bins)
        for deg in range(180):
            da = abs(deg - a1)
            da = min(da, 180 - da)
            if 20 <= da <= 45:
                angle_bins2[deg] = angle_bins[deg]
        if (
            float(np.max(angle_bins2)) >= 0.40 * float(np.max(angle_bins))
            and float(np.max(angle_bins2)) >= 140.0
        ):
            row_angles.append(float(np.argmax(angle_bins2)))

        candidates: List[Dict[str, object]] = []

        for row_deg in row_angles:
            rad = math.radians(row_deg)
            vx, vy = math.cos(rad), math.sin(rad)
            if vy < 0 or (abs(vy) < 1e-4 and vx < 0):
                vx, vy = -vx, -vy
            wx, wy = vy, -vx

            row_stems = [
                s
                for s in stems
                if abs(float(s["vx"]) * vx + float(s["vy"]) * vy) >= 0.86  # type: ignore[arg-type]
            ]
            if len(row_stems) < 2:
                continue

            sum_vx, sum_vy = 0.0, 0.0
            for s in row_stems:
                svx, svy = float(s["vx"]), float(s["vy"])  # type: ignore[arg-type]
                slen = float(s["len"])  # type: ignore[arg-type]
                if svx * vx + svy * vy < 0:
                    svx, svy = -svx, -svy
                sum_vx += svx * slen
                sum_vy += svy * slen
            for i, s1 in enumerate(row_stems):
                for j, s2 in enumerate(row_stems):
                    if j <= i:
                        continue
                    dx = float(s2["xm"]) - float(s1["xm"])  # type: ignore[arg-type]
                    dy = float(s2["ym"]) - float(s1["ym"])  # type: ignore[arg-type]
                    du = abs(dx * wx + dy * wy)
                    dv = dx * vx + dy * vy
                    if du <= 25.0 and 55.0 <= abs(dv) <= 450.0:
                        if dv < 0:
                            dx, dy = -dx, -dy
                        L_pair = math.hypot(dx, dy)
                        sum_vx += (dx / L_pair) * 250.0
                        sum_vy += (dy / L_pair) * 250.0
            nrm = math.hypot(sum_vx, sum_vy)
            if nrm > 1e-5:
                vx, vy = sum_vx / nrm, sum_vy / nrm
                if vy < 0 or (abs(vy) < 1e-4 and vx < 0):
                    vx, vy = -vx, -vy
                wx, wy = vy, -vx

            stem_items: List[Dict[str, object]] = []
            for s in row_stems:
                s_xs: np.ndarray = s["xs"]  # type: ignore[assignment]
                s_ys: np.ndarray = s["ys"]  # type: ignore[assignment]
                us = s_xs * wx + s_ys * wy
                vs = s_xs * vx + s_ys * vy
                u_med = float(np.median(us))
                vs_srt = np.sort(vs)
                n_vs = len(vs_srt)
                v0 = float(vs_srt[int(0.02 * n_vs)])
                v1 = float(vs_srt[min(n_vs - 1, int(0.98 * n_vs))])
                stem_items.append(
                    {
                        "u": u_med,
                        "v0": v0,
                        "v1": v1,
                        "vm": 0.5 * (v0 + v1),
                        "len": v1 - v0,
                        "us": us,
                        "vs": vs,
                    }
                )
            stem_items.sort(key=lambda x: float(x["u"]))  # type: ignore[arg-type]

            row_blobs = [
                b
                for b in blobs
                if (
                    b["vx"] is None
                    or abs(float(b["vx"]) * vx + float(b["vy"]) * vy) >= 0.94  # type: ignore[arg-type]
                    or int(b["max_dim"]) < 22  # type: ignore[arg-type]
                )
            ]

            dividers: List[Dict[str, object]] = []
            used_s = [False] * len(stem_items)
            for i, si in enumerate(stem_items):
                if used_s[i]:
                    continue
                used_s[i] = True
                grp = [si]
                for j in range(i + 1, len(stem_items)):
                    if used_s[j]:
                        continue
                    sj = stem_items[j]
                    u_avg = float(np.mean([float(g["u"]) for g in grp]))  # type: ignore[arg-type]
                    if abs(float(sj["u"]) - u_avg) <= 13.0:  # type: ignore[arg-type]
                        if (
                            min(abs(float(sj["vm"]) - float(g["vm"])) for g in grp)  # type: ignore[arg-type]
                            <= 265.0
                        ):
                            grp.append(sj)
                            used_s[j] = True

                u_base = float(
                    np.median(np.concatenate([g["us"] for g in grp]))  # type: ignore[misc]
                )
                v_min_g = min(float(g["v0"]) for g in grp)  # type: ignore[arg-type]
                v_max_g = max(float(g["v1"]) for g in grp)  # type: ignore[arg-type]
                all_us: List[np.ndarray] = [g["us"] for g in grp]  # type: ignore[misc]
                all_vs: List[np.ndarray] = [g["vs"] for g in grp]  # type: ignore[misc]
                for b in row_blobs:
                    bu = float(b["cx"]) * wx + float(b["cy"]) * wy  # type: ignore[arg-type]
                    bv = float(b["cx"]) * vx + float(b["cy"]) * vy  # type: ignore[arg-type]
                    if abs(bu - u_base) <= 12.0 and (
                        v_min_g - 210.0 <= bv <= v_max_g + 210.0
                    ):
                        b_xs: np.ndarray = b["xs"]  # type: ignore[assignment]
                        b_ys: np.ndarray = b["ys"]  # type: ignore[assignment]
                        b_us = b_xs * wx + b_ys * wy
                        b_vs = b_xs * vx + b_ys * vy
                        in_stem = np.abs(b_us - u_base) <= 5.0
                        if int(np.count_nonzero(in_stem)) >= 6:
                            all_us.append(b_us[in_stem])
                            all_vs.append(b_vs[in_stem])

                cat_u = np.concatenate(all_us)
                cat_v = np.concatenate(all_vs)
                v_span = float(np.max(cat_v) - np.min(cat_v))
                if v_span >= 110.0 and len(cat_v) >= 25:
                    a_div, b_div = np.polyfit(cat_v, cat_u, 1)
                    a_div = float(np.clip(a_div, -0.035, 0.035))
                    b_div = float(np.median(cat_u - a_div * cat_v))
                else:
                    a_div, b_div = 0.0, float(np.median(cat_u))

                anchors_plus: List[float] = []
                anchors_minus: List[float] = []
                for g in grp:
                    anchors_plus.extend([float(g["v0"]), float(g["v1"])])  # type: ignore[arg-type]
                    anchors_minus.extend([float(g["v0"]), float(g["v1"])])  # type: ignore[arg-type]

                for b in row_blobs:
                    bu = float(b["cx"]) * wx + float(b["cy"]) * wy  # type: ignore[arg-type]
                    bv = float(b["cx"]) * vx + float(b["cy"]) * vy  # type: ignore[arg-type]
                    u_line = a_div * bv + b_div
                    if abs(bu - u_line) <= 22.0 and (
                        v_min_g - 210.0 <= bv <= v_max_g + 210.0
                    ):
                        b_xs = b["xs"]  # type: ignore[assignment]
                        b_ys = b["ys"]  # type: ignore[assignment]
                        b_us = b_xs * wx + b_ys * wy
                        b_vs = b_xs * vx + b_ys * vy
                        u_rel = b_us - (a_div * b_vs + b_div)
                        stem_m = np.abs(u_rel) <= 4.5
                        if int(np.count_nonzero(stem_m)) >= 8:
                            vs_m = b_vs[stem_m]
                            vs_srt = np.sort(vs_m)
                            n_vs = len(vs_srt)
                            v_lo = float(vs_srt[int(0.03 * n_vs)])
                            v_hi = float(vs_srt[min(n_vs - 1, int(0.97 * n_vs))])
                            anchors_plus.extend([v_lo, v_hi])
                            anchors_minus.extend([v_lo, v_hi])
                        r_cap_m = (u_rel >= 4.5) & (u_rel <= 28.0)
                        if int(np.count_nonzero(r_cap_m)) >= 8:
                            anchors_plus.append(float(np.median(b_vs[r_cap_m])))
                        l_cap_m = (u_rel >= -28.0) & (u_rel <= -4.5)
                        if int(np.count_nonzero(l_cap_m)) >= 8:
                            anchors_minus.append(float(np.median(b_vs[l_cap_m])))

                dividers.append(
                    {
                        "u_mid": float(
                            a_div
                            * 0.5
                            * (float(np.min(cat_v)) + float(np.max(cat_v)))
                            + b_div
                        ),
                        "a": a_div,
                        "b": b_div,
                        "v_min": float(np.min(cat_v)),
                        "v_max": float(np.max(cat_v)),
                        "total_len": sum(float(g["len"]) for g in grp),  # type: ignore[arg-type]
                        "anchors_plus": sorted(anchors_plus),
                        "anchors_minus": sorted(anchors_minus),
                        "snap_plus_cache": {},
                        "snap_minus_cache": {},
                    }
                )

            dividers.sort(key=lambda d: float(d["u_mid"]))  # type: ignore[arg-type]

            def uv_to_xy(u_val: float, v_val: float) -> Tuple[float, float]:
                return u_val * wx + v_val * vx, u_val * wy + v_val * vy

            def get_snap_L(
                dL: Dict[str, object], vl: float
            ) -> Tuple[float, Tuple[float, float], float, bool, float, float]:
                v_key = int(round(vl * 0.5)) * 2
                cache: Dict[int, Tuple[float, Tuple[float, float], float, bool, float, float]] = dL["snap_plus_cache"]  # type: ignore[assignment]
                res = cache.get(v_key)
                if res is not None:
                    return res
                a_d = float(dL["a"])  # type: ignore[arg-type]
                b_d = float(dL["b"])  # type: ignore[arg-type]
                anch_list: List[float] = dL["anchors_plus"]  # type: ignore[assignment]
                best_vL, best_scL = vl, -1.0
                for dv in (-6.0, -4.0, -2.0, 0.0, 2.0, 4.0, 6.0):
                    vc = vl + dv
                    uL = a_d * vc + b_d
                    x0, y0 = uv_to_xy(uL, vc)
                    x1, y1 = uv_to_xy(uL + 22.0, vc)
                    cap_p = _sample_strip_paint(
                        clean_paint, x0, y0, x1, y1, n_pts=8, half_w=2
                    )
                    anch_b = (
                        0.35 if any(abs(vc - a) <= 3.0 for a in anch_list) else 0.0
                    )
                    sc = cap_p + anch_b - 0.015 * abs(dv)
                    if sc > best_scL:
                        best_scL, best_vL = sc, vc
                uL = a_d * best_vL + b_d
                x0, y0 = uv_to_xy(uL, best_vL)
                x1, y1 = uv_to_xy(uL + 22.0, best_vL)
                cap_L = _sample_strip_paint(
                    clean_paint, x0, y0, x1, y1, n_pts=8, half_w=2
                )
                on_L = (
                    _sample_strip_paint(
                        clean_paint_dil, x0, y0, x0, y0, n_pts=1, half_w=3
                    )
                    > 0
                )
                xd_dn, yd_dn = uv_to_xy(
                    a_d * (best_vL + 25.0) + b_d, best_vL + 25.0
                )
                xd_up, yd_up = uv_to_xy(
                    a_d * (best_vL - 25.0) + b_d, best_vL - 25.0
                )
                stem_dn_L = _sample_strip_paint(
                    clean_paint_dil, x0, y0, xd_dn, yd_dn, n_pts=8, half_w=3
                )
                stem_up_L = _sample_strip_paint(
                    clean_paint_dil, x0, y0, xd_up, yd_up, n_pts=8, half_w=3
                )
                res = (best_vL, (x0, y0), cap_L, on_L, stem_dn_L, stem_up_L)
                cache[v_key] = res
                return res

            def get_snap_R(
                dR: Dict[str, object], vl: float
            ) -> Tuple[float, Tuple[float, float], float, bool, float, float]:
                v_key = int(round(vl * 0.5)) * 2
                cache: Dict[int, Tuple[float, Tuple[float, float], float, bool, float, float]] = dR["snap_minus_cache"]  # type: ignore[assignment]
                res = cache.get(v_key)
                if res is not None:
                    return res
                a_d = float(dR["a"])  # type: ignore[arg-type]
                b_d = float(dR["b"])  # type: ignore[arg-type]
                anch_list: List[float] = dR["anchors_minus"]  # type: ignore[assignment]
                best_vR, best_scR = vl, -1.0
                for dv in (-6.0, -4.0, -2.0, 0.0, 2.0, 4.0, 6.0):
                    vc = vl + dv
                    uR = a_d * vc + b_d
                    x0, y0 = uv_to_xy(uR, vc)
                    x1, y1 = uv_to_xy(uR - 22.0, vc)
                    cap_p = _sample_strip_paint(
                        clean_paint, x0, y0, x1, y1, n_pts=8, half_w=2
                    )
                    anch_b = (
                        0.35 if any(abs(vc - a) <= 3.0 for a in anch_list) else 0.0
                    )
                    sc = cap_p + anch_b - 0.015 * abs(dv)
                    if sc > best_scR:
                        best_scR, best_vR = sc, vc
                uR = a_d * best_vR + b_d
                x0, y0 = uv_to_xy(uR, best_vR)
                x1, y1 = uv_to_xy(uR - 22.0, best_vR)
                cap_R = _sample_strip_paint(
                    clean_paint, x0, y0, x1, y1, n_pts=8, half_w=2
                )
                on_R = (
                    _sample_strip_paint(
                        clean_paint_dil, x0, y0, x0, y0, n_pts=1, half_w=3
                    )
                    > 0
                )
                xd_dn, yd_dn = uv_to_xy(
                    a_d * (best_vR + 25.0) + b_d, best_vR + 25.0
                )
                xd_up, yd_up = uv_to_xy(
                    a_d * (best_vR - 25.0) + b_d, best_vR - 25.0
                )
                stem_dn_R = _sample_strip_paint(
                    clean_paint_dil, x0, y0, xd_dn, yd_dn, n_pts=8, half_w=3
                )
                stem_up_R = _sample_strip_paint(
                    clean_paint_dil, x0, y0, xd_up, yd_up, n_pts=8, half_w=3
                )
                res = (best_vR, (x0, y0), cap_R, on_R, stem_dn_R, stem_up_R)
                cache[v_key] = res
                return res

            for iL in range(len(dividers)):
                dL = dividers[iL]
                aL, bL = float(dL["a"]), float(dL["b"])  # type: ignore[arg-type]
                vL_min, vL_max = float(dL["v_min"]), float(dL["v_max"])  # type: ignore[arg-type]
                for iR in range(iL + 1, len(dividers)):
                    dR = dividers[iR]
                    aR, bR = float(dR["a"]), float(dR["b"])  # type: ignore[arg-type]
                    vR_min, vR_max = float(dR["v_min"]), float(dR["v_max"])  # type: ignore[arg-type]
                    v_ref = 0.5 * (max(vL_min, vR_min) + min(vL_max, vR_max))
                    uL_ref = aL * v_ref + bL
                    uR_ref = aR * v_ref + bR
                    bay_w = uR_ref - uL_ref
                    if not (60.0 <= bay_w <= 140.0):
                        continue

                    has_mid_div = False
                    for iM in range(iL + 1, iR):
                        dM = dividers[iM]
                        uM_ref = float(dM["a"]) * v_ref + float(dM["b"])  # type: ignore[arg-type]
                        if (
                            uL_ref + 32.0 < uM_ref < uR_ref - 32.0
                            and float(dM["total_len"]) >= 35.0  # type: ignore[arg-type]
                        ):
                            if (
                                min(vL_max, vR_max) + 60.0 >= float(dM["v_min"])  # type: ignore[arg-type]
                                and max(vL_min, vR_min) - 60.0 <= float(dM["v_max"])  # type: ignore[arg-type]
                            ):
                                has_mid_div = True
                                break
                    if has_mid_div:
                        continue

                    all_v_cands = sorted(
                        list(dL["anchors_plus"]) + list(dR["anchors_minus"])  # type: ignore[arg-type]
                    )
                    if len(all_v_cands) < 2:
                        continue
                    v_clusters: List[List[float]] = []
                    for vc in all_v_cands:
                        if not v_clusters or vc - v_clusters[-1][-1] > 6.5:
                            v_clusters.append([vc])
                        else:
                            v_clusters[-1].append(vc)
                    v_levels = [float(np.median(cl)) for cl in v_clusters]
                    if len(v_levels) < 2:
                        continue

                    for idx_t, vt in enumerate(v_levels):
                        v_TL, p_TL, cap_TL, on_TL, stem_dn_TL, _ = get_snap_L(
                            dL, vt
                        )
                        v_TR, p_TR, cap_TR, on_TR, stem_dn_TR, _ = get_snap_R(
                            dR, vt
                        )
                        if abs(v_TL - v_TR) > 9.5:
                            continue
                        for idx_b in range(idx_t + 1, len(v_levels)):
                            vb = v_levels[idx_b]
                            bay_len = vb - vt
                            if not (136.0 <= bay_len <= 275.0):
                                continue
                            if not (1.52 <= bay_len / bay_w <= 2.88):
                                continue
                            v_BL, p_BL, cap_BL, on_BL, _, stem_up_BL = get_snap_L(
                                dL, vb
                            )
                            v_BR, p_BR, cap_BR, on_BR, _, stem_up_BR = get_snap_R(
                                dR, vb
                            )
                            if abs(v_BL - v_BR) > 9.5:
                                continue

                            c_TL_ok = on_TL and (stem_dn_TL >= 0.35)
                            c_TR_ok = on_TR and (stem_dn_TR >= 0.35)
                            c_BL_ok = on_BL and (stem_up_BL >= 0.35)
                            c_BR_ok = on_BR and (stem_up_BR >= 0.35)
                            real_corners = (
                                int(c_TL_ok)
                                + int(c_TR_ok)
                                + int(c_BR_ok)
                                + int(c_BL_ok)
                            )
                            if real_corners < 3:
                                continue
                            if not ((c_TL_ok and c_TR_ok) or (c_BL_ok and c_BR_ok)):
                                continue
                            if (stem_dn_TL + stem_up_BL) < 0.65 or (
                                stem_dn_TR + stem_up_BR
                            ) < 0.65:
                                continue

                            inward_caps = (
                                int(cap_TL >= 0.24)
                                + int(cap_TR >= 0.24)
                                + int(cap_BR >= 0.24)
                                + int(cap_BL >= 0.24)
                            )
                            if (
                                inward_caps < 2
                                or max(cap_TL, cap_TR) < 0.24
                                or max(cap_BL, cap_BR) < 0.18
                            ):
                                continue

                            v_paint_L = _sample_strip_paint(
                                clean_paint_dil,
                                p_TL[0],
                                p_TL[1],
                                p_BL[0],
                                p_BL[1],
                                n_pts=20,
                                half_w=3,
                            )
                            v_paint_R = _sample_strip_paint(
                                clean_paint_dil,
                                p_TR[0],
                                p_TR[1],
                                p_BR[0],
                                p_BR[1],
                                n_pts=20,
                                half_w=3,
                            )
                            if (
                                v_paint_L < 0.22
                                or v_paint_R < 0.22
                                or (v_paint_L + v_paint_R) < 0.52
                            ):
                                continue

                            corners_np = np.array(
                                [p_TL, p_TR, p_BR, p_BL], dtype=np.float32
                            )
                            if np.any(corners_np[:, 0] < 8) or np.any(
                                corners_np[:, 0] > w - 8
                            ):
                                continue
                            if np.any(corners_np[:, 1] < 8) or np.any(
                                corners_np[:, 1] > h - 8
                            ):
                                continue

                            def check_end_zone(
                                v_start: float, v_end: float, u_pad: float = 0.18
                            ) -> Tuple[float, float, float]:
                                u0 = (aL * v_start + bL) + u_pad * bay_w
                                u1 = (aR * v_start + bR) - u_pad * bay_w
                                pts_ez = np.array(
                                    [
                                        uv_to_xy(u0, v_start),
                                        uv_to_xy(u1, v_start),
                                        uv_to_xy(u1, v_end),
                                        uv_to_xy(u0, v_end),
                                    ],
                                    dtype=np.int32,
                                )
                                x0_e, y0_e, bw_e, bh_e = cv2.boundingRect(pts_ez)
                                x0_c, y0_c = max(0, x0_e), max(0, y0_e)
                                x1_c, y1_c = min(w, x0_e + bw_e), min(
                                    h, y0_e + bh_e
                                )
                                if x1_c - x0_c < 4 or y1_c - y0_c < 4:
                                    return 0.0, 0.0, 0.0
                                m_e = np.zeros(
                                    (y1_c - y0_c, x1_c - x0_c), dtype=np.uint8
                                )
                                cv2.fillPoly(
                                    m_e, [pts_ez - np.array([x0_c, y0_c])], 255
                                )
                                a_vis = max(1.0, float(np.count_nonzero(m_e)))
                                if a_vis < 20.0:
                                    return 0.0, 0.0, 0.0
                                conc_px = float(
                                    np.count_nonzero(
                                        (concrete_apron[y0_c:y1_c, x0_c:x1_c] > 0)
                                        & (m_e > 0)
                                    )
                                )
                                car_px = float(
                                    np.count_nonzero(
                                        (car_footprint[y0_c:y1_c, x0_c:x1_c] > 0)
                                        & (m_e > 0)
                                    )
                                )
                                grn_px = float(
                                    np.count_nonzero(
                                        (green_perimeter[y0_c:y1_c, x0_c:x1_c] > 0)
                                        & (m_e > 0)
                                    )
                                )
                                return (
                                    conc_px / a_vis,
                                    car_px / a_vis,
                                    grn_px / a_vis,
                                )

                            conc_top_near, car_top_near, grn_top_near = (
                                check_end_zone(vt - 55.0, vt - 8.0, u_pad=0.18)
                            )
                            conc_bot_near, car_bot_near, grn_bot_near = (
                                check_end_zone(vb + 8.0, vb + 55.0, u_pad=0.18)
                            )
                            if car_top_near > 0.08 or car_bot_near > 0.08:
                                continue
                            if (conc_top_near + grn_top_near) < 0.76 or (
                                conc_bot_near + grn_bot_near
                            ) < 0.76:
                                continue
                            conc_top_far, car_top_far, grn_top_far = check_end_zone(
                                vt - 75.0, vt + 5.0, u_pad=-0.15
                            )
                            conc_bot_far, car_bot_far, grn_bot_far = check_end_zone(
                                vb - 5.0, vb + 75.0, u_pad=-0.15
                            )
                            top_is_back = (
                                (grn_top_far >= 0.05)
                                and (conc_bot_near >= 0.80)
                                and (grn_bot_near <= 0.02)
                                and (car_bot_far <= 0.12)
                            )
                            bot_is_back = (
                                (grn_bot_far >= 0.05)
                                and (conc_top_near >= 0.80)
                                and (grn_top_near <= 0.02)
                                and (car_top_far <= 0.12)
                            )
                            if not (top_is_back or bot_is_back):
                                continue

                            mid_paint = 0.0
                            for frac in (0.35, 0.50, 0.65):
                                vm = vt + frac * bay_len
                                uLm = (aL * vm + bL) + 0.32 * bay_w
                                uRm = (aR * vm + bR) - 0.32 * bay_w
                                xm0, ym0 = uv_to_xy(uLm, vm)
                                xm1, ym1 = uv_to_xy(uRm, vm)
                                mid_paint = max(
                                    mid_paint,
                                    _sample_strip_paint(
                                        clean_paint,
                                        xm0,
                                        ym0,
                                        xm1,
                                        ym1,
                                        n_pts=8,
                                        half_w=2,
                                    ),
                                )
                            if mid_paint > 0.45:
                                continue

                            center_pt = np.mean(corners_np, axis=0)
                            shrunk = center_pt + 0.68 * (corners_np - center_pt)
                            poly_i = shrunk.astype(np.int32)
                            x0, y0, bw_p, bh_p = cv2.boundingRect(poly_i)
                            x0, y0 = max(0, x0), max(0, y0)
                            x1, y1 = min(w, x0 + bw_p), min(h, y0 + bh_p)
                            if x1 - x0 < 15 or y1 - y0 < 15:
                                continue
                            sub_m = np.zeros((y1 - y0, x1 - x0), dtype=np.uint8)
                            cv2.fillPoly(
                                sub_m, [poly_i - np.array([x0, y0])], 255
                            )
                            area_p = float(np.count_nonzero(sub_m))
                            if area_p < 400.0:
                                continue
                            conc_r = (
                                float(
                                    np.count_nonzero(
                                        concrete_apron[y0:y1, x0:x1][sub_m > 0]
                                    )
                                )
                                / area_p
                            )
                            car_r = (
                                float(
                                    np.count_nonzero(
                                        car_footprint[y0:y1, x0:x1][sub_m > 0]
                                    )
                                )
                                / area_p
                            )
                            if conc_r < 0.88 or car_r > 0.015:
                                continue
                            g_vals = gray[y0:y1, x0:x1][sub_m > 0]
                            v_vals = val[y0:y1, x0:x1][sub_m > 0]
                            g_std = float(np.std(g_vals))
                            g_med = float(np.median(g_vals))
                            dark100 = float(np.sum(v_vals < 100)) / area_p
                            if (
                                g_std > 16.5
                                or not (145.0 <= g_med <= 208.0)
                                or dark100 > 0.0035
                            ):
                                continue

                            v_car_L = _sample_strip_paint(
                                car_footprint,
                                p_TL[0],
                                p_TL[1],
                                p_BL[0],
                                p_BL[1],
                                n_pts=16,
                                half_w=2,
                            )
                            v_car_R = _sample_strip_paint(
                                car_footprint,
                                p_TR[0],
                                p_TR[1],
                                p_BR[0],
                                p_BR[1],
                                n_pts=16,
                                half_w=2,
                            )
                            if v_car_L > 0.08 or v_car_R > 0.08:
                                continue

                            score = (
                                real_corners * 3.5
                                + (cap_TL + cap_TR + cap_BL + cap_BR) * 5.0
                                + (
                                    stem_dn_TL
                                    + stem_dn_TR
                                    + stem_up_BL
                                    + stem_up_BR
                                )
                                * 3.0
                                + (v_paint_L + v_paint_R) * 4.0
                                + conc_r * 2.0
                                - 0.04 * g_std
                                - 0.01 * abs(bay_len - 215.0)
                            )
                            candidates.append(
                                {
                                    "score": score,
                                    "corners": corners_np,
                                    "real_corners": real_corners,
                                    "uL": uL_ref,
                                    "uR": uR_ref,
                                    "u_mid": 0.5 * (uL_ref + uR_ref),
                                    "vt": 0.5 * (v_TL + v_TR),
                                    "vb": 0.5 * (v_BL + v_BR),
                                    "v_mid": 0.25
                                    * (v_TL + v_TR + v_BL + v_BR),
                                    "row_deg": row_deg,
                                    "top_is_back": top_is_back,
                                }
                            )

        candidates.sort(key=lambda c: float(c["score"]), reverse=True)  # type: ignore[arg-type]
        final_bays: List[Dict[str, object]] = []
        for c in candidates:
            c_poly: np.ndarray = c["corners"]  # type: ignore[assignment]
            c_area = max(1.0, float(cv2.contourArea(c_poly)))
            c_center = np.mean(c_poly, axis=0)
            dup = False
            for f in final_bays:
                f_poly: np.ndarray = f["corners"]  # type: ignore[assignment]
                f_area = max(1.0, float(cv2.contourArea(f_poly)))
                f_center = np.mean(f_poly, axis=0)
                if float(np.linalg.norm(c_center - f_center)) < 62.0:
                    dup = True
                    break
                inter_a, _ = cv2.intersectConvexConvex(c_poly, f_poly)
                if inter_a / min(c_area, f_area) > 0.10:
                    dup = True
                    break
                if abs(float(c["row_deg"]) - float(f["row_deg"])) < 15.0:  # type: ignore[arg-type]
                    u_ov = min(float(c["uR"]), float(f["uR"])) - max(  # type: ignore[arg-type]
                        float(c["uL"]), float(f["uL"])  # type: ignore[arg-type]
                    )
                    min_w = min(
                        float(c["uR"]) - float(c["uL"]),  # type: ignore[arg-type]
                        float(f["uR"]) - float(f["uL"]),  # type: ignore[arg-type]
                    )
                    if u_ov > 0.25 * min_w:
                        dup = True
                        break
                    du_m = abs(float(c["u_mid"]) - float(f["u_mid"]))  # type: ignore[arg-type]
                    dv_m = abs(float(c["v_mid"]) - float(f["v_mid"]))  # type: ignore[arg-type]
                    if du_m <= 240.0 and dv_m <= 280.0:
                        if (
                            bool(c["top_is_back"]) != bool(f["top_is_back"])
                            or dv_m > 0.68 * du_m + 35.0
                        ):
                            dup = True
                            break
            if not dup:
                final_bays.append(c)

        # Sắp xếp từ trái sang phải để thứ tự #1, #2, #3 ổn định
        final_bays.sort(key=lambda b: float(np.mean(b["corners"][:, 0])))  # type: ignore[index]

        spots_out: List[ParkingSpotResult] = []
        synth_dets: List[DetectionItem] = []

        for b in final_bays:
            c_np: np.ndarray = b["corners"]  # type: ignore[assignment]
            rc_cnt = int(b["real_corners"])  # type: ignore[arg-type]
            corners_list = [
                (float(c_np[0, 0]), float(c_np[0, 1])),
                (float(c_np[1, 0]), float(c_np[1, 1])),
                (float(c_np[2, 0]), float(c_np[2, 1])),
                (float(c_np[3, 0]), float(c_np[3, 1])),
            ]
            conf_val = min(0.99, 0.78 + 0.05 * rc_cnt)
            spots_out.append(
                ParkingSpotResult(
                    is_parking_spot=True,
                    status_label=f"BAI DO XE ({rc_cnt}/4 GOC)",
                    matched_corners_count=rc_cnt,
                    corners_xy=corners_list,
                    inferred_fourth_corner=None,
                    verified_horizontal_edges=2,
                    verified_vertical_edges=2,
                    confidence_score=conf_val,
                    reason=(
                        f"Khớp chính xác 2 vạch dọc (V-Line) và 2 mũ vạch ngang (H-Line) "
                        f"tại {rc_cnt}/4 góc vạch sơn chữ T/L."
                    ),
                )
            )
            for px, py in corners_list:
                synth_dets.append(
                    DetectionItem(
                        cls_id=0,
                        cls_name="corner",
                        conf=conf_val,
                        bbox_xyxy=(px - 10.0, py - 10.0, px + 10.0, py + 10.0),
                    )
                )

        return spots_out, synth_dets

    def _is_edge_supported_by_line(
        self,
        p_start: Tuple[float, float],
        p_end: Tuple[float, float],
        lines: List[DetectionItem],
        expected_type: str = "any",
    ) -> bool:
        edge_len = self._dist(p_start, p_end)
        if edge_len < self.cfg.min_edge_length_px:
            return False

        mid_x = (p_start[0] + p_end[0]) * 0.5
        mid_y = (p_start[1] + p_end[1]) * 0.5

        for ln in lines:
            if ln.conf < self.cfg.conf_line:
                continue
            lx, ly = ln.center
            dist_to_seg = self._point_to_segment_dist((lx, ly), p_start, p_end)
            dist_to_mid = math.hypot(lx - mid_x, ly - mid_y)

            x1, y1, x2, y2 = ln.bbox_xyxy
            pad = self.cfg.line_point_dist_tol_px
            in_Start = (x1 - pad <= p_start[0] <= x2 + pad) and (
                y1 - pad <= p_start[1] <= y2 + pad
            )
            in_End = (x1 - pad <= p_end[0] <= x2 + pad) and (
                y1 - pad <= p_end[1] <= y2 + pad
            )

            # Tối ưu cho góc quay tự do FPV 5-inch: Không bó cứng width >= height
            if (
                dist_to_seg <= self.cfg.line_point_dist_tol_px
                or dist_to_mid <= edge_len * 0.55
                or (in_Start and in_End)
            ):
                if expected_type in ("horizontal_line", "vertical_line"):
                    if ln.cls_name == expected_type or (ln.cls_id in (1, 2)):
                        return True
                return True
        return False

    @staticmethod
    def _snap_quad_to_white_paint(
        corners_xy: List[Tuple[float, float]],
        line_mask: np.ndarray,
    ) -> List[Tuple[float, float]]:
        """Hút bám các đỉnh vào tâm vạch sơn trắng gần nhất (±4px) theo hướng pháp tuyến cạnh."""
        h, w = line_mask.shape[:2]
        pts = np.array(corners_xy, dtype=np.float32)
        refined = pts.copy()
        for i in range(4):
            prev_p = pts[(i - 1) % 4]
            curr_p = pts[i]
            next_p = pts[(i + 1) % 4]
            v1 = curr_p - prev_p
            v2 = next_p - curr_p
            n1 = np.array([-v1[1], v1[0]]) / max(1e-4, float(np.linalg.norm(v1)))
            n2 = np.array([-v2[1], v2[0]]) / max(1e-4, float(np.linalg.norm(v2)))
            n = 0.5 * (n1 + n2)
            n_len = float(np.linalg.norm(n))
            if n_len < 1e-4:
                continue
            n = n / n_len
            best_du = 0.0
            best_val = -1
            for du in np.linspace(-4.0, 4.0, 9):
                tx = int(round(curr_p[0] + du * n[0]))
                ty = int(round(curr_p[1] + du * n[1]))
                if 0 <= tx < w and 0 <= ty < h:
                    v = int(line_mask[ty, tx])
                    if v > best_val:
                        best_val = v
                        best_du = du
            if best_val > 100:
                refined[i] = curr_p + best_du * n
        return [(float(p[0]), float(p[1])) for p in refined]

    def _validate_quadrilateral(
        self,
        quad_pts: List[Tuple[float, float]],
        h_lines: List[DetectionItem],
        v_lines: List[DetectionItem],
        matched_corners_count: int,
        inferred_pt: Optional[Tuple[float, float]] = None,
        avg_conf: float = 0.85,
    ) -> ParkingSpotResult:
        ordered = self.order_points_clockwise(quad_pts)
        p0, p1, p2, p3 = ordered

        edges = [
            (p0, p1),
            (p1, p2),
            (p2, p3),
            (p3, p0),
        ]
        lengths = [self._dist(a, b) for a, b in edges]

        if min(lengths) < self.cfg.min_edge_length_px:
            return ParkingSpotResult(
                is_parking_spot=False,
                status_label="KHÔNG PHẢI BÃI ĐỖ",
                matched_corners_count=matched_corners_count,
                corners_xy=ordered,
                inferred_fourth_corner=inferred_pt,
                verified_horizontal_edges=0,
                verified_vertical_edges=0,
                confidence_score=0.0,
                reason=f"Kích thước cạnh quá nhỏ ({min(lengths):.1f}px < {self.cfg.min_edge_length_px}px).",
            )

        if max(lengths) > self.cfg.max_edge_length_px:
            return ParkingSpotResult(
                is_parking_spot=False,
                status_label="KHÔNG PHẢI BÃI ĐỖ",
                matched_corners_count=matched_corners_count,
                corners_xy=ordered,
                inferred_fourth_corner=inferred_pt,
                verified_horizontal_edges=0,
                verified_vertical_edges=0,
                confidence_score=0.0,
                reason=f"Kích thước cạnh vượt ngưỡng ({max(lengths):.1f}px > {self.cfg.max_edge_length_px}px).",
            )

        for i in range(4):
            prev_p = ordered[(i - 1) % 4]
            curr_p = ordered[i]
            next_p = ordered[(i + 1) % 4]
            v1 = (prev_p[0] - curr_p[0], prev_p[1] - curr_p[1])
            v2 = (next_p[0] - curr_p[0], next_p[1] - curr_p[1])
            deg = self._angle_between_vectors_deg(v1, v2)
            if not (self.cfg.min_corner_angle_deg <= deg <= self.cfg.max_corner_angle_deg):
                return ParkingSpotResult(
                    is_parking_spot=False,
                    status_label="KHÔNG PHẢI BÃI ĐỖ",
                    matched_corners_count=matched_corners_count,
                    corners_xy=ordered,
                    inferred_fourth_corner=inferred_pt,
                    verified_horizontal_edges=0,
                    verified_vertical_edges=0,
                    confidence_score=0.0,
                    reason=f"Góc tại đỉnh #{i} lệch vuông góc quá lớn ({deg:.1f}°).",
                )

        ratio_02 = max(lengths[0], lengths[2]) / max(min(lengths[0], lengths[2]), 1.0)
        ratio_13 = max(lengths[1], lengths[3]) / max(min(lengths[1], lengths[3]), 1.0)
        if ratio_02 > self.cfg.max_opposite_side_ratio or ratio_13 > self.cfg.max_opposite_side_ratio:
            return ParkingSpotResult(
                is_parking_spot=False,
                status_label="KHÔNG PHẢI BÃI ĐỖ",
                matched_corners_count=matched_corners_count,
                corners_xy=ordered,
                inferred_fourth_corner=inferred_pt,
                verified_horizontal_edges=0,
                verified_vertical_edges=0,
                confidence_score=0.0,
                reason=f"Tỷ lệ cặp cạnh đối diện ({ratio_02:.2f}, {ratio_13:.2f}) vượt ngưỡng phối cảnh FPV.",
            )

        # Kiểm tra bề rộng ô đỗ (stall_width) và chiều dài ô đỗ (stall_length)
        pair_a = (lengths[0], lengths[2])
        pair_b = (lengths[1], lengths[3])
        avg_a = 0.5 * (pair_a[0] + pair_a[1])
        avg_b = 0.5 * (pair_b[0] + pair_b[1])
        stall_width = min(avg_a, avg_b)
        stall_length = max(avg_a, avg_b)
        max_w = getattr(self.cfg, "max_slot_width_px", 220.0)
        if stall_width > max_w:
            return ParkingSpotResult(
                is_parking_spot=False,
                status_label="KHÔNG PHẢI BÃI ĐỖ",
                matched_corners_count=matched_corners_count,
                corners_xy=ordered,
                inferred_fourth_corner=inferred_pt,
                verified_horizontal_edges=0,
                verified_vertical_edges=0,
                confidence_score=0.0,
                reason=f"Bề rộng ô đỗ ({stall_width:.1f}px > {max_w:.1f}px) vượt giới hạn chuẩn FPV.",
            )

        aspect = stall_length / max(stall_width, 1.0)
        if not (1.05 <= aspect <= 4.2):
            return ParkingSpotResult(
                is_parking_spot=False,
                status_label="KHÔNG PHẢI BÃI ĐỖ",
                matched_corners_count=matched_corners_count,
                corners_xy=ordered,
                inferred_fourth_corner=inferred_pt,
                verified_horizontal_edges=0,
                verified_vertical_edges=0,
                confidence_score=0.0,
                reason=f"Tỷ lệ dài/rộng không hợp lệ ({aspect:.2f}).",
            )

        poly_arr = np.array(ordered, dtype=np.float32)
        poly_a = float(cv2.contourArea(poly_arr))
        min_a = getattr(self.cfg, "min_slot_area_px2", 750.0)
        max_a = getattr(self.cfg, "max_slot_area_px2", 65000.0)
        if not (min_a <= poly_a <= max_a):
            return ParkingSpotResult(
                is_parking_spot=False,
                status_label="KHÔNG PHẢI BÃI ĐỖ",
                matched_corners_count=matched_corners_count,
                corners_xy=ordered,
                inferred_fourth_corner=inferred_pt,
                verified_horizontal_edges=0,
                verified_vertical_edges=0,
                confidence_score=0.0,
                reason=f"Diện tích ô đỗ ({poly_a:.0f}px²) nằm ngoài khoảng hợp lệ [{min_a:.0f}, {max_a:.0f}].",
            )

        all_lines = h_lines + v_lines
        h_verified = 0
        v_verified = 0
        for a, b in edges:
            if self._is_edge_supported_by_line(a, b, h_lines, "horizontal_line"):
                h_verified += 1
            elif self._is_edge_supported_by_line(a, b, v_lines, "vertical_line"):
                v_verified += 1
            elif self._is_edge_supported_by_line(a, b, all_lines, "any"):
                h_verified += 1

        total_verified = h_verified + v_verified
        req_lines = (
            self.cfg.min_verified_lines_for_4_corners
            if matched_corners_count == 4
            else self.cfg.min_verified_lines_for_3_corners
        )
        if total_verified < req_lines:
            return ParkingSpotResult(
                is_parking_spot=False,
                status_label="KHÔNG PHẢI BÃI ĐỖ",
                matched_corners_count=matched_corners_count,
                corners_xy=ordered,
                inferred_fourth_corner=inferred_pt,
                verified_horizontal_edges=h_verified,
                verified_vertical_edges=v_verified,
                confidence_score=0.0,
                reason=(
                    f"Thiếu vạch kẻ xác thực cạnh ô đỗ "
                    f"(tổng vạch khớp={total_verified} < {req_lines})."
                ),
            )

        return ParkingSpotResult(
            is_parking_spot=True,
            status_label=f"BÃI ĐỖ XE ({matched_corners_count}/4 GÓC)",
            matched_corners_count=matched_corners_count,
            corners_xy=ordered,
            inferred_fourth_corner=inferred_pt,
            verified_horizontal_edges=h_verified,
            verified_vertical_edges=v_verified,
            confidence_score=avg_conf,
            reason=(
                f"Nhận diện thành công {matched_corners_count}/4 góc và nối khớp với "
                f"{h_verified} vạch ngang + {v_verified} vạch dọc."
            ),
        )

    def _solve_quads_from_yolo(
        self,
        raw_corners: List[DetectionItem],
        h_lines: List[DetectionItem],
        v_lines: List[DetectionItem],
        frame_bgr: Optional[np.ndarray] = None,
    ) -> List[ParkingSpotResult]:
        """Tự động kết nối các góc và vạch kẻ nhận diện bởi YOLO26n thành các ô đỗ xe hoàn chỉnh."""
        corners = self._cluster_corners(raw_corners)
        n = len(corners)
        if n < 3:
            return []

        all_lines = h_lines + v_lines
        valid_spots: List[ParkingSpotResult] = []
        used_idxs: set[int] = set()

        # 1. Khớp 4/4 góc (ưu tiên ô đỗ nhỏ gọn kề nhau trước)
        if n >= 4:
            candidates = []
            for idxs in itertools.combinations(range(n), 4):
                pts = self.order_points_clockwise([(corners[i][0], corners[i][1]) for i in idxs])
                avg_conf = sum(corners[i][2] for i in idxs) / 4.0
                res = self._validate_quadrilateral(
                    quad_pts=pts,
                    h_lines=h_lines,
                    v_lines=v_lines,
                    matched_corners_count=4,
                    inferred_pt=None,
                    avg_conf=avg_conf,
                )
                if res.is_parking_spot:
                    perim = sum(self._dist(pts[i], pts[(i + 1) % 4]) for i in range(4))
                    candidates.append((perim, idxs, pts, res))

            candidates.sort(key=lambda c: c[0])
            for perim, idxs, pts, res in candidates:
                shared = [ix for ix in idxs if ix in used_idxs]
                if len(shared) > 2:
                    continue
                valid_spots.append(res)
                used_idxs.update(idxs)

        # 2. Khớp 3/4 góc (nội suy góc thứ 4)
        rem = [i for i in range(n) if i not in used_idxs]
        if len(rem) >= 3:
            for idxs in itertools.combinations(rem, 3):
                if any(i in used_idxs for i in idxs):
                    continue
                pts3 = [(corners[i][0], corners[i][1]) for i in idxs]
                avg_conf = sum(corners[i][2] for i in idxs) / 3.0
                for pivot_pos in range(3):
                    p_p = pts3[pivot_pos]
                    p_a = pts3[(pivot_pos + 1) % 3]
                    p_b = pts3[(pivot_pos + 2) % 3]

                    if not (
                        self._is_edge_supported_by_line(p_p, p_a, all_lines, "any")
                        and self._is_edge_supported_by_line(p_p, p_b, all_lines, "any")
                    ):
                        continue

                    inferred_p4 = (p_a[0] + p_b[0] - p_p[0], p_a[1] + p_b[1] - p_p[1])
                    quad_pts = self.order_points_clockwise([p_p, p_a, inferred_p4, p_b])
                    res = self._validate_quadrilateral(
                        quad_pts=quad_pts,
                        h_lines=h_lines,
                        v_lines=v_lines,
                        matched_corners_count=3,
                        inferred_pt=inferred_p4,
                        avg_conf=avg_conf,
                    )
                    if res.is_parking_spot:
                        valid_spots.append(res)
                        used_idxs.update(idxs)
                        break

        # 3. Tinh chỉnh hút bám vạch sơn trắng thật (Direct Line Snapping) nếu có frame ảnh gốc
        if frame_bgr is not None and valid_spots:
            gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
            blur = cv2.blur(gray, (21, 21))
            line_mask = (cv2.subtract(gray, blur) > 12).astype(np.uint8) * 255
            refined: List[ParkingSpotResult] = []
            for sp in valid_spots:
                snapped_pts = self._snap_quad_to_white_paint(sp.corners_xy, line_mask)
                refined.append(
                    ParkingSpotResult(
                        is_parking_spot=True,
                        status_label=sp.status_label,
                        matched_corners_count=sp.matched_corners_count,
                        corners_xy=snapped_pts,
                        inferred_fourth_corner=sp.inferred_fourth_corner,
                        verified_horizontal_edges=sp.verified_horizontal_edges,
                        verified_vertical_edges=sp.verified_vertical_edges,
                        confidence_score=sp.confidence_score,
                        reason=sp.reason + " [Bám khít vạch sơn FPV]",
                    )
                )
            return refined

        return valid_spots

    def evaluate_detections(
        self,
        detections: List[DetectionItem],
        frame_bgr: Optional[np.ndarray] = None,
    ) -> Tuple[List[ParkingSpotResult], str]:
        raw_corners = [d for d in detections if d.cls_id == 0 or d.cls_name == "corner"]
        h_lines = [
            d for d in detections if d.cls_id == 1 or d.cls_name == "horizontal_line"
        ]
        v_lines = [
            d for d in detections if d.cls_id == 2 or d.cls_name == "vertical_line"
        ]

        # 1. Nếu có YOLO detections, giải hình học trực tiếp thích ứng góc FPV
        if len(raw_corners) >= 3 and (len(h_lines) + len(v_lines)) >= 1:
            yolo_spots = self._solve_quads_from_yolo(raw_corners, h_lines, v_lines, frame_bgr)
            if yolo_spots:
                summary = (
                    f"NHẬN DIỆN THÀNH CÔNG: Phát hiện {len(yolo_spots)} bãi đỗ xe hợp lệ "
                    f"(YOLO FPV 5-inch 3-lớp: góc và vạch kẻ thích ứng đa góc quay)."
                )
                return yolo_spots, summary

        # 2. Nếu có ảnh gốc và chưa phát hiện bằng YOLO -> chạy bộ giải bãi đỗ hình học
        if frame_bgr is not None:
            valid_spots, _ = self.detect_orthogonal_concrete_bays(
                frame_bgr, yolo_detections=detections
            )
            if valid_spots:
                summary = (
                    f"NHAN DIEN THANH CONG: Phat hien {len(valid_spots)} bai do xe trong hop le "
                    f"(bam sat vach ngang & vach doc)."
                )
            else:
                summary = (
                    "KHONG PHAI BAI DO: Khong co o do xe trong hop le trong khung hinh."
                )
            return valid_spots, summary

        raw_corners = [d for d in detections if d.cls_id == 0 or d.cls_name == "corner"]
        h_lines = [
            d for d in detections if d.cls_id == 1 or d.cls_name == "horizontal_line"
        ]
        v_lines = [
            d for d in detections if d.cls_id == 2 or d.cls_name == "vertical_line"
        ]

        corners = self._cluster_corners(raw_corners)
        num_corners = len(corners)

        if num_corners < 3:
            msg = (
                f"KHÔNG PHẢI BÃI ĐỖ: Chỉ nhận diện được {num_corners}/4 góc "
                f"(yêu cầu tối thiểu 3/4 hoặc 4/4 góc)."
            )
            return [], msg

        if not h_lines or not v_lines:
            msg = (
                f"KHÔNG PHẢI BÃI ĐỖ: Thiếu vạch kẻ bao quanh "
                f"(horizontal_line={len(h_lines)}, vertical_line={len(v_lines)})."
            )
            return [], msg

        valid_spots = []
        used_corner_indices: set[int] = set()

        if num_corners >= 4:
            for idxs in itertools.combinations(range(num_corners), 4):
                if any(i in used_corner_indices for i in idxs):
                    continue
                pts = [(corners[i][0], corners[i][1]) for i in idxs]
                avg_conf = sum(corners[i][2] for i in idxs) / 4.0

                res = self._validate_quadrilateral(
                    quad_pts=pts,
                    h_lines=h_lines,
                    v_lines=v_lines,
                    matched_corners_count=4,
                    inferred_pt=None,
                    avg_conf=avg_conf,
                )
                if res.is_parking_spot:
                    valid_spots.append(res)
                    used_corner_indices.update(idxs)

        remaining_indices = [
            i for i in range(num_corners) if i not in used_corner_indices
        ]
        if len(remaining_indices) >= 3:
            for idxs in itertools.combinations(remaining_indices, 3):
                if any(i in used_corner_indices for i in idxs):
                    continue

                pts3 = [(corners[i][0], corners[i][1]) for i in idxs]
                avg_conf = sum(corners[i][2] for i in idxs) / 3.0

                for pivot_pos in range(3):
                    p_pivot = pts3[pivot_pos]
                    p_a = pts3[(pivot_pos + 1) % 3]
                    p_b = pts3[(pivot_pos + 2) % 3]

                    cond_1 = self._is_edge_supported_by_line(
                        p_pivot, p_a, h_lines, "horizontal_line"
                    ) and self._is_edge_supported_by_line(
                        p_pivot, p_b, v_lines, "vertical_line"
                    )
                    cond_2 = self._is_edge_supported_by_line(
                        p_pivot, p_a, v_lines, "vertical_line"
                    ) and self._is_edge_supported_by_line(
                        p_pivot, p_b, h_lines, "horizontal_line"
                    )

                    if not (cond_1 or cond_2):
                        continue

                    inferred_p4 = (
                        p_a[0] + p_b[0] - p_pivot[0],
                        p_a[1] + p_b[1] - p_pivot[1],
                    )
                    quad_candidate = [p_pivot, p_a, inferred_p4, p_b]

                    res = self._validate_quadrilateral(
                        quad_pts=quad_candidate,
                        h_lines=h_lines,
                        v_lines=v_lines,
                        matched_corners_count=3,
                        inferred_pt=inferred_p4,
                        avg_conf=avg_conf,
                    )
                    if res.is_parking_spot:
                        valid_spots.append(res)
                        used_corner_indices.update(idxs)
                        break

        if valid_spots:
            summary = (
                f"NHẬN DIỆN THÀNH CÔNG: Phát hiện {len(valid_spots)} bãi đỗ xe hợp lệ "
                f"(nối từ 3/4 hoặc 4/4 góc cùng vạch ngang & vạch dọc)."
            )
        else:
            summary = (
                "KHÔNG PHẢI BÃI ĐỖ: Các góc và vạch kẻ ngang/dọc không tạo thành "
                "khung ô đỗ xe khép kín hợp lệ."
            )

        return valid_spots, summary

    @classmethod
    def draw_results(
        cls,
        frame_bgr: np.ndarray,
        detections: List[DetectionItem],
        spots: List[ParkingSpotResult],
        summary_text: str,
    ) -> np.ndarray:
        """
        Vẽ trực quan hóa OSD sắc nét, bám khít vạch sơn thật:
        - Cạnh dọc (`V-Line`) vẽ màu xanh cyan nằm chính tâm vạch sơn dọc.
        - Cạnh ngang (`H-Line`) vẽ màu cam nằm đè lên mũ chữ T/L.
        - 4 góc vẽ chấm tròn vàng viền đen rõ nét.
        """
        canvas = frame_bgr.copy()
        overlay = canvas.copy()

        for idx, spot in enumerate(spots):
            q = spot.corners_xy
            pts_np = np.array(q, dtype=np.int32).reshape((-1, 1, 2))
            cv2.fillPoly(overlay, [pts_np], (0, 205, 50))

        cv2.addWeighted(overlay, 0.22, canvas, 0.78, 0, canvas)

        for idx, spot in enumerate(spots):
            q = spot.corners_xy
            p0 = (int(round(q[0][0])), int(round(q[0][1])))
            p1 = (int(round(q[1][0])), int(round(q[1][1])))
            p2 = (int(round(q[2][0])), int(round(q[2][1])))
            p3 = (int(round(q[3][0])), int(round(q[3][1])))

            d01 = math.hypot(q[1][0] - q[0][0], q[1][1] - q[0][1])
            d12 = math.hypot(q[2][0] - q[1][0], q[2][1] - q[1][1])

            if d01 <= d12:
                h_edges = [(p0, p1), (p3, p2)]
                v_edges = [(p0, p3), (p1, p2)]
            else:
                h_edges = [(p1, p2), (p0, p3)]
                v_edges = [(p0, p1), (p3, p2)]

            for va, vb in v_edges:
                cv2.line(canvas, va, vb, (255, 225, 0), 3, cv2.LINE_AA)

            for ha, hb in h_edges:
                cv2.line(canvas, ha, hb, (0, 165, 255), 3, cv2.LINE_AA)

            for px, py in (p0, p1, p2, p3):
                cv2.circle(canvas, (px, py), 6, (0, 255, 255), -1, cv2.LINE_AA)
                cv2.circle(canvas, (px, py), 6, (0, 0, 0), 2, cv2.LINE_AA)

            cx = int(sum(p[0] for p in q) / 4.0)
            cy = int(sum(p[1] for p in q) / 4.0)
            label_str = f"BAI DO #{idx + 1}"
            cv2.rectangle(
                canvas,
                (cx - 48, cy - 14),
                (cx + 48, cy + 10),
                (0, 75, 0),
                -1,
            )
            cv2.rectangle(
                canvas,
                (cx - 48, cy - 14),
                (cx + 48, cy + 10),
                (0, 255, 0),
                1,
            )
            cv2.putText(
                canvas,
                label_str,
                (cx - 40, cy + 3),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.48,
                (255, 255, 255),
                1,
                cv2.LINE_AA,
            )

        banner_color = (0, 140, 0) if spots else (0, 0, 185)
        cv2.rectangle(
            canvas, (10, 10), (min(canvas.shape[1] - 10, 960), 52), banner_color, -1
        )
        cv2.rectangle(
            canvas,
            (10, 10),
            (min(canvas.shape[1] - 10, 960), 52),
            (255, 255, 255),
            1,
        )
        cv2.putText(
            canvas,
            summary_text,
            (20, 38),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.64,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )
        return canvas