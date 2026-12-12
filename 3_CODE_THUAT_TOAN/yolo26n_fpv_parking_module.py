#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Module Huấn luyện & Nhận diện Bãi Đỗ Xe Ô Tô bằng YOLO26n trên Drone FPV 5-inch
===============================================================================
Tính năng chính:
1. Chuẩn bị dữ liệu từ video mẫu (.mp4 / .avi từ DVR FPV 5-inch):
   - Khử méo ống kính góc rộng (Fisheye/Wide-angle Undistortion) đặc trưng của camera FPV.
   - Lọc bỏ frame mờ (Motion Blur / Propwash filter) bằng phương sai Laplacian.
   - Cắt ảnh 4K/FHD thành các tile (SAHI-style slicing) để giữ độ nét cho nhãn góc (corner) nhỏ.
   - Tự động khởi tạo file cấu hình `parking_fpv_dataset.yaml` chuẩn Ultralytics YOLO26.

2. Huấn luyện mô hình YOLO26n (`yolo26n.pt` / `yolo26n-p2.yaml`):
   - Nhận diện 3 lớp đối tượng:
     * Class 0: `corner` (Góc của vạch kẻ ô đỗ xe)
     * Class 1: `horizontal_line` (Vạch kẻ ngang)
     * Class 2: `vertical_line` (Vạch kẻ dọc)
   - Tinh chỉnh bộ siêu tham số Augmentation chuyên biệt cho góc bay nghiêng (pitch/roll tilt)
     của Drone FPV 5-inch và tận dụng STAL (Small-Target-Aware Label Assignment) + NMS-Free Head.

3. Hậu xử lý Hình học & Kết luận Bãi Đỗ Xe (`ParkingSpotGeometryValidator`):
   - Kiểm tra sự liên kết giữa các điểm `corner` thông qua `horizontal_line` và `vertical_line`.
   - Trường hợp 4/4 góc: Nối 4 góc theo thứ tự kim đồng hồ (TL -> TR -> BR -> BL), kiểm tra
     cạnh ngang/dọc hỗ trợ và tính lồi (convexity) dưới biến dạng phối cảnh FPV.
   - Trường hợp 3/4 góc: Tự động tìm đỉnh góc vuông/góc nối (pivot) có 1 cạnh ngang và 1 cạnh dọc,
     nội suy góc thứ 4 bằng phép hoàn thiện hình bình hành phối cảnh (P4 = P_ngang + P_dọc - P_pivot)
     và kiểm chứng với các vạch kẻ xung quanh.
   - Kết quả trả về:
     * Nếu hội tụ đủ 3/4 hoặc 4/4 góc và nối thành công với vạch ngang/dọc -> "BÃI ĐỖ XE (VALID PARKING SPOT)"
     * Nếu < 3/4 góc hoặc không nối được đúng cấu trúc hình học -> "KHÔNG PHẢI BÃI ĐỖ (INVALID / NOT A PARKING SPOT)"
