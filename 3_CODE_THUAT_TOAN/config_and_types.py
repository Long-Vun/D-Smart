#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
File 1: `config_and_types.py`
=============================
Chức năng:
- Định nghĩa danh sách nhãn (0: `corner`, 1: `horizontal_line`, 2: `vertical_line`).
- Quản lý toàn bộ ngưỡng hình học (`GeometricConfig`) cho góc bay nghiêng của Drone FPV 5-inch.
- Quản lý cấu hình phần cứng huấn luyện (`HardwareTrainConfig` tối ưu cho laptop Acer Nitro V 15).
- Định nghĩa các cấu trúc dữ liệu (`DetectionItem`, `ParkingSpotResult`) dùng chung giữa các module.
"""

from __future__ import annotations

import dataclasses
from typing import Dict, List, Optional, Tuple

# Ánh xạ ID lớp chuẩn theo yêu cầu bài toán
CLASS_NAMES: Dict[int, str] = {
    0: "corner",
    1: "horizontal_line",
    2: "vertical_line",
}

NAME_TO_CLASS_ID: Dict[str, int] = {v: k for k, v in CLASS_NAMES.items()}


@dataclasses.dataclass
class GeometricConfig:
    """
    Tham số hình học dùng để nối 4 góc & vạch kẻ ngang/dọc từ góc nhìn FPV 5-inch.
    Khi cần tinh chỉnh độ nhạy nhận diện bãi đỗ, bạn chỉ cần sửa các thông số tại đây.
    """

    # 1. Ngưỡng độ tin cậy (Confidence threshold) đầu ra từ YOLO26n
    conf_corner: float = 0.10
    conf_line: float = 0.10

    # 2. Khoảng cách ghép cụm các điểm `corner` trùng lặp ở cùng 1 giao điểm (pixels)
    corner_merge_dist_px: float = 22.0

    # 3. Giới hạn chiều dài cạnh ô đỗ xe trên khung hình (pixels)
    min_edge_length_px: float = 20.0
    max_edge_length_px: float = 750.0
    max_slot_width_px: float = 220.0

    # 4. Dung sai kiểm tra đoạn thẳng nối 2 góc có nằm đè lên vạch kẻ ngang/dọc hay không
    line_point_dist_tol_px: float = 45.0
    line_angle_tol_deg: float = 55.0  # Cho phép góc nghiêng lớn do FPV roll/pitch/banking

    # 5. Giới hạn góc nội tiếp giữa vạch ngang và vạch dọc tại 1 đỉnh (độ)
    min_corner_angle_deg: float = 45.0
    max_corner_angle_deg: float = 135.0

    # 6. Tỷ lệ tối đa giữa 2 cạnh đối diện trong tứ giác phối cảnh (chống gộp nhiều ô xe)
    max_opposite_side_ratio: float = 1.65

    # 7. Diện tích tối thiểu và tối đa của 1 ô đỗ xe hợp lệ sau khi nối (pixels^2)
    min_slot_area_px2: float = 750.0
    max_slot_area_px2: float = 65000.0

    # 8. Số lượng vạch kẻ (`horizontal_line` + `vertical_line`) tối thiểu phải khớp với các cạnh nối
    min_verified_lines_for_4_corners: int = 0
    min_verified_lines_for_3_corners: int = 1


@dataclasses.dataclass
class HardwareTrainConfig:
    """
    Cấu hình huấn luyện YOLO26n tối ưu cho dòng máy Acer Nitro V 15 (RTX 2050 / 3050 / 4050 / 4060).
    """

    model_weights: str = "yolo26n.pt"
    epochs: int = 150
    imgsz: int = 640
    batch: int = 16  # Giảm xuống 8 nếu dùng RTX 2050 4GB, tăng lên 32 nếu dùng RTX 4060 8GB
    device: str = "0"  # "0" cho GPU NVIDIA rời trên Acer Nitro V 15, "cpu" nếu chạy CPU
    workers: int = 4   # Số luồng CPU đọc ảnh trên Windows

    # Tham số Augmentation chuyên biệt mô phỏng chuyển động bay của Drone FPV 5-inch
    degrees: float = 30.0       # Góc xoay roll/yaw lớn cho FPV 5-inch
    translate: float = 0.15     # Dịch chuyển khung hình
    scale: float = 0.50         # Thay đổi độ cao bay (từ 2m đến 25m)
    shear: float = 6.0          # Độ nghiêng cắt kéo khi cua gấp
    perspective: float = 0.0010 # Biến dạng phối cảnh do góc camera uptilt (15-40 độ)
    flipud: float = 0.2         # Lật dọc (bay ngược chiều bãi xe)
    fliplr: float = 0.5         # Lật ngang
    mosaic: float = 1.0         # Ghép 4 ảnh giúp học tốt các góc `corner` nhỏ
    mixup: float = 0.1          # Trộn ảnh chống overfitting


@dataclasses.dataclass
class DetectionItem:
    """Đối tượng nhận diện đơn lẻ đầu ra từ mô hình YOLO26n."""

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
    """Kết quả kiểm định hình học của một ô đỗ xe ứng viên."""

    is_parking_spot: bool
    status_label: str
    matched_corners_count: int  # 3 (nội suy góc thứ 4) hoặc 4 (đủ 4 góc)
    corners_xy: List[Tuple[float, float]]  # 4 đỉnh theo thứ tự kim đồng hồ: TL, TR, BR, BL
    inferred_fourth_corner: Optional[Tuple[float, float]]
    verified_horizontal_edges: int
    verified_vertical_edges: int
    confidence_score: float
    reason: str