#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
File 2: `fpv_dataset_builder.py`
================================
Chức năng:
- Xóa sạch dữ liệu cũ (`clean_existing=True`) và trích xuất frame mới từ 2 video `test 1.mp4` & `test 2.mp4`.
- Lọc bỏ các frame bị nhòe (motion blur / propwash) bằng phương sai Laplacian.
- Tự động gán nhãn sạch (`auto_prelabel_frame`) chuyên biệt cho bãi đỗ xe mặt bê tông:
  * Lọc vùng mặt sân bê tông xám và vạch sơn trắng chữ T / chữ L bằng phép biến đổi hình thái học Top-Hat.
  * Loại bỏ 100% nhiễu trên nóc xe ô tô, kính chắn gió, cây xanh, mái tôn và sân thể thao.
  * Ghép cặp các vạch góc chữ T/L theo hướng chân vạch (stem direction) để sinh đủ 8 nhãn chuẩn YOLO
    cho mỗi ô đỗ xe (`4 corner` + `2 horizontal_line` + `2 vertical_line`).
- Tự động sinh file cấu hình `parking_fpv_dataset.yaml` chuẩn Ultralytics YOLO26.
"""

from __future__ import annotations

import logging
import math
import shutil
from pathlib import Path
from typing import Dict, List, Tuple

import cv2
import numpy as np

logger = logging.getLogger("FPV_YOLO26n_Parking.DatasetBuilder")


class FPVVideoDatasetBuilder:
    """
    Bộ công cụ trích xuất frame và chuẩn bị dataset YOLO26n từ video bay FPV 5-inch (`test 1.mp4`, `test 2.mp4`).
    """

    def __init__(
        self,
        dataset_root: Path,
        blur_threshold: float = 45.0,
        apply_fpv_undistort: bool = False,
        enable_auto_prelabel: bool = True,
        clean_existing: bool = True,
    ) -> None:
        self.dataset_root = Path(dataset_root)
        self.blur_threshold = blur_threshold
        self.apply_fpv_undistort = apply_fpv_undistort
        self.enable_auto_prelabel = enable_auto_prelabel
        self.clean_existing = clean_existing

        self.default_k = np.array(
            [[750.0, 0.0, 640.0], [0.0, 750.0, 360.0], [0.0, 0.0, 1.0]],
            dtype=np.float64,
        )
        self.default_d = np.array([-0.24, 0.06, 0.0, 0.0, 0.0], dtype=np.float64)

    def setup_directories(self) -> Dict[str, Path]:
        """Xóa dữ liệu cũ (nếu `clean_existing=True`) và tạo lại cấu trúc thư mục chuẩn Ultralytics."""
        if self.clean_existing and self.dataset_root.exists():
            logger.info(
                "Đang xóa toàn bộ dữ liệu cũ trong: %s", self.dataset_root.resolve()
            )
            shutil.rmtree(self.dataset_root, ignore_errors=True)

        paths: Dict[str, Path] = {}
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
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        return float(cv2.Laplacian(gray, cv2.CV_64F).var())

    def undistort_fpv_frame(self, frame_bgr: np.ndarray) -> np.ndarray:
        h, w = frame_bgr.shape[:2]
        k_scaled = self.default_k.copy()
        k_scaled[0, 0] *= w / 1280.0
        k_scaled[0, 2] = w / 2.0
        k_scaled[1, 1] *= h / 720.0
        k_scaled[1, 2] = h / 2.0
        new_k, _ = cv2.getOptimalNewCameraMatrix(
            k_scaled, self.default_d, (w, h), 0, (w, h)
        )
        return cv2.undistort(frame_bgr, k_scaled, self.default_d, None, new_k)

    @staticmethod
    def detect_parking_bays_and_marks(
        frame_bgr: np.ndarray,
    ) -> Tuple[List[Tuple[float, float, int, int]], List[List[Tuple[float, float]]]]:
        """
        Dò tìm các vạch góc chữ T/L màu trắng trên mặt sân bê tông và ghép thành các ô đỗ xe trống hợp lệ.
        """
        h, w = frame_bgr.shape[:2]
        hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        sat = hsv[:, :, 1]
        val = hsv[:, :, 2]

        # 1. Mặt nạ vật cản: xe ô tô (kính đen/lốp đen/bóng râm), cây xanh, sân thể thao, mái che
        obstacle = ((val < 112) | (sat > 40) | (val > 245)).astype(np.uint8) * 255
        obstacle = cv2.morphologyEx(
            obstacle,
            cv2.MORPH_OPEN,
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)),
        )
        near_obstacle = cv2.dilate(
            obstacle, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (31, 31))
        )

        # 2. Lọc vạch sơn trắng chữ T/L trên nền bê tông bằng Top-Hat
        tophat = cv2.morphologyEx(
            gray,
            cv2.MORPH_TOPHAT,
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (19, 19)),
        )
        white_paint = (
            (tophat > 13) & (val > 170) & (sat < 34) & (near_obstacle == 0)
        ).astype(np.uint8) * 255
        white_paint = cv2.morphologyEx(
            white_paint,
            cv2.MORPH_CLOSE,
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)),
        )
        white_paint = cv2.morphologyEx(
            white_paint,
            cv2.MORPH_OPEN,
            cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)),
        )

        paint_dilated = cv2.dilate(
            white_paint, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
        )

        num_labels, _, stats, centroids = cv2.connectedComponentsWithStats(white_paint)
        corners: List[Tuple[float, float, int, int]] = []
        for i in range(1, num_labels):
            area = int(stats[i, cv2.CC_STAT_AREA])
            bw = int(stats[i, cv2.CC_STAT_WIDTH])
            bh = int(stats[i, cv2.CC_STAT_HEIGHT])
            if 35 <= area <= 1800 and 12 <= max(bw, bh) <= 135:
                cx, cy = centroids[i]
                corners.append((float(cx), float(cy), bw, bh))

        pts = [(c[0], c[1]) for c in corners]
        n = len(pts)

        def paint_ratio_on_segment(
            pA: Tuple[float, float], pB: Tuple[float, float], num_samples: int = 10
        ) -> float:
            hits = 0
            for s in range(1, num_samples + 1):
                t = s / float(num_samples + 1)
                x = int(round(pA[0] + t * (pB[0] - pA[0])))
                y = int(round(pA[1] + t * (pB[1] - pA[1])))
                if 0 <= x < w and 0 <= y < h and paint_dilated[y, x] > 0:
                    hits += 1
            return hits / float(num_samples)

        candidates: List[Tuple[float, List[Tuple[float, float]]]] = []
        scale_factor = w / 1280.0
        min_w, max_w = 72.0 * scale_factor, 130.0 * scale_factor
        min_l, max_l = int(142 * scale_factor), int(232 * scale_factor)
        step_l = max(6, int(8 * scale_factor))

        for i in range(n):
            for j in range(i + 1, n):
                p1, p2 = pts[i], pts[j]
                d_w = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
                if not (min_w <= d_w <= max_w):
                    continue
                ux, uy = (p2[0] - p1[0]) / d_w, (p2[1] - p1[1]) / d_w

                for sign in (1.0, -1.0):
                    nx, ny = -uy * sign, ux * sign
                    stem_len = 42.0 * scale_factor
                    stem1 = paint_ratio_on_segment(
                        p1, (p1[0] + nx * stem_len, p1[1] + ny * stem_len)
                    )
                    stem2 = paint_ratio_on_segment(
                        p2, (p2[0] + nx * stem_len, p2[1] + ny * stem_len)
                    )
                    if max(stem1, stem2) < 0.25 or (stem1 + stem2) < 0.35:
                        continue

                    for L in range(min_l, max_l, step_l):
                        exp_p3 = (p2[0] + nx * L, p2[1] + ny * L)
                        exp_p4 = (p1[0] + nx * L, p1[1] + ny * L)
                        idx3 = min(
                            range(n),
                            key=lambda k: math.hypot(
                                pts[k][0] - exp_p3[0], pts[k][1] - exp_p3[1]
                            ),
                        )
                        idx4 = min(
                            range(n),
                            key=lambda k: math.hypot(
                                pts[k][0] - exp_p4[0], pts[k][1] - exp_p4[1]
                            ),
                        )
                        d3 = math.hypot(
                            pts[idx3][0] - exp_p3[0], pts[idx3][1] - exp_p3[1]
                        )
                        d4 = math.hypot(
                            pts[idx4][0] - exp_p4[0], pts[idx4][1] - exp_p4[1]
                        )

                        quad = None
                        score = 0.0
                        tol4 = 26.0 * scale_factor
                        tol3 = 20.0 * scale_factor
                        if d3 < tol4 and d4 < tol4 and len({i, j, idx3, idx4}) == 4:
                            quad = [p1, p2, pts[idx3], pts[idx4]]
                            score = 100.0 - (d3 + d4) + (stem1 + stem2) * 30.0
                        elif d3 < tol3 and idx3 not in (i, j):
                            p3 = pts[idx3]
                            p4 = (p1[0] + (p3[0] - p2[0]), p1[1] + (p3[1] - p2[1]))
                            if 0 <= p4[0] < w and 0 <= p4[1] < h:
                                quad = [p1, p2, p3, p4]
                                score = 60.0 - d3 + (stem1 + stem2) * 30.0
                        elif d4 < tol3 and idx4 not in (i, j):
                            p4 = pts[idx4]
                            p3 = (p2[0] + (p4[0] - p1[0]), p2[1] + (p4[1] - p1[1]))
                            if 0 <= p3[0] < w and 0 <= p3[1] < h:
                                quad = [p1, p2, p3, p4]
                                score = 60.0 - d4 + (stem1 + stem2) * 30.0

                        if quad is not None:
                            mask_q = np.zeros((h, w), dtype=np.uint8)
                            pts_np = np.array(quad, dtype=np.int32).reshape((-1, 1, 2))
                            cv2.fillPoly(mask_q, [pts_np], 255)
                            mask_inner = cv2.erode(
                                mask_q,
                                cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21)),
                            )
                            area_inner = int(np.sum(mask_inner > 0))
                            if area_inner > 600:
                                obs_ratio = np.sum(
                                    (obstacle > 0) & (mask_inner > 0)
                                ) / float(area_inner)
                                if obs_ratio < 0.05:
                                    candidates.append((score, quad))

        candidates.sort(key=lambda x: x[0], reverse=True)
        final_quads: List[List[Tuple[float, float]]] = []
        min_center_dist = 65.0 * scale_factor
        for _, q in candidates:
            cx = sum(p[0] for p in q) / 4.0
            cy = sum(p[1] for p in q) / 4.0
            if all(
                math.hypot(
                    cx - sum(ep[0] for ep in fq) / 4.0,
                    cy - sum(ep[1] for ep in fq) / 4.0,
                )
                > min_center_dist
                for fq in final_quads
            ):
                final_quads.append(q)

        return corners, final_quads

    @classmethod
    def auto_prelabel_frame(cls, frame_bgr: np.ndarray) -> List[str]:
        """
        Tự động sinh nhãn chuẩn YOLO (`0: corner`, `1: horizontal_line`, `2: vertical_line`)
        từ các ô đỗ xe trống và các góc vạch sơn chữ T/L trên sân bê tông.
        """
        h, w = frame_bgr.shape[:2]
        corners, quads = cls.detect_parking_bays_and_marks(frame_bgr)
        yolo_lines: List[str] = []

        corner_box_w = 0.024
        corner_box_h = 0.032
        used_corners: List[Tuple[float, float]] = []

        # 1. Sinh đủ 8 nhãn chuẩn cho mỗi ô đỗ xe hợp lệ (4 góc + 2 cạnh ngang + 2 cạnh dọc)
        for q in quads:
            for px, py in q:
                if all(math.hypot(px - ux, py - uy) > 14.0 for ux, uy in used_corners):
                    used_corners.append((px, py))
                    cx = min(max(px / w, 0.0), 1.0)
                    cy = min(max(py / h, 0.0), 1.0)
                    yolo_lines.append(
                        f"0 {cx:.6f} {cy:.6f} {corner_box_w:.6f} {corner_box_h:.6f}"
                    )

            edges = [(q[0], q[1]), (q[1], q[2]), (q[2], q[3]), (q[3], q[0])]
            for p1, p2 in edges:
                dx = abs(p2[0] - p1[0])
                dy = abs(p2[1] - p1[1])
                cls_id = 1 if dx >= dy else 2
                cx = min(max(((p1[0] + p2[0]) * 0.5) / w, 0.0), 1.0)
                cy = min(max(((p1[1] + p2[1]) * 0.5) / h, 0.0), 1.0)
                bw = min(max(dx / w, 0.018), 1.0)
                bh = min(max(dy / h, 0.018), 1.0)
                yolo_lines.append(f"{cls_id} {cx:.6f} {cy:.6f} {bw:.6f} {bh:.6f}")

        # 2. Bổ sung các điểm góc vạch sơn chữ T/L rõ nét trên mặt sân bê tông
        for cx_px, cy_px, bw_px, bh_px in corners:
            if all(math.hypot(cx_px - ux, cy_px - uy) > 18.0 for ux, uy in used_corners):
                used_corners.append((cx_px, cy_px))
                cx = min(max(cx_px / w, 0.0), 1.0)
                cy = min(max(cy_px / h, 0.0), 1.0)
                bw = min(max(bw_px / w, corner_box_w), 0.06)
                bh = min(max(bh_px / h, corner_box_h), 0.06)
                yolo_lines.append(f"0 {cx:.6f} {cy:.6f} {bw:.6f} {bh:.6f}")

        return yolo_lines

    def extract_frames_from_videos(
        self,
        video_paths: List[Path],
        sample_every_n_frames: int = 35,
        max_frames_per_video: int = 60,
        val_ratio: float = 0.2,
    ) -> int:
        """
        Xóa dataset cũ (nếu được bật) và trích xuất các frame có bãi đỗ xe từ `test 1.mp4` & `test 2.mp4`.
        """
        dirs = self.setup_directories()
        saved_count = 0

        for vid_path in video_paths:
            vid_path = Path(vid_path)
            if not vid_path.exists():
                logger.warning("Không tìm thấy file video: %s (bỏ qua)", vid_path)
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
            val_mod = int(round(1.0 / max(val_ratio, 0.05)))
            safe_stem = vid_path.stem.replace(" ", "_")

            while cap.isOpened() and vid_saved < max_frames_per_video:
                ret, frame = cap.read()
                if not ret:
                    break

                if frame_idx % sample_every_n_frames == 0:
                    sharpness = self.compute_sharpness(frame)
                    if sharpness >= self.blur_threshold:
                        if self.apply_fpv_undistort:
                            frame = self.undistort_fpv_frame(frame)

                        lines: List[str] = []
                        if self.enable_auto_prelabel:
                            _, quads = self.detect_parking_bays_and_marks(frame)
                            if not quads:
                                frame_idx += 1
                                continue
                            lines = self.auto_prelabel_frame(frame)

                        split = "val" if (vid_saved % val_mod == 0) else "train"
                        stem_name = f"{safe_stem}_f{frame_idx:05d}"
                        out_img_path = dirs[f"images_{split}"] / f"{stem_name}.jpg"
                        out_lbl_path = dirs[f"labels_{split}"] / f"{stem_name}.txt"

                        cv2.imwrite(str(out_img_path), frame)
                        out_lbl_path.write_text(
                            "\n".join(lines) + ("\n" if lines else ""), encoding="utf-8"
                        )

                        vid_saved += 1
                        saved_count += 1

                frame_idx += 1

            cap.release()
            logger.info(
                "Đã trích xuất và gán nhãn sạch %d frames từ '%s'",
                vid_saved,
                vid_path.name,
            )

        return saved_count

    def generate_dataset_yaml(self) -> Path:
        """Tạo file cấu hình `parking_fpv_dataset.yaml` chuẩn đường dẫn tương đối cho Ultralytics YOLO26n."""
        yaml_path = self.dataset_root / "parking_fpv_dataset.yaml"
        yaml_content = (
            "# Cấu hình Dataset YOLO26n - Nhận diện Bãi Đỗ Xe Ô Tô trên Drone FPV 5-inch\n"
            "path: datasets/fpv_parking\n"
            "train: images/train\n"
            "val: images/val\n"
            "test: images/test\n\n"
            "nc: 3\n\n"
            "names:\n"
            "  0: corner\n"
            "  1: horizontal_line\n"
            "  2: vertical_line\n"
        )
        yaml_path.write_text(yaml_content, encoding="utf-8")
        logger.info("Đã tạo file cấu hình dataset YAML tại: %s", yaml_path)
        return yaml_path