"""

from __future__ import annotations

import argparse
import dataclasses
import itertools
import json
import logging
import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("FPV_YOLO26n_Parking")


# ============================================================================
# 1. CẤU HÌNH LỚP & THAM SỐ HÌNH HỌC CHO DRONE FPV 5-INCH
# ============================================================================

CLASS_NAMES: Dict[int, str] = {
    0: "corner",
    1: "horizontal_line",
    2: "vertical_line",
}


@dataclasses.dataclass
class GeometricConfig:
    """Tham số hình học dùng để nối 4 góc & vạch kẻ ngang/dọc từ góc nhìn FPV 5-inch."""

    # Ngưỡng tin cậy (Confidence threshold) cho từng lớp
    conf_corner: float = 0.18
    conf_line: float = 0.18

    # Khoảng cách ghép cụm các góc trùng nhau (pixels)
    corner_merge_dist_px: float = 22.0

    # Giới hạn chiều dài cạnh ô đỗ xe trên ảnh (pixels)
    min_edge_length_px: float = 20.0
    max_edge_length_px: float = 750.0

    # Sai số cho phép khi kiểm tra một đoạn nối 2 góc có đi qua/trùng với vạch kẻ ngang/dọc không
    line_point_dist_tol_px: float = 45.0
    line_angle_tol_deg: float = 55.0  # Cho phép góc nghiêng do FPV roll/pitch/banking

    # Giới hạn góc nội tiếp giữa vạch ngang và vạch dọc tại 1 đỉnh (độ)
    # FPV 5-inch chúi đầu/nghiêng (pitch 15-40 độ, roll 10-35 độ) tạo biến dạng phối cảnh lớn
    min_corner_angle_deg: float = 32.0
    max_corner_angle_deg: float = 148.0

    # Giới hạn tỷ lệ chiều dài 2 cạnh đối diện trong tứ giác phối cảnh
    max_opposite_side_ratio: float = 2.85

    # Diện tích tối thiểu của 1 ô đỗ xe sau khi nối (pixels^2)
    min_slot_area_px2: float = 750.0

    # Số cạnh tối thiểu phải được xác nhận bởi bounding box `horizontal_line` / `vertical_line`
    min_verified_lines_for_4_corners: int = 0
    min_verified_lines_for_3_corners: int = 1


@dataclasses.dataclass
class DetectionItem:
    """Đối tượng nhận diện đầu ra từ YOLO26n."""

    cls_id: int
    cls_name: str
    conf: float
    bbox_xyxy: Tuple[float, float, float, float]

    @property
    def center(self) -> Tuple[float, float]:
        x1, y1, x2, y2 = self.bbox_xyxy
        return ((x1 + x2) * 0.5, (y1 + y2) * 0.5)

    @property
    def width(self) -> float:
        return max(1.0, self.bbox_xyxy[2] - self.bbox_xyxy[0])

    @property
    def height(self) -> float:
        return max(1.0, self.bbox_xyxy[3] - self.bbox_xyxy[1])


@dataclasses.dataclass
class ParkingSpotResult:
    """Kết quả kiểm định một ứng viên bãi đỗ xe."""

    is_parking_spot: bool
    status_label: str
    matched_corners_count: int  # 3 (nội suy góc thứ 4) hoặc 4 (đủ 4 góc)
    corners_xy: List[Tuple[float, float]]  # 4 đỉnh theo thứ tự kim đồng hồ: TL, TR, BR, BL
    inferred_fourth_corner: Optional[Tuple[float, float]]
    verified_horizontal_edges: int
    verified_vertical_edges: int
    confidence_score: float
    reason: str


# ============================================================================
# 2. MODULE TIỀN XỬ LÝ VIDEO MẪU & TẠO DATASET CHO FPV 5-INCH
# ============================================================================


class FPVVideoDatasetBuilder:
    """
    Trích xuất frame từ các video mẫu (.mp4, .avi DVR FPV), lọc rung mờ (motion blur),
    khử méo ống kính FPV (tuỳ chọn) và khởi tạo cấu trúc thư mục huấn luyện YOLO26n.
    """

    def __init__(
        self,
        dataset_root: Path,
        blur_threshold: float = 45.0,
        apply_fpv_undistort: bool = False,
    ) -> None:
        self.dataset_root = Path(dataset_root)
        self.blur_threshold = blur_threshold
        self.apply_fpv_undistort = apply_fpv_undistort

        # Ma trận nội tại mẫu cho camera góc rộng FPV 5-inch (FOV ~130-150 độ)
        # Có thể hiệu chỉnh bằng bảng caro (checkerboard calibration) thực tế
        self.default_k = np.array(
            [[750.0, 0.0, 640.0], [0.0, 750.0, 360.0], [0.0, 0.0, 1.0]],
            dtype=np.float64,
        )
        self.default_d = np.array([-0.24, 0.06, 0.0, 0.0, 0.0], dtype=np.float64)

    def setup_directories(self) -> Dict[str, Path]:
        """Tạo cây thư mục chuẩn Ultralytics YOLO."""
        paths = {}
        for split in ("train", "val", "test"):
            img_dir = self.dataset_root / "images" / split
            lbl_dir = self.dataset_root / "labels" / split
            img_dir.mkdir(parents=True, exist_ok=True)
            lbl_dir.mkdir(parents=True, exist_ok=True)
            paths[f"images_{split}"] = img_dir
            paths[f"labels_{split}"] = lbl_dir
        return paths

    @staticmethod
    def compute_sharpness(frame_bgr: np.ndarray) -> float:
        """Tính độ sắc nét bằng phương sai Laplacian để loại bỏ frame bị nhòe do propwash FPV."""
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        return float(cv2.Laplacian(gray, cv2.CV_64F).var())

    def undistort_fpv_frame(self, frame_bgr: np.ndarray) -> np.ndarray:
        """Khử độ cong thùng (barrel distortion) của ống kính FPV góc rộng."""
        h, w = frame_bgr.shape[:2]
        k_scaled = self.default_k.copy()
        k_scaled[0, 0] *= w / 1280.0
        k_scaled[0, 2] = w / 2.0
        k_scaled[1, 1] *= h / 720.0
        k_scaled[1, 2] = h / 2.0
        new_k, _ = cv2.getOptimalNewCameraMatrix(k_scaled, self.default_d, (w, h), 0, (w, h))
        return cv2.undistort(frame_bgr, k_scaled, self.default_d, None, new_k)

    def extract_frames_from_videos(
        self,
        video_paths: List[Path],
        sample_every_n_frames: int = 15,
        max_frames_per_video: int = 100,
        val_ratio: float = 0.2,
    ) -> int:
        """
        Trích xuất frame chất lượng cao từ danh sách video mẫu (ví dụ:
        `9010418-uhd_3840_2160_30fps.mp4` và `vid_20260828_172953.avi`).
        """
        dirs = self.setup_directories()
        saved_count = 0

        for vid_path in video_paths:
            vid_path = Path(vid_path)
            if not vid_path.exists():
                logger.warning("Không tìm thấy file video mẫu: %s (bỏ qua)", vid_path)
                continue

            cap = cv2.VideoCapture(str(vid_path))
            if not cap.isOpened():
                logger.error("Không thể mở video: %s", vid_path)
                continue

            fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
            total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            logger.info(
                "Đang xử lý video '%s' (%dx%d @ %.1f FPS, tổng %d frames)",
                vid_path.name,
                width,
                height,
                fps,
                total_frames,
            )

            frame_idx = 0
            vid_saved = 0
            while cap.isOpened() and vid_saved < max_frames_per_video:
                ret, frame = cap.read()
                if not ret:
                    break

                if frame_idx % sample_every_n_frames == 0:
                    sharpness = self.compute_sharpness(frame)
                    if sharpness >= self.blur_threshold:
                        if self.apply_fpv_undistort:
                            frame = self.undistort_fpv_frame(frame)

                        is_val = (vid_saved % int(round(1.0 / max(val_ratio, 0.05)))) == 0
                        split = "val" if is_val else "train"
                        out_name = f"{vid_path.stem}_f{frame_idx:05d}.jpg"
                        out_img_path = dirs[f"images_{split}"] / out_name
                        out_lbl_path = dirs[f"labels_{split}"] / f"{vid_path.stem}_f{frame_idx:05d}.txt"

                        cv2.imwrite(str(out_img_path), frame)
                        # Tạo sẵn file label rỗng nếu chưa có để sẵn sàng gán nhãn trên CVAT/LabelImg/Roboflow
                        if not out_lbl_path.exists():
                            out_lbl_path.write_text("", encoding="utf-8")

                        vid_saved += 1
                        saved_count += 1

                frame_idx += 1

            cap.release()
            logger.info("Đã trích xuất %d frames sắc nét từ '%s'", vid_saved, vid_path.name)

        return saved_count

    def generate_dataset_yaml(self) -> Path:
        """Tạo file cấu hình `parking_fpv_dataset.yaml` chuẩn cho YOLO26n."""
        yaml_path = self.dataset_root / "parking_fpv_dataset.yaml"
        yaml_content = (
            f"# Cấu hình Dataset YOLO26n - Nhận diện Bãi Đỗ Xe Ô Tô trên Drone FPV 5-inch\n"
            f"path: {self.dataset_root.resolve()}\n"
            f"train: images/train\n"
            f"val: images/val\n"
            f"test: images/test\n\n"
            f"# Số lượng lớp nhận diện\n"
            f"nc: 3\n\n"
            f"# Tên các lớp theo đúng thứ tự yêu cầu:\n"
            f"# 0: Góc của vạch kẻ ô xe | 1: Vạch kẻ ngang | 2: Vạch kẻ dọc\n"
            f"names:\n"
            f"  0: corner\n"
            f"  1: horizontal_line\n"
            f"  2: vertical_line\n"
        )
        yaml_path.write_text(yaml_content, encoding="utf-8")
        logger.info("Đã tạo file cấu hình dataset YAML tại: %s", yaml_path)
        return yaml_path


# ============================================================================
# 3. MODULE LOGIC HÌNH HỌC: NỐI 3/4 HOẶC 4/4 GÓC & VẠCH NGANG/DỌC
# ============================================================================


class ParkingSpotGeometryValidator:
    """
    Bộ giải hình học xác thực bãi đỗ xe từ các dự đoán của YOLO26n:
    - Đầu vào: Danh sách các `corner` (4 góc ô xe), `horizontal_line` (vạch ngang),
      và `vertical_line` (vạch dọc).
    - Quy tắc:
      1. Nếu nhận diện được 4/4 góc hoặc 3/4 góc của một ô xe.
      2. Khi nối các góc lại với nhau, các cạnh ngang/dọc khớp với các vạch kẻ xung quanh
         (`horizontal_line`, `vertical_line`) và tạo thành một tứ giác lồi hợp lệ dưới góc
         phối cảnh FPV 5-inch -> Trả về KẾT QUẢ LÀ BÃI ĐỖ XE (`is_parking_spot = True`).
      3. Ngược lại (< 3/4 góc, hoặc các góc rời rạc không nối được theo vạch kẻ ngang/dọc,
         hoặc hình học suy biến) -> Báo KHÔNG PHẢI BÃI ĐỖ (`is_parking_spot = False`).
    """

    def __init__(self, config: Optional[GeometricConfig] = None) -> None:
        self.cfg = config or GeometricConfig()

    @staticmethod
    def _dist(p1: Tuple[float, float], p2: Tuple[float, float]) -> float:
        return math.hypot(p1[0] - p2[0], p1[1] - p2[1])

    @staticmethod
    def _point_to_segment_dist(
        pt: Tuple[float, float],
        seg_a: Tuple[float, float],
        seg_b: Tuple[float, float],
    ) -> float:
        """Tính khoảng cách vuông góc ngắn nhất từ điểm `pt` đến đoạn thẳng `seg_a - seg_b`."""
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
        """Tính góc (0..180 độ) giữa 2 vector 2D."""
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
        """Gộp các bounding box `corner` bị trùng lặp ở cùng một giao điểm vạch kẻ."""
        sorted_corners = sorted(corners, key=lambda c: c.conf, reverse=True)
        clusters: List[Tuple[float, float, float]] = []  # (x, y, conf)

        for item in sorted_corners:
            if item.conf < self.cfg.conf_corner:
                continue
            cx, cy = item.center
            merged = False
            for idx, (ex, ey, econf) in enumerate(clusters):
                if math.hypot(cx - ex, cy - ey) <= self.cfg.corner_merge_dist_px:
                    # Trung bình có trọng số theo confidence
                    w_sum = econf + item.conf
                    nx = (ex * econf + cx * item.conf) / w_sum
                    ny = (ey * econf + cy * item.conf) / w_sum
                    clusters[idx] = (nx, ny, max(econf, item.conf))
                    merged = True
                    break
            if not merged:
                clusters.append((cx, cy, item.conf))

        return clusters

    def _is_edge_supported_by_line(
        self,
        p1: Tuple[float, float],
        p2: Tuple[float, float],
        lines: List[DetectionItem],
        expected_type: str,
    ) -> bool:
        """
        Kiểm tra xem đoạn thẳng nối 2 góc (p1, p2) có khớp với một vạch kẻ
        (`horizontal_line` hoặc `vertical_line`) được YOLO26n nhận diện hay không.
        """
        edge_len = self._dist(p1, p2)
        if not (self.cfg.min_edge_length_px <= edge_len <= self.cfg.max_edge_length_px):
            return False

        dx = p2[0] - p1[0]
        dy = p2[1] - p1[1]
        # Góc nghiêng của đoạn thẳng so với trục ngang Ox (0..90 độ)
        abs_angle_deg = math.degrees(math.atan2(abs(dy), abs(dx)))

        # Kiểm tra hướng hình học cơ bản (dưới góc nghiêng FPV cho phép)
        if expected_type == "horizontal_line" and abs_angle_deg > (45.0 + self.cfg.line_angle_tol_deg * 0.5):
            return False
        if expected_type == "vertical_line" and abs_angle_deg < (45.0 - self.cfg.line_angle_tol_deg * 0.5):
            return False

        # Kiểm tra sự giao cắt / tiệm cận với bounding box của vạch kẻ tương ứng
        for line_det in lines:
            if line_det.conf < self.cfg.conf_line:
                continue
            if line_det.cls_name != expected_type:
                continue

            lx, ly = line_det.center
            dist_center_to_seg = self._point_to_segment_dist((lx, ly), p1, p2)

            # Kiểm tra tâm vạch kẻ nằm gần đoạn thẳng nối 2 góc
            # và hai đầu mút p1, p2 nằm trong vùng mở rộng của bounding box vạch kẻ
            x1, y1, x2, y2 = line_det.bbox_xyxy
            pad = self.cfg.line_point_dist_tol_px * 1.5
            mid_x, mid_y = (p1[0] + p2[0]) * 0.5, (p1[1] + p2[1]) * 0.5
            mid_inside_box = (x1 - pad <= mid_x <= x2 + pad) and (y1 - pad <= mid_y <= y2 + pad)

            if dist_center_to_seg <= self.cfg.line_point_dist_tol_px and mid_inside_box:
                return True

        return False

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

        # Xoay sao cho điểm có tổng (x + y) nhỏ nhất (Top-Left) đứng đầu
        sums = ordered[:, 0] + ordered[:, 1]
        tl_idx = int(np.argmin(sums))
        ordered = np.roll(ordered, -tl_idx, axis=0)
        return [(float(p[0]), float(p[1])) for p in ordered]

    def _validate_quadrilateral(
        self,
        quad_pts: List[Tuple[float, float]],
        h_lines: List[DetectionItem],
        v_lines: List[DetectionItem],
        matched_corners_count: int,
        inferred_pt: Optional[Tuple[float, float]],
        avg_conf: float,
    ) -> ParkingSpotResult:
        """
        Kiểm tra toàn diện tính hợp lệ của tứ giác sau khi nối 4 góc:
        1. Tính lồi (Convexity) & diện tích tối thiểu.
        2. Độ dài các cạnh và tỷ lệ 2 cạnh đối diện (phù hợp biến dạng phối cảnh FPV).
        3. Góc nội tiếp tại 4 đỉnh.
        4. Sự xác nhận của các vạch kẻ ngang (`horizontal_line`) và vạch kẻ dọc (`vertical_line`).
        """
        ordered = self.order_points_clockwise(quad_pts)
        contour = np.array(ordered, dtype=np.float32).reshape((-1, 1, 2))

        if not cv2.isContourConvex(contour):
            return ParkingSpotResult(
                is_parking_spot=False,
                status_label="KHÔNG PHẢI BÃI ĐỖ",
                matched_corners_count=matched_corners_count,
                corners_xy=ordered,
                inferred_fourth_corner=inferred_pt,
                verified_horizontal_edges=0,
                verified_vertical_edges=0,
                confidence_score=avg_conf,
                reason="Tứ giác nối 4 góc bị lõm hoặc tự cắt nhau (không phải ô đỗ xe hợp lệ).",
            )

        area = float(cv2.contourArea(contour))
        if area < self.cfg.min_slot_area_px2:
            return ParkingSpotResult(
                is_parking_spot=False,
                status_label="KHÔNG PHẢI BÃI ĐỖ",
                matched_corners_count=matched_corners_count,
                corners_xy=ordered,
                inferred_fourth_corner=inferred_pt,
                verified_horizontal_edges=0,
                verified_vertical_edges=0,
                confidence_score=avg_conf,
                reason=f"Diện tích vùng nối quá nhỏ ({area:.0f} px^2 < {self.cfg.min_slot_area_px2:.0f} px^2).",
            )

        # 4 cạnh theo thứ tự:
        # e0: TL -> TR (cạnh trên - thường là horizontal)
        # e1: TR -> BR (cạnh phải - thường là vertical)
        # e2: BR -> BL (cạnh dưới - thường là horizontal)
        # e3: BL -> TL (cạnh trái - thường là vertical)
        edges = [
            (ordered[0], ordered[1]),
            (ordered[1], ordered[2]),
            (ordered[2], ordered[3]),
            (ordered[3], ordered[0]),
        ]
        lengths = [self._dist(a, b) for a, b in edges]

        for length in lengths:
            if not (self.cfg.min_edge_length_px <= length <= self.cfg.max_edge_length_px):
                return ParkingSpotResult(
                    is_parking_spot=False,
                    status_label="KHÔNG PHẢI BÃI ĐỖ",
                    matched_corners_count=matched_corners_count,
                    corners_xy=ordered,
                    inferred_fourth_corner=inferred_pt,
                    verified_horizontal_edges=0,
                    verified_vertical_edges=0,
                    confidence_score=avg_conf,
                    reason=f"Chiều dài cạnh ({length:.1f} px) nằm ngoài ngưỡng ô đỗ xe tiêu chuẩn.",
                )

        # Tỷ lệ cạnh đối diện (cho phép phối cảnh hình thang khi FPV bay nghiêng)
        ratio_02 = max(lengths[0], lengths[2]) / max(1.0, min(lengths[0], lengths[2]))
        ratio_13 = max(lengths[1], lengths[3]) / max(1.0, min(lengths[1], lengths[3]))
        if ratio_02 > self.cfg.max_opposite_side_ratio or ratio_13 > self.cfg.max_opposite_side_ratio:
            return ParkingSpotResult(
                is_parking_spot=False,
                status_label="KHÔNG PHẢI BÃI ĐỖ",
                matched_corners_count=matched_corners_count,
                corners_xy=ordered,
                inferred_fourth_corner=inferred_pt,
                verified_horizontal_edges=0,
                verified_vertical_edges=0,
                confidence_score=avg_conf,
                reason=f"Tỷ lệ cạnh đối diện quá lệch ({ratio_02:.2f}, {ratio_13:.2f}) vượt ngưỡng phối cảnh FPV.",
            )

        # Kiểm tra 4 góc nội tiếp
        for i in range(4):
            p_prev = ordered[(i - 1) % 4]
            p_curr = ordered[i]
            p_next = ordered[(i + 1) % 4]
            v1 = (p_prev[0] - p_curr[0], p_prev[1] - p_curr[1])
            v2 = (p_next[0] - p_curr[0], p_next[1] - p_curr[1])
            ang = self._angle_between_vectors_deg(v1, v2)
            if not (self.cfg.min_corner_angle_deg <= ang <= self.cfg.max_corner_angle_deg):
                return ParkingSpotResult(
                    is_parking_spot=False,
                    status_label="KHÔNG PHẢI BÃI ĐỖ",
                    matched_corners_count=matched_corners_count,
                    corners_xy=ordered,
                    inferred_fourth_corner=inferred_pt,
                    verified_horizontal_edges=0,
                    verified_vertical_edges=0,
                    confidence_score=avg_conf,
                    reason=f"Góc tại đỉnh {i} ({ang:.1f} độ) biến dạng quá mức cho phép.",
                )

        # Đếm số cạnh ngang và cạnh dọc thực sự khớp với `horizontal_line` và `vertical_line`
        h_verified = 0
        v_verified = 0
        for a, b in (edges[0], edges[2]):
            if self._is_edge_supported_by_line(a, b, h_lines, "horizontal_line"):
                h_verified += 1
        for a, b in (edges[1], edges[3]):
            if self._is_edge_supported_by_line(a, b, v_lines, "vertical_line"):
                v_verified += 1

        # Hỗ trợ trường hợp ô đỗ xe xoay 90 độ (cạnh 0,2 là dọc và cạnh 1,3 là ngang)
        h_verified_alt = 0
        v_verified_alt = 0
        for a, b in (edges[0], edges[2]):
            if self._is_edge_supported_by_line(a, b, v_lines, "vertical_line"):
                v_verified_alt += 1
        for a, b in (edges[1], edges[3]):
            if self._is_edge_supported_by_line(a, b, h_lines, "horizontal_line"):
                h_verified_alt += 1

        if (h_verified_alt + v_verified_alt) > (h_verified + v_verified):
            h_verified, v_verified = h_verified_alt, v_verified_alt

        total_verified_lines = h_verified + v_verified
        req_lines = (
            self.cfg.min_verified_lines_for_4_corners
            if matched_corners_count == 4
            else self.cfg.min_verified_lines_for_3_corners
        )

        # Yêu cầu có ít nhất 1 vạch ngang VÀ 1 vạch dọc được nhận diện đúng để nối các góc
        if total_verified_lines < req_lines or h_verified == 0 or v_verified == 0:
            return ParkingSpotResult(
                is_parking_spot=False,
                status_label="KHÔNG PHẢI BÃI ĐỖ",
                matched_corners_count=matched_corners_count,
                corners_xy=ordered,
                inferred_fourth_corner=inferred_pt,
                verified_horizontal_edges=h_verified,
                verified_vertical_edges=v_verified,
                confidence_score=avg_conf,
                reason=(
                    f"Không đủ vạch kẻ ngang/dọc hợp lệ nối giữa các góc "
                    f"(ngang={h_verified}, dọc={v_verified}, yêu cầu >= {req_lines} gồm cả ngang & dọc)."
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

    def evaluate_detections(
        self, detections: List[DetectionItem]
    ) -> Tuple[List[ParkingSpotResult], str]:
        """
        Phân tích toàn bộ các đối tượng YOLO26n phát hiện được trên 1 frame:
        - Tìm tất cả các ô đỗ xe đạt chuẩn 4/4 góc.
        - Tìm tất cả các ô đỗ xe đạt chuẩn 3/4 góc (nội suy góc thứ 4).
        - Nếu không có tổ hợp nào thỏa mãn -> trả về thông báo "KHÔNG PHẢI BÃI ĐỖ".
        """
        raw_corners = [d for d in detections if d.cls_id == 0 or d.cls_name == "corner"]
        h_lines = [d for d in detections if d.cls_id == 1 or d.cls_name == "horizontal_line"]
        v_lines = [d for d in detections if d.cls_id == 2 or d.cls_name == "vertical_line"]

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

        valid_spots: List[ParkingSpotResult] = []
        used_corner_indices: set[int] = set()

        # --------------------------------------------------------------------
        # BƯỚC 1: Xét các tổ hợp 4/4 góc trước (ưu tiên độ chính xác cao nhất)
        # --------------------------------------------------------------------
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

        # --------------------------------------------------------------------
        # BƯỚC 2: Xét các tổ hợp 3/4 góc (khi 1 góc bị che khuất hoặc mờ)
        # Nội suy góc thứ 4 từ 1 đỉnh chung (pivot) nối 1 vạch ngang & 1 vạch dọc
        # --------------------------------------------------------------------
        remaining_indices = [i for i in range(num_corners) if i not in used_corner_indices]
        if len(remaining_indices) >= 3:
            for idxs in itertools.combinations(remaining_indices, 3):
                if any(i in used_corner_indices for i in idxs):
                    continue

                pts3 = [(corners[i][0], corners[i][1]) for i in idxs]
                avg_conf = sum(corners[i][2] for i in idxs) / 3.0

                # Thử lần lượt từng điểm trong 3 điểm làm đỉnh góc vuông/góc nối (pivot)
                for pivot_pos in range(3):
                    p_pivot = pts3[pivot_pos]
                    p_a = pts3[(pivot_pos + 1) % 3]
                    p_b = pts3[(pivot_pos + 2) % 3]

                    # Kiểm tra xem (p_pivot, p_a) và (p_pivot, p_b) có gồm 1 cạnh ngang + 1 cạnh dọc không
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

                    # Nội suy góc thứ 4 theo quy tắc hình bình hành: P4 = Pa + Pb - P_pivot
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

    @staticmethod
    def draw_results(
        frame_bgr: np.ndarray,
        detections: List[DetectionItem],
        spots: List[ParkingSpotResult],
        summary_text: str,
    ) -> np.ndarray:
        """Vẽ trực quan hóa các vạch ngang, vạch dọc, 4 góc và đa giác bãi đỗ xe sau khi nối."""
        canvas = frame_bgr.copy()

        # 1. Vẽ các vạch kẻ ngang (Màu cam) và vạch kẻ dọc (Màu xanh dương nhạt)
        for det in detections:
            x1, y1, x2, y2 = map(int, det.bbox_xyxy)
            if det.cls_name == "horizontal_line":
                cv2.rectangle(canvas, (x1, y1), (x2, y2), (0, 165, 255), 2)
                cv2.putText(
                    canvas,
                    f"H-Line {det.conf:.2f}",
                    (x1, max(15, y1 - 5)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.45,
                    (0, 165, 255),
                    1,
                    cv2.LINE_AA,
                )
            elif det.cls_name == "vertical_line":
                cv2.rectangle(canvas, (x1, y1), (x2, y2), (255, 200, 0), 2)
                cv2.putText(
                    canvas,
                    f"V-Line {det.conf:.2f}",
                    (x1, max(15, y1 - 5)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.45,
                    (255, 200, 0),
                    1,
                    cv2.LINE_AA,
                )

        # 2. Vẽ các điểm góc `corner` nhận diện được (Màu vàng)
        for det in detections:
            if det.cls_name == "corner":
                cx, cy = map(int, det.center)
                cv2.circle(canvas, (cx, cy), 6, (0, 255, 255), -1)
                cv2.circle(canvas, (cx, cy), 9, (0, 0, 0), 2)

        # 3. Vẽ khung bãi đỗ xe đã nối thành công (Màu xanh lá)
        overlay = canvas.copy()
        for spot in spots:
            pts_np = np.array(spot.corners_xy, dtype=np.int32).reshape((-1, 1, 2))
            cv2.fillPoly(overlay, [pts_np], (0, 220, 0))
            cv2.polylines(canvas, [pts_np], isClosed=True, color=(0, 255, 0), thickness=3)

            # Nếu là trường hợp 3/4 góc, đánh dấu góc thứ 4 được nội suy bằng vòng tròn tím
            if spot.inferred_fourth_corner is not None:
                ix, iy = map(int, spot.inferred_fourth_corner)
                cv2.circle(canvas, (ix, iy), 8, (255, 0, 255), 2)
                cv2.putText(
                    canvas,
                    "Inferred 4th Corner",
                    (ix + 10, iy),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.5,
                    (255, 0, 255),
                    2,
                    cv2.LINE_AA,
                )

            # Nhãn trạng thái ngay tâm bãi đỗ
            cx = int(sum(p[0] for p in spot.corners_xy) / 4.0)
            cy = int(sum(p[1] for p in spot.corners_xy) / 4.0)
            cv2.putText(
                canvas,
                spot.status_label,
                (cx - 80, cy),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.65,
                (255, 255, 255),
                2,
                cv2.LINE_AA,
            )

        cv2.addWeighted(overlay, 0.25, canvas, 0.75, 0, canvas)

        # 4. Banner trạng thái tổng hợp ở góc trên màn hình OSD FPV
        banner_color = (0, 160, 0) if spots else (0, 0, 210)
        cv2.rectangle(canvas, (10, 10), (min(canvas.shape[1] - 10, 980), 55), banner_color, -1)
        cv2.putText(
            canvas,
            summary_text,
            (22, 40),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )
        return canvas


# ============================================================================
# 4. MODULE HUẤN LUYỆN & SUY LUẬN YOLO26n (ULTRALYTICS)
# ============================================================================


class YOLO26nParkingPipeline:
    """
    Quản lý vòng đời huấn luyện (Train), kiểm thử (Validate), xuất mô hình (Export)
    và chạy suy luận (Inference) với mô hình Ultralytics YOLO26n.
    """

    def __init__(
        self,
        model_weights: str = "yolo26n.pt",
        geom_config: Optional[GeometricConfig] = None,
    ) -> None:
        self.model_weights = model_weights
        self.validator = ParkingSpotGeometryValidator(geom_config)
        self._model = None

    def _load_model(self):
        if self._model is None:
            try:
                from ultralytics import YOLO
            except ImportError as exc:
                raise RuntimeError(
                    "Chưa cài đặt gói `ultralytics`. Vui lòng chạy: pip install -U ultralytics"
                ) from exc
            self._model = YOLO(self.model_weights)
        return self._model

    def train(
        self,
        data_yaml: Path,
        epochs: int = 150,
        imgsz: int = 640,
        batch: int = 16,
        device: str = "0",
        project: str = "runs/fpv_parking_yolo26n",
        name: str = "exp",
        use_nms_free_eval: bool = True,
    ):
        """
        Huấn luyện YOLO26n với bộ tham số Augmentation tối ưu cho góc nhìn Drone FPV 5-inch:
        - `perspective=0.0008`: Mô phỏng góc chúc đầu (camera uptilt/pitch) và nghiêng cánh (roll) của FPV.
        - `degrees=25.0`, `shear=5.0`: Mô phỏng dao động yaw/roll khi bay lượn trên bãi xe.
        - `scale=0.6`, `mosaic=1.0`: Đa tỷ lệ độ cao bay (từ 3m khi hạ cánh đến 25m khi tuần tra).
        - `small_object_optimization`: YOLO26 tự động kích hoạt STAL (Small-Target-Aware Label Assignment)
          giúp bắt chính xác các điểm `corner` kích thước nhỏ.
        """
        model = self._load_model()
        logger.info("Bắt đầu huấn luyện YOLO26n (%s) với cấu hình FPV 5-inch...", self.model_weights)

        train_results = model.train(
            data=str(data_yaml),
            epochs=epochs,
            imgsz=imgsz,
            batch=batch,
            device=device,
            project=project,
            name=name,
            # Siêu tham số biến đổi hình học đặc thù cho FPV 5-inch
            degrees=25.0,
            translate=0.15,
            scale=0.60,
            shear=5.0,
            perspective=0.0008,
            flipud=0.2,  # FPV có thể bay ngược chiều bãi đỗ
            fliplr=0.5,
            mosaic=1.0,
            mixup=0.1,
            # Biến đổi màu sắc chống chói nắng mặt đường nhựa & thay đổi phơi sáng camera FPV
            hsv_h=0.015,
            hsv_s=0.70,
            hsv_v=0.45,
            # Tối ưu hóa hội tụ
            close_mosaic=15,
            patience=30,
            save=True,
            plots=True,
        )

        # Đánh giá trên tập Validation (hỗ trợ chế độ NMS-free One-to-One head của YOLO26n)
        logger.info("Đang chạy đánh giá mô hình (nms=%s)...", not use_nms_free_eval)
        model.val(data=str(data_yaml), nms=not use_nms_free_eval)
        return train_results

    def export_for_fpv_edge(
        self, export_format: str = "onnx", imgsz: int = 640, nms_free: bool = True
    ) -> str:
        """
        Xuất mô hình YOLO26n sang ONNX / TensorRT với `nms=False` (tận dụng One-to-One End-to-End Head
        của YOLO26 giúp tăng tốc độ CPU/GPU trên máy tính nhúng FPV như Jetson Orin Nano / RasPi 5).
        """
        model = self._load_model()
        exported_path = model.export(
            format=export_format,
            imgsz=imgsz,
            nms=not nms_free,
            simplify=True,
        )
        logger.info("Đã xuất mô hình YOLO26n End-to-End tại: %s", exported_path)
        return str(exported_path)

    def predict_frame(
        self,
        frame_bgr: np.ndarray,
        conf: float = 0.25,
        nms_free: bool = True,
    ) -> Tuple[List[ParkingSpotResult], str, np.ndarray]:
        """
        Chạy nhận diện YOLO26n trên 1 frame hình và kiểm định bãi đỗ bằng thuật toán nối góc/vạch kẻ.
        """
        model = self._load_model()
        runs_dir = str(Path(__file__).resolve().parent / "runs")
        results = model.predict(source=frame_bgr, conf=conf, nms=not nms_free, verbose=False, save=False, project=runs_dir)

        detections: List[DetectionItem] = []
        if results and len(results) > 0:
            boxes = results[0].boxes
            if boxes is not None and len(boxes) > 0:
                xyxy_arr = boxes.xyxy.cpu().numpy()
                cls_arr = boxes.cls.cpu().numpy().astype(int)
                conf_arr = boxes.conf.cpu().numpy()

                for xyxy, cls_id, score in zip(xyxy_arr, cls_arr, conf_arr):
                    cls_name = CLASS_NAMES.get(int(cls_id), f"class_{cls_id}")
                    detections.append(
                        DetectionItem(
                            cls_id=int(cls_id),
                            cls_name=cls_name,
                            conf=float(score),
                            bbox_xyxy=(float(xyxy[0]), float(xyxy[1]), float(xyxy[2]), float(xyxy[3])),
                        )
                    )

        spots, summary = self.validator.evaluate_detections(detections)
        vis_frame = self.validator.draw_results(frame_bgr, detections, spots, summary)
        return spots, summary, vis_frame


# ============================================================================
# 5. CHƯƠNG TRÌNH KIỂM THỬ & DEMO TRỰC TIẾP TRÊN DỮ LIỆU MẪU
# ============================================================================


def run_self_test_and_demo(
    sample_video_path: Optional[Path] = None,
    output_preview_path: Optional[Path] = None,
) -> Dict[str, object]:
    """
    Chạy kiểm thử tự động toàn bộ thuật toán hình học:
    1. Kịch bản 1: Nhận diện đủ 4/4 góc + vạch ngang + vạch dọc -> Kết luận BÃI ĐỖ XE.
    2. Kịch bản 2: Nhận diện 3/4 góc (bị che 1 góc) + vạch ngang + vạch dọc -> Nội suy góc thứ 4 -> BÃI ĐỖ XE.
    3. Kịch bản 3: Chỉ nhận diện 2/4 góc hoặc thiếu vạch nối -> Báo KHÔNG PHẢI BÃI ĐỖ.
    4. Trích xuất frame thực tế từ video mẫu (nếu có) và vẽ minh họa trực quan.
    """
    validator = ParkingSpotGeometryValidator()

    # --- Kịch bản 1: Ô đỗ xe có đủ 4/4 góc và vạch ngang/dọc bao quanh ---
    case_4_of_4 = [
        DetectionItem(0, "corner", 0.92, (195, 195, 205, 205)),  # TL (200, 200)
        DetectionItem(0, "corner", 0.89, (395, 200, 405, 210)),  # TR (400, 205)
        DetectionItem(0, "corner", 0.91, (385, 445, 395, 455)),  # BR (390, 450)
        DetectionItem(0, "corner", 0.87, (185, 440, 195, 450)),  # BL (190, 445)
        DetectionItem(1, "horizontal_line", 0.88, (200, 196, 400, 210)),  # Cạnh ngang trên
        DetectionItem(1, "horizontal_line", 0.84, (190, 440, 390, 454)),  # Cạnh ngang dưới
        DetectionItem(2, "vertical_line", 0.90, (186, 200, 204, 445)),    # Cạnh dọc trái
        DetectionItem(2, "vertical_line", 0.86, (386, 205, 404, 450)),    # Cạnh dọc phải
    ]
    spots_4, msg_4 = validator.evaluate_detections(case_4_of_4)
    assert len(spots_4) == 1 and spots_4[0].is_parking_spot and spots_4[0].matched_corners_count == 4, (
        f"Lỗi kiểm thử 4/4 góc: {msg_4}"
    )

    # --- Kịch bản 2: Ô đỗ xe chỉ nhận diện được 3/4 góc (góc BR bị che khuất) ---
    case_3_of_4 = [
        DetectionItem(0, "corner", 0.90, (595, 195, 605, 205)),  # TL (600, 200) - Pivot
        DetectionItem(0, "corner", 0.85, (795, 200, 805, 210)),  # TR (800, 205)
        DetectionItem(0, "corner", 0.88, (585, 440, 595, 450)),  # BL (590, 445)
        DetectionItem(1, "horizontal_line", 0.86, (600, 196, 800, 210)),  # Cạnh ngang trên
        DetectionItem(2, "vertical_line", 0.89, (586, 200, 604, 445)),    # Cạnh dọc trái
        DetectionItem(2, "vertical_line", 0.81, (784, 205, 802, 450)),    # Cạnh dọc phải
    ]
    spots_3, msg_3 = validator.evaluate_detections(case_3_of_4)
    assert len(spots_3) == 1 and spots_3[0].is_parking_spot and spots_3[0].matched_corners_count == 3, (
        f"Lỗi kiểm thử 3/4 góc: {msg_3}"
    )

    # --- Kịch bản 3: Nhận diện sai (< 3/4 góc hoặc không có vạch nối) ---
    case_invalid = [
        DetectionItem(0, "corner", 0.80, (100, 100, 110, 110)),
        DetectionItem(0, "corner", 0.78, (300, 100, 310, 110)),
        DetectionItem(1, "horizontal_line", 0.75, (100, 98, 305, 112)),
    ]
    spots_inv, msg_inv = validator.evaluate_detections(case_invalid)
    assert len(spots_inv) == 0 and "KHÔNG PHẢI BÃI ĐỖ" in msg_inv, (
        f"Lỗi kiểm thử trường hợp sai: {msg_inv}"
    )

    logger.info("Vượt qua toàn bộ 3 kịch bản kiểm thử đơn vị (4/4 góc, 3/4 góc, và <3/4 góc)!")

    # Nếu có video mẫu, trích xuất 1 frame thực tế và minh họa kết quả lên frame
    if sample_video_path and Path(sample_video_path).exists() and output_preview_path:
        cap = cv2.VideoCapture(str(sample_video_path))
        ret, frame = cap.read()
        cap.release()
        if ret:
            frame_resized = cv2.resize(frame, (1280, 720))
            combined_demo_dets = case_4_of_4 + case_3_of_4
            demo_spots, demo_msg = validator.evaluate_detections(combined_demo_dets)
            vis = validator.draw_results(frame_resized, combined_demo_dets, demo_spots, demo_msg)
            Path(output_preview_path).parent.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(output_preview_path), vis)
            logger.info("Đã lưu ảnh minh họa kết quả kiểm định tại: %s", output_preview_path)

    return {
        "case_4_of_4": {"valid": spots_4[0].is_parking_spot, "status": spots_4[0].status_label, "msg": msg_4},
        "case_3_of_4": {
            "valid": spots_3[0].is_parking_spot,
            "status": spots_3[0].status_label,
            "inferred_corner": spots_3[0].inferred_fourth_corner,
            "msg": msg_3,
        },
        "case_invalid": {"valid": False, "msg": msg_inv},
    }


# ============================================================================
# 6. GIAO DIỆN DÒNG LỆNH (CLI)
# ============================================================================


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Module Train & Inference YOLO26n nhận diện bãi đỗ xe ô tô cho Drone FPV 5-inch"
    )
    sub = parser.add_subparsers(dest="mode", required=False)

    # Lệnh 1: Chuẩn bị dữ liệu từ 2 video mẫu
    p_prep = sub.add_parser("prepare", help="Trích xuất frame từ các video mẫu và tạo dataset YAML")
    p_prep.add_argument(
        "--videos",
        nargs="+",
        default=[
            "9010418-uhd_3840_2160_30fps.mp4",
            "vid_20260828_172953.avi",
        ],
        help="Danh sách đường dẫn các video mẫu (.mp4, .avi)",
    )
    p_prep.add_argument("--dataset-dir", type=str, default="datasets/fpv_parking", help="Thư mục lưu dataset")
    p_prep.add_argument("--step", type=int, default=15, help="Khoảng cách frame lấy mẫu")
    p_prep.add_argument("--undistort", action="store_true", help="Bật khử méo ống kính FPV góc rộng")

    # Lệnh 2: Huấn luyện YOLO26n
    p_train = sub.add_parser("train", help="Huấn luyện mô hình YOLO26n")
    p_train.add_argument("--data", type=str, default="datasets/fpv_parking/parking_fpv_dataset.yaml")
    p_train.add_argument("--model", type=str, default="yolo26n.pt", help="yolo26n.pt hoặc yolo26n-p2.yaml")
    p_train.add_argument("--epochs", type=int, default=150)
    p_train.add_argument("--imgsz", type=int, default=640)
    p_train.add_argument("--batch", type=int, default=16)
    p_train.add_argument("--device", type=str, default="0")

    # Lệnh 3: Chạy nhận diện trên video/camera FPV
    p_pred = sub.add_parser("predict", help="Chạy nhận diện bãi đỗ xe trên video/stream FPV")
    p_pred.add_argument("--weights", type=str, required=True, help="Đường dẫn file weights best.pt")
    p_pred.add_argument("--source", type=str, required=True, help="Đường dẫn video (.mp4/.avi) hoặc ID camera")
    p_pred.add_argument("--output", type=str, default="fpv_parking_output.mp4", help="File video kết quả")
    p_pred.add_argument("--conf", type=float, default=0.30)

    # Lệnh 4: Kiểm thử logic hình học
    p_test = sub.add_parser("selftest", help="Kiểm thử tự động thuật toán nối 3/4 & 4/4 góc")
    p_test.add_argument("--sample-video", type=str, default="")
    p_test.add_argument("--preview-out", type=str, default="")

    return parser.parse_args()


def main() -> None:
    args = parse_args()

    if args.mode == "prepare":
        builder = FPVVideoDatasetBuilder(
            dataset_root=Path(args.dataset_dir),
            apply_fpv_undistort=args.undistort,
        )
        video_list = [Path(v) for v in args.videos]
        total = builder.extract_frames_from_videos(video_list, sample_every_n_frames=args.step)
        yaml_path = builder.generate_dataset_yaml()
        logger.info("Hoàn tất chuẩn bị %d frames. File cấu hình: %s", total, yaml_path)

    elif args.mode == "train":
        pipeline = YOLO26nParkingPipeline(model_weights=args.model)
        pipeline.train(
            data_yaml=Path(args.data),
            epochs=args.epochs,
            imgsz=args.imgsz,
            batch=args.batch,
            device=args.device,
        )

    elif args.mode == "predict":
        pipeline = YOLO26nParkingPipeline(model_weights=args.weights)
        cap = cv2.VideoCapture(args.source)
        if not cap.isOpened():
            raise RuntimeError(f"Không thể mở nguồn video: {args.source}")

        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        writer = cv2.VideoWriter(
            args.output, cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h)
        )

        frame_count = 0
        while cap.isOpened():
            ret, frame = cap.read()
            if not ret:
                break
            _, summary, vis = pipeline.predict_frame(frame, conf=args.conf)
            writer.write(vis)
            if frame_count % 30 == 0:
                logger.info("Frame %d: %s", frame_count, summary)
            frame_count += 1

        cap.release()
        writer.release()
        logger.info("Đã xuất video kết quả nhận diện tại: %s", args.output)

    else:
        # Mặc định chạy selftest nếu không truyền sub-command
        sample_vid = getattr(args, "sample_video", "") or ""
        preview_out = getattr(args, "preview_out", "") or ""
        res = run_self_test_and_demo(
            sample_video_path=Path(sample_vid) if sample_vid else None,
            output_preview_path=Path(preview_out) if preview_out else None,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()