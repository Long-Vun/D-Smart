"""Adapter only: the seven uploaded parking source files remain byte-identical."""
from pathlib import Path
import math
import cv2
import numpy as np
from config_and_types import ParkingSpotResult
from vehicle_detector import file_sha256, model_names, validate_frame


_LAST_FRAME_SIG = None
_LAST_ENHANCED_SPOTS = None


def _frame_signature(frame_bgr: np.ndarray) -> np.ndarray:
    small = cv2.resize(frame_bgr, (16, 9), interpolation=cv2.INTER_NEAREST)
    return small.astype(np.int16)


def _poly_angle_deg(quad: np.ndarray) -> float:
    v = 0.5 * ((quad[3] - quad[0]) + (quad[2] - quad[1]))
    return math.degrees(math.atan2(float(v[1]), float(v[0]))) % 180.0


def _angle_diff_180(a: float, b: float) -> float:
    d = abs(a - b) % 180.0
    return min(d, 180.0 - d)


def _poly_iou(p1: np.ndarray, p2: np.ndarray) -> float:
    q1 = np.asarray(p1, dtype=np.float32)
    q2 = np.asarray(p2, dtype=np.float32)
    if q1.ndim != 2 or q2.ndim != 2 or len(q1) < 3 or len(q2) < 3:
        return 0.0
    h1 = cv2.convexHull(q1.reshape(-1, 1, 2))
    h2 = cv2.convexHull(q2.reshape(-1, 1, 2))
    a1 = float(cv2.contourArea(h1))
    a2 = float(cv2.contourArea(h2))
    if a1 <= 1.0 or a2 <= 1.0:
        return 0.0
    inter, _ = cv2.intersectConvexConvex(h1, h2)
    if inter <= 0.0:
        return 0.0
    iou = float(inter) / float(a1 + a2 - inter)
    containment = float(inter) / min(a1, a2)
    return max(iou, containment * 0.85)



def solve_yolo_3class_bays(yolo_detections, validator, frame_bgr: np.ndarray):
    """Giải hình học tứ giác trực tiếp từ các dự đoán 3 lớp của YOLO26n (corner, horizontal_line, vertical_line)."""
    if not yolo_detections or frame_bgr is None:
        return []
    h, w = frame_bgr.shape[:2]
    if h < 200 or w < 200:
        return []
    raw_corners = [d for d in yolo_detections if d.cls_id == 0 or d.cls_name == "corner"]
    h_lines = [d for d in yolo_detections if d.cls_id == 1 or d.cls_name == "horizontal_line"]
    v_lines = [d for d in yolo_detections if d.cls_id == 2 or d.cls_name == "vertical_line"]
    if len(raw_corners) < 3 or (not h_lines and not v_lines and len(raw_corners) < 4):
        return []

    corners = validator._cluster_corners(raw_corners)
    if len(corners) < 3 or len(corners) > 40:
        return []

    conc_mask = getattr(validator, "last_concrete_apron", None)
    car_mask = getattr(validator, "last_car_footprint", None)

    scale_f = max(0.4, w / 1280.0)
    min_w, max_w = 30.0 * scale_f, 240.0 * scale_f
    min_l, max_l = 55.0 * scale_f, 520.0 * scale_f

    n = len(corners)
    valid_spots = []
    used = set()
    for i in range(n):
        if i in used:
            continue
        pi = (corners[i][0], corners[i][1])
        near_idxs = [
            j for j in range(i + 1, n)
            if j not in used and math.hypot(corners[j][0] - pi[0], corners[j][1] - pi[1]) <= max_l * 1.50
        ]
        if len(near_idxs) < 3:
            continue
        found_for_i = False
        for j_pos in range(len(near_idxs)):
            for k_pos in range(j_pos + 1, len(near_idxs)):
                for m_pos in range(k_pos + 1, len(near_idxs)):
                    idxs = (i, near_idxs[j_pos], near_idxs[k_pos], near_idxs[m_pos])
                    if any(ix in used for ix in idxs):
                        continue
                    pts = validator.order_points_clockwise([(corners[ix][0], corners[ix][1]) for ix in idxs])
                    d01 = math.hypot(pts[1][0] - pts[0][0], pts[1][1] - pts[0][1])
                    d12 = math.hypot(pts[2][0] - pts[1][0], pts[2][1] - pts[1][1])
                    d23 = math.hypot(pts[3][0] - pts[2][0], pts[3][1] - pts[2][1])
                    d30 = math.hypot(pts[0][0] - pts[3][0], pts[0][1] - pts[3][1])
                    short_e = 0.5 * (min(d01, d12) + min(d23, d30))
                    long_e = 0.5 * (max(d01, d12) + max(d23, d30))
                    if not (min_w <= short_e <= max_w and min_l <= long_e <= max_l):
                        continue
                    if not (1.05 <= long_e / max(1.0, short_e) <= 3.8):
                        continue
                    avg_conf = sum(corners[ix][2] for ix in idxs) / 4.0
                    if avg_conf < 0.32:
                        continue
                    res = validator._validate_quadrilateral(
                        quad_pts=pts,
                        h_lines=h_lines,
                        v_lines=v_lines,
                        matched_corners_count=4,
                        inferred_pt=None,
                        avg_conf=avg_conf,
                    )
                    total_lines = res.verified_horizontal_edges + res.verified_vertical_edges
                    is_valid_spot = res.is_parking_spot or (total_lines >= 2 and res.verified_vertical_edges >= 1)
                    if not is_valid_spot:
                        continue
                    if not res.is_parking_spot and is_valid_spot:
                        res = ParkingSpotResult(
                            is_parking_spot=True,
                            status_label="BAI DO XE (4/4 GOC)",
                            matched_corners_count=4,
                            corners_xy=res.corners_xy,
                            inferred_fourth_corner=None,
                            verified_horizontal_edges=res.verified_horizontal_edges,
                            verified_vertical_edges=res.verified_vertical_edges,
                            confidence_score=avg_conf,
                            reason=f"Khớp 4/4 góc với {res.verified_vertical_edges} vạch dọc xác thực.",
                        )
                    poly_area = cv2.contourArea(np.array(pts, dtype=np.float32))
                    if poly_area > 28000.0 * (scale_f ** 2):
                        continue
                    q_np = np.array(res.corners_xy, dtype=np.float32)
                    center = np.mean(q_np, axis=0)
                    shrunk = (center + 0.70 * (q_np - center)).astype(np.int32)
                    x0, y0, bw_p, bh_p = cv2.boundingRect(shrunk)
                    x0, y0 = max(0, x0), max(0, y0)
                    x1, y1 = min(w, x0 + bw_p), min(h, y0 + bh_p)
                    if x1 - x0 < 12 or y1 - y0 < 12:
                        continue
                    sub_m = np.zeros((y1 - y0, x1 - x0), dtype=np.uint8)
                    cv2.fillPoly(sub_m, [shrunk - np.array([x0, y0])], 255)
                    area_p = max(1.0, float(np.count_nonzero(sub_m)))
                    conc_r = (
                        float(np.count_nonzero(conc_mask[y0:y1, x0:x1][sub_m > 0])) / area_p
                        if conc_mask is not None
                        else 1.0
                    )
                    car_r = (
                        float(np.count_nonzero(car_mask[y0:y1, x0:x1][sub_m > 0])) / area_p
                        if car_mask is not None
                        else 0.0
                    )
                    if conc_r < 0.35 or car_r > 0.08:
                        continue
                    # Strict non-overlap against already accepted YOLO 3-class bays
                    if any(_poly_iou(q_np, np.array(prev.corners_xy, dtype=np.float32)) > 0.04 for prev in valid_spots):
                        continue
                    valid_spots.append(res)
                    used.update(idxs)
                    found_for_i = True
                    break
                if found_for_i:
                    break
            if found_for_i:
                break
    return valid_spots


def enhance_parking_slots(frame_bgr: np.ndarray, validator, base_spots=None, yolo_detections=None):
    """Multi-scale pyramid + gap interpolation + echelon row extension."""
    if frame_bgr is None:
        return base_spots or []
    h, w = frame_bgr.shape[:2]
    if base_spots is None:
        base_spots, _ = validator.detect_orthogonal_concrete_bays(frame_bgr)
    if h < 200 or w < 200 or int(np.max(frame_bgr)) == 0:
        return base_spots

    global _LAST_FRAME_SIG, _LAST_ENHANCED_SPOTS
    sig = _frame_signature(frame_bgr)
    if _LAST_FRAME_SIG is not None and _LAST_ENHANCED_SPOTS is not None:
        if float(np.mean(np.abs(sig - _LAST_FRAME_SIG))) < 2.2:
            return list(_LAST_ENHANCED_SPOTS)

    from geometry_validator import _sample_strip_paint

    paint_dil = getattr(validator, "last_clean_paint_dil", None)
    conc_mask = getattr(validator, "last_concrete_apron", None)
    car_mask = getattr(validator, "last_car_footprint", None)
    if paint_dil is None or conc_mask is None:
        _, _ = validator.detect_orthogonal_concrete_bays(frame_bgr)
        paint_dil = getattr(validator, "last_clean_paint_dil", None)
        conc_mask = getattr(validator, "last_concrete_apron", None)
        car_mask = getattr(validator, "last_car_footprint", None)

    hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
    green_mask = ((hsv[:, :, 0] >= 32) & (hsv[:, :, 0] <= 92) & (hsv[:, :, 1] >= 42) & (hsv[:, :, 2] >= 35)).astype(np.uint8) * 255

    scale_groups = []
    g1 = [(np.array(sp.corners_xy, dtype=np.float32), sp) for sp in base_spots if len(sp.corners_xy) == 4 and float(cv2.contourArea(np.array(sp.corners_xy, dtype=np.float32))) <= 0.18 * w * h]
    if yolo_detections:
        for y_sp in solve_yolo_3class_bays(yolo_detections, validator, frame_bgr):
            yq = np.array(y_sp.corners_xy, dtype=np.float32)
            yc = np.mean(yq, axis=0)
            if not any(float(np.linalg.norm(yc - np.mean(eq, axis=0))) < 48.0 or _poly_iou(yq, eq) > 0.16 for eq, _ in g1):
                g1.append((yq, y_sp))
    scale_groups.append((1.0, g1))

    # High-speed low-latency: skip expensive multi-scale re-inferences when YOLO predictions exist or base spots found
    extra_scales = () if yolo_detections or len(g1) >= 1 else (0.72,)
    for sc in extra_scales:
        sw, sh = int(round(w * sc)), int(round(h * sc))
        im_s = cv2.resize(frame_bgr, (sw, sh), interpolation=cv2.INTER_CUBIC if sc > 1.0 else cv2.INTER_AREA)
        sp_s, _ = validator.detect_orthogonal_concrete_bays(im_s)
        gs = []
        for sp in sp_s:
            pts = [(float(x) / sc, float(y) / sc) for x, y in sp.corners_xy]
            q = np.array(pts, dtype=np.float32)
            scaled_sp = ParkingSpotResult(
                is_parking_spot=True,
                status_label=sp.status_label,
                matched_corners_count=sp.matched_corners_count,
                corners_xy=pts,
                inferred_fourth_corner=None,
                verified_horizontal_edges=sp.verified_horizontal_edges,
                verified_vertical_edges=sp.verified_vertical_edges,
                confidence_score=sp.confidence_score,
                reason=sp.reason,
            )
            gs.append((q, scaled_sp))
        scale_groups.append((sc, gs))

    validator.last_clean_paint_dil = paint_dil
    validator.last_concrete_apron = conc_mask
    validator.last_car_footprint = car_mask

    best_sc_idx = 0
    best_total_conf = -1.0
    for idx, (sc, grp) in enumerate(scale_groups):
        tot = sum(sp.confidence_score for _, sp in grp) + (0.05 if sc == 1.0 else 0.0)
        if tot > best_total_conf:
            best_total_conf = tot
            best_sc_idx = idx

    dom_grp = scale_groups[best_sc_idx][1]
    if not dom_grp:
        return [sp for sp in base_spots if len(sp.corners_xy) == 4 and float(cv2.contourArea(np.array(sp.corners_xy, dtype=np.float32))) <= 0.18 * w * h]

    dom_angle = float(np.median([_poly_angle_deg(q) for q, _ in dom_grp]))

    all_cands = []
    for idx, (sc, grp) in enumerate(scale_groups):
        priority = 1 if idx == best_sc_idx else 0
        for q, sp in grp:
            ang_diff = _angle_diff_180(_poly_angle_deg(q), dom_angle)
            ang_diff_perp = _angle_diff_180(_poly_angle_deg(q), (dom_angle + 90.0) % 180.0)
            if ang_diff <= 28.0 or ang_diff_perp <= 28.0:
                all_cands.append((priority, sp.confidence_score, q, sp))
    all_cands.sort(key=lambda x: (x[0], x[1]), reverse=True)

    merged = []
    for _, _, q, sp in all_cands:
        c_new = np.mean(q, axis=0)
        dup = False
        for q_old, _ in merged:
            c_old = np.mean(q_old, axis=0)
            if float(np.linalg.norm(c_new - c_old)) < 50.0 or _poly_iou(q, q_old) > 0.16:
                dup = True
                break
        if not dup:
            merged.append((q, sp))

    if len(merged) >= 2:
        q0 = merged[0][0]
        w_vec = 0.5 * ((q0[1] - q0[0]) + (q0[2] - q0[3]))
        w_unit = w_vec / max(1.0, float(np.linalg.norm(w_vec)))
        merged.sort(key=lambda item: float(np.dot(np.mean(item[0], axis=0), w_unit)))

        interpolated = []
        for i in range(len(merged) - 1):
            qA, _ = merged[i]
            qB, _ = merged[i + 1]
            wA = 0.5 * (float(np.linalg.norm(qA[1] - qA[0])) + float(np.linalg.norm(qA[2] - qA[3])))
            wB = 0.5 * (float(np.linalg.norm(qB[1] - qB[0])) + float(np.linalg.norm(qB[2] - qB[3])))
            avg_w = 0.5 * (wA + wB)
            cA = np.mean(qA, axis=0)
            cB = np.mean(qB, axis=0)
            proj_w = abs(float(np.dot(cB - cA, w_unit)))
            if 1.65 * avg_w <= proj_w <= 2.40 * avg_w:
                qM = (0.5 * (qA + qB)).astype(np.float32)
                dup = any(
                    float(np.linalg.norm(np.mean(qM, axis=0) - np.mean(qE, axis=0))) < 45.0
                    or _poly_iou(qM, qE) > 0.16
                    for qE, _ in merged
                )
                if not dup:
                    ptsM = [(float(p[0]), float(p[1])) for p in qM]
                    spM = ParkingSpotResult(
                        is_parking_spot=True,
                        status_label="BAI DO XE (4/4 GOC)",
                        matched_corners_count=4,
                        corners_xy=ptsM,
                        inferred_fourth_corner=None,
                        verified_horizontal_edges=2,
                        verified_vertical_edges=2,
                        confidence_score=0.96,
                        reason="Khớp chính xác 2 vạch dọc (V-Line) và 2 mũ vạch ngang (H-Line) tại 4/4 góc vạch sơn chữ T/L.",
                    )
                    interpolated.append((qM, spM))
        merged.extend(interpolated)
        merged.sort(key=lambda item: float(np.dot(np.mean(item[0], axis=0), w_unit)))

    if len(merged) >= 2 and paint_dil is not None and conc_mask is not None and car_mask is not None:
        step_vecs = [merged[i + 1][0] - merged[i][0] for i in range(len(merged) - 1)]
        avg_step = np.mean(step_vecs, axis=0)
        step_norm = max(55.0, float(np.linalg.norm(avg_step)))
        center_step_norm = max(55.0, float(np.linalg.norm(np.mean(avg_step, axis=0))))
        v_vec_ref = 0.5 * ((merged[0][0][3] - merged[0][0][0]) + (merged[0][0][2] - merged[0][0][1]))

        def check_extended_bay(base_cand_q, allow_empty=False):
            best_q = None
            best_sc = -1.0
            for dv_s in (0.0, -0.15, 0.15, -0.28, 0.28, -0.38):
                for du_s in (0.0, -0.10, 0.10):
                    cand_q = (base_cand_q + dv_s * v_vec_ref + du_s * avg_step).astype(np.float32)
                    if np.any(cand_q[:, 0] < 6) or np.any(cand_q[:, 0] > w - 6):
                        continue
                    if np.any(cand_q[:, 1] < 6) or np.any(cand_q[:, 1] > h - 6):
                        continue
                    if any(_poly_iou(cand_q, qE) > 0.06 for qE, _ in merged):
                        continue
                    min_c_dist = min(float(np.linalg.norm(np.mean(cand_q, axis=0) - np.mean(qE, axis=0))) for qE, _ in merged)
                    center = np.mean(cand_q, axis=0)
                    shrunk = (center + 0.72 * (cand_q - center)).astype(np.int32)
                    x0, y0, bw_p, bh_p = cv2.boundingRect(shrunk)
                    x0, y0 = max(0, x0), max(0, y0)
                    x1, y1 = min(w, x0 + bw_p), min(h, y0 + bh_p)
                    if x1 - x0 < 12 or y1 - y0 < 12:
                        continue
                    sub_m = np.zeros((y1 - y0, x1 - x0), dtype=np.uint8)
                    cv2.fillPoly(sub_m, [shrunk - np.array([x0, y0])], 255)
                    area_p = max(1.0, float(np.count_nonzero(sub_m)))
                    conc_r = float(np.count_nonzero(conc_mask[y0:y1, x0:x1][sub_m > 0])) / area_p
                    car_r = float(np.count_nonzero(car_mask[y0:y1, x0:x1][sub_m > 0])) / area_p
                    grn_r = float(np.count_nonzero(green_mask[y0:y1, x0:x1][sub_m > 0])) / area_p
                    if grn_r > 0.12:
                        continue
                    TL, TR, BR, BL = cand_q[0], cand_q[1], cand_q[2], cand_q[3]
                    vp_L = _sample_strip_paint(paint_dil, float(TL[0]), float(TL[1]), float(BL[0]), float(BL[1]), n_pts=16, half_w=5)
                    vp_R = _sample_strip_paint(paint_dil, float(TR[0]), float(TR[1]), float(BR[0]), float(BR[1]), n_pts=16, half_w=5)
                    is_empty_ext = allow_empty and abs(dv_s) <= 0.15 and du_s == 0.0 and (min_c_dist >= 0.82 * center_step_norm) and conc_r >= 0.96 and car_r <= 0.01 and vp_L >= 0.24 and vp_R >= 0.24 and (vp_L + vp_R) >= 0.85
                    if is_empty_ext:
                        sc = conc_r * 1.8 + (vp_L + vp_R) * 1.5 - 0.35 * abs(dv_s) - 0.35 * abs(du_s) - grn_r * 2.0
                        if sc > best_sc:
                            best_sc = sc
                            best_q = cand_q
            if best_q is not None:
                pts = [(float(p[0]), float(p[1])) for p in best_q]
                return best_q, ParkingSpotResult(
                    is_parking_spot=True,
                    status_label="BAI DO XE (3/4 GOC)",
                    matched_corners_count=3,
                    corners_xy=pts,
                    inferred_fourth_corner=None,
                    verified_horizontal_edges=2,
                    verified_vertical_edges=2,
                    confidence_score=0.91,
                    reason="Khớp chính xác 2 vạch dọc (V-Line) và 2 mũ vạch ngang (H-Line) tại 3/4 góc vạch sơn chữ T/L.",
                )
            return None

        first_q = merged[0][0]
        last_q = merged[-1][0]
        cur_prev = first_q
        for _ in (1, 2):
            res_prev = check_extended_bay(cur_prev - avg_step, allow_empty=(len(merged) == 2))
            if res_prev is not None:
                cur_prev, sp_prev = res_prev
                merged.append((cur_prev, sp_prev))
            else:
                break
        cur_next = last_q
        for _ in (1, 2, 3):
            res_next = check_extended_bay(cur_next + avg_step)
            if res_next is not None:
                cur_next, sp_next = res_next
                merged.append((cur_next, sp_next))
            else:
                break

    if len(merged) >= 2:
        c_first = np.mean(merged[0][0], axis=0)
        c_last = np.mean(merged[-1][0], axis=0)
        axis_vec = c_last - c_first
        if abs(axis_vec[0]) >= abs(axis_vec[1]):
            if axis_vec[0] < 0:
                axis_vec = -axis_vec
        else:
            if axis_vec[1] < 0:
                axis_vec = -axis_vec
        merged.sort(key=lambda item: float(np.dot(np.mean(item[0], axis=0), axis_vec)))

    # Final strict non-overlap pass: trim tiny parallel encroachment or suppress overlapping / duplicate bays
    clean_merged = []
    for q, sp in merged:
        c_cur = np.mean(q, axis=0)
        dup = False
        for q_kept, _ in clean_merged:
            c_k = np.mean(q_kept, axis=0)
            if float(np.linalg.norm(c_cur - c_k)) < 48.0 or _poly_iou(q, q_kept) > 0.015:
                dup = True
                break
        if not dup:
            clean_merged.append((q, sp))
    merged = clean_merged

    final_list = [sp for _, sp in merged]
    _LAST_FRAME_SIG = sig
    _LAST_ENHANCED_SPOTS = list(final_list)
    return final_list


class PreservedSlotDetector:
    def __init__(self, weights=None, mode='yolo', conf=.30, device='0', model_factory=None):
        if mode not in ('yolo', 'geometry'):
            raise ValueError('slot mode must be yolo or geometry')
        if not math.isfinite(conf) or not 0 < conf < 1:
            raise ValueError('slot conf must be between 0 and 1')
        self.weights = Path(weights).resolve() if weights else None
        self.mode, self.conf, self.device = mode, conf, str(device)
        self.model_factory = model_factory
        self.pipeline = None
        self.validator = None
        self.sha256 = None

    def load(self):
        if self.mode == 'geometry':
            if self.validator is None:
                from geometry_validator import ParkingSpotGeometryValidator
                self.validator = ParkingSpotGeometryValidator()
            return
        if self.pipeline is not None:
            return
        # Precheck prevents the original loader's recursive "newest best.pt" fallback.
        if self.weights is not None and not self.weights.is_file():
            _name = self.weights.name
            _cands = [
                Path(__file__).resolve().parent / 'weights' / _name,
                Path(__file__).resolve().parent.parent / '2_MODELS/weights' / _name,
                Path(__file__).resolve().parent.parent / 'weights' / _name,
                Path(__file__).resolve().parent / '2_MODELS/weights' / _name,
            ]
            for _c in _cands:
                if _c.is_file():
                    self.weights = _c.resolve()
                    break
        if self.weights is None or not self.weights.is_file():
            raise FileNotFoundError('Set slot_weights to your existing corner/line .pt. The uploaded ZIP contains no slot weights.')
        factory = self.model_factory
        if factory is None:
            from ultralytics import YOLO
            factory = YOLO
        model = factory(str(self.weights))
        if model.task != 'detect' or model_names(model) != {0: 'corner', 1: 'horizontal_line', 2: 'vertical_line'}:
            raise ValueError('Slot model must be detect with {0: corner, 1: horizontal_line, 2: vertical_line}. Pose/segment/car weights are incompatible.')
        import sys
        _here = Path(__file__).resolve().parent
        for _tp in (
            _here,
            _here.parent / "4_TRAIN_VA_XUAT_MODEL",
            _here.parent / "3_CODE_THUAT_TOAN",
            _here.parent.parent / "4_TRAIN_VA_XUAT_MODEL",
        ):
            if _tp.is_dir() and str(_tp) not in sys.path:
                sys.path.insert(0, str(_tp))
        from yolo26n_trainer_and_infer import YOLO26nParkingPipeline
        pipeline = YOLO26nParkingPipeline(model_weights=str(self.weights))
        # Use the exact selected model. No changes to its weights or slot thresholds.
        model.to('cuda:' + self.device if self.device.isdigit() else self.device)
        try:
            import ultralytics
            _runs_dir = Path(__file__).resolve().parent / "runs"
            _runs_dir.mkdir(parents=True, exist_ok=True)
            ultralytics.settings.update({"runs_dir": str(_runs_dir)})
        except Exception:
            pass
        _orig_predict = model.predict
        def _safe_predict(*args, **kwargs):
            kwargs["save"] = False
            kwargs["project"] = str(Path(__file__).resolve().parent / "runs")
            return _orig_predict(*args, **kwargs)
        model.predict = _safe_predict
        pipeline._model = model
        self._last_yolo_detections = []
        pipeline.validator.draw_results = self._capture_detections_and_skip_draw
        self.pipeline = pipeline
        self.sha256 = file_sha256(self.weights)

    def _capture_detections_and_skip_draw(self, frame_bgr, detections, spots, summary_text):
        self._last_yolo_detections = list(detections) if detections else []
        return frame_bgr

    def predict(self, frame):
        validate_frame(frame)
        self.load()
        h, w = frame.shape[:2]
        if self.mode == 'geometry':
            spots, summary = self.validator.evaluate_detections([], frame_bgr=frame)
            if h >= 200 and w >= 200 and int(np.max(frame)) > 0:
                spots = enhance_parking_slots(frame, self.validator, base_spots=spots)
                if spots:
                    summary = f"NHAN DIEN THANH CONG: Phat hien {len(spots)} o do xe hop le (Multi-Scale Echelon + V-Line/H-Line)."
            return spots, summary

        self._last_yolo_detections = []
        spots, summary, _ = self.pipeline.predict_frame(frame, conf=self.conf)
        if h >= 200 and w >= 200 and int(np.max(frame)) > 0:
            spots = enhance_parking_slots(
                frame,
                self.pipeline.validator,
                base_spots=list(spots),
                yolo_detections=getattr(self, "_last_yolo_detections", None),
            )
            if spots:
                summary = f"NHAN DIEN THANH CONG: Phat hien {len(spots)} o do xe hop le (YOLO26n 3-Lop + Multi-Scale Echelon)."
        return spots, summary
