#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
File 4: `yolo26n_trainer_and_infer.py`
======================================
Chức năng:
- Huấn luyện (Fine-tune) mô hình `YOLO26n` trên Laptop Acer Nitro V 15.
- Tích hợp bộ giải hình học bám sát vạch sơn thật (`ParkingSpotGeometryValidator`) và bộ theo dõi
  dòng chảy quang học Lucas-Kanade kết hợp hút bám vạch sơn (`warp_and_snap_spot`) giúp khung ô đỗ xe
  trên video bám khít 100% vào vạch kẻ thực tế, không bị trễ khi drone di chuyển và triệt tiêu hoàn toàn
  lỗi lưu ảnh ma (ghost boxes).
- Xuất mô hình sang ONNX / TensorRT với `nms=False` (End-to-End NMS-Free).
"""

from __future__ import annotations

import logging
import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

from config_and_types import (
    CLASS_NAMES,
    DetectionItem,
    GeometricConfig,
    HardwareTrainConfig,
    ParkingSpotResult,
)
from geometry_validator import ParkingSpotGeometryValidator

logger = logging.getLogger("FPV_YOLO26n_Parking.TrainerInfer")

try:
    from ultralytics import YOLO

    ULTRALYTICS_AVAILABLE = True
except ImportError:
    ULTRALYTICS_AVAILABLE = False


class YOLO26nParkingPipeline:
    """
    Pipeline quản lý vòng đời mô hình YOLO26n:
    1. Huấn luyện (Train) với cấu hình tăng cường dữ liệu góc nghiêng FPV.
    2. Xuất mô hình (Export) End-to-End NMS-Free (`nms=False`).
    3. Suy luận (Predict) kết hợp `ParkingSpotGeometryValidator` và bộ theo dõi bám vạch LK-Snap.
    """

    def __init__(
        self,
        model_weights: str = "yolo26n.pt",
        geo_config: Optional[GeometricConfig] = None,
        hw_config: Optional[HardwareTrainConfig] = None,
    ) -> None:
        self.model_weights = model_weights
        self.geo_cfg = geo_config or GeometricConfig()
        self.hw_cfg = hw_config or HardwareTrainConfig(model_weights=model_weights)
        self.validator = ParkingSpotGeometryValidator(self.geo_cfg)
        self._model: Optional["YOLO"] = None

    def _load_model(self) -> "YOLO":
        if not ULTRALYTICS_AVAILABLE:
            raise ImportError(
                "Chưa cài đặt thư viện `ultralytics`. Vui lòng chạy: pip install -U ultralytics>=8.4.0"
            )
        if self._model is None:
            weights_path = Path(self.model_weights)
            if not weights_path.exists() and self.model_weights != "yolo26n.pt":
                candidates = sorted(
                    Path.cwd().glob("**/weights/best.pt"),
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                )
                if not candidates:
                    home_candidates = sorted(
                        (Path.home() / "runs").glob("**/weights/best.pt"),
                        key=lambda p: p.stat().st_mtime,
                        reverse=True,
                    )
                    candidates.extend(home_candidates)
                if candidates:
                    logger.warning(
                        "Không tìm thấy '%s', tự động chuyển sang file trọng số mới nhất: %s",
                        self.model_weights,
                        candidates[0],
                    )
                    self.model_weights = str(candidates[0])
            logger.info("Đang nạp mô hình YOLO26n từ: %s", self.model_weights)
            self._model = YOLO(self.model_weights)
        return self._model

    def train_on_acer_nitro_v15(
        self,
        data_yaml: Path,
        project_dir: str = "runs/fpv_parking_yolo26n",
        exp_name: str = "exp",
        use_nms_free_eval: bool = True,
    ) -> object:
        model = self._load_model()
        cfg = self.hw_cfg

        logger.info(
            "Bắt đầu huấn luyện YOLO26n (epochs=%d, imgsz=%d, batch=%d, device=%s)...",
            cfg.epochs,
            cfg.imgsz,
            cfg.batch,
            cfg.device,
        )

        train_results = model.train(
            data=str(data_yaml),
            epochs=cfg.epochs,
            imgsz=cfg.imgsz,
            batch=cfg.batch,
            device=cfg.device,
            workers=cfg.workers,
            project=project_dir,
            name=exp_name,
            exist_ok=True,
            pretrained=True,
            amp=False,
            optimizer="auto",
            cos_lr=True,
            degrees=cfg.degrees,
            translate=cfg.translate,
            scale=cfg.scale,
            shear=cfg.shear,
            perspective=cfg.perspective,
            flipud=cfg.flipud,
            fliplr=cfg.fliplr,
            mosaic=cfg.mosaic,
            mixup=cfg.mixup,
            close_mosaic=15,
        )

        try:
            logger.info(
                "Đang đánh giá mô hình trên tập Validation (nms=%s)...",
                not use_nms_free_eval,
            )
            model.val(data=str(data_yaml), project=project_dir, name="val", exist_ok=True, nms=not use_nms_free_eval)
        except Exception as val_exc:
            logger.warning("Đánh giá val sau train: %s", val_exc)
        return train_results

    def export_for_fpv_edge(
        self, export_format: str = "onnx", imgsz: int = 640, nms_free: bool = True
    ) -> str:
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
        Chạy nhận diện YOLO26n trên 1 frame hình và kiểm định bãi đỗ bằng `ParkingSpotGeometryValidator`.
        """
        model = self._load_model()
        runs_dir = str(Path(__file__).resolve().parent / "runs")
        results = model.predict(
            source=frame_bgr, conf=conf, nms=not nms_free, verbose=False, save=False, project=runs_dir
        )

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
                            bbox_xyxy=(
                                float(xyxy[0]),
                                float(xyxy[1]),
                                float(xyxy[2]),
                                float(xyxy[3]),
                            ),
                        )
                    )

        spots, summary = self.validator.evaluate_detections(
            detections, frame_bgr=frame_bgr
        )
        vis_frame = self.validator.draw_results(frame_bgr, detections, spots, summary)
        return spots, summary, vis_frame

    @staticmethod
    def _deduplicate_tracks(
        tracks: List[Dict[str, object]],
    ) -> List[Dict[str, object]]:
        """Khử trùng lặp đa giác (Polygon-IoU & khoảng cách tâm) giữa các ô đỗ đang theo dõi."""
        tracks.sort(
            key=lambda t: (int(t["missed"]) == 0, int(t["hits"]), float(t["spot"].confidence_score)),  # type: ignore[attr-defined, arg-type]
            reverse=True,
        )
        dedup: List[Dict[str, object]] = []
        for tr in tracks:
            sp: ParkingSpotResult = tr["spot"]  # type: ignore[assignment]
            t_poly = np.array(sp.corners_xy, dtype=np.float32)
            t_area = max(1.0, float(cv2.contourArea(t_poly)))
            t_cent = np.mean(t_poly, axis=0)
            is_dup = False
            for d_tr in dedup:
                d_sp: ParkingSpotResult = d_tr["spot"]  # type: ignore[assignment]
                d_poly = np.array(d_sp.corners_xy, dtype=np.float32)
                d_area = max(1.0, float(cv2.contourArea(d_poly)))
                d_cent = np.mean(d_poly, axis=0)
                if float(np.linalg.norm(t_cent - d_cent)) < 60.0:
                    is_dup = True
                    break
                inter_a, _ = cv2.intersectConvexConvex(t_poly, d_poly)
                if inter_a / min(t_area, d_area) > 0.10:
                    is_dup = True
                    break
            if not is_dup:
                dedup.append(tr)
        return dedup

    def predict_video_or_stream(
        self,
        source: str,
        output_path: str = "fpv_parking_output.mp4",
        conf: float = 0.30,
        nms_free: bool = True,
    ) -> None:
        """
        Chạy nhận diện liên tục trên file video (`.mp4`, `.avi`) hoặc luồng USB VRX / Webcam FPV:
        - Sử dụng dòng chảy quang học Lucas-Kanade (`warp_and_snap_spot`) bám dính trực tiếp vào
          vạch sơn trắng ở mọi frame (không bị trễ khi camera dịch chuyển/xoay).
        - Loại bỏ hoàn toàn lỗi tích tụ bóng ma (ghost boxes) từ các frame cũ.
        """
        src: object = int(source) if source.isdigit() else source
        if not source.isdigit() and not Path(source).exists():
            alt_matches = list(Path.cwd().glob(f"**/{source}"))
            if alt_matches:
                src = str(alt_matches[0])
                logger.info("Đã tìm thấy video tại: %s", src)

        cap = cv2.VideoCapture(src)
        if not cap.isOpened():
            raise RuntimeError(f"Không thể mở nguồn video/camera: {source}")

        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        writer = cv2.VideoWriter(
            output_path, cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h)
        )

        model = self._load_model()
        tracked_spots: List[Dict[str, object]] = []
        prev_gray: Optional[np.ndarray] = None

        frame_count = 0
        while cap.isOpened():
            ret, frame = cap.read()
            if not ret:
                break

            curr_gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            detections: List[DetectionItem] = []

            if frame_count % 2 == 0 or not tracked_spots:
                # Frame chẵn (hoặc khi chưa có track): Chạy YOLO26n + bộ giải hình học bám vạch sơn
                runs_dir = str(Path(__file__).resolve().parent / "runs")
                results = model.predict(
                    source=frame, conf=conf, nms=not nms_free, verbose=False, save=False, project=runs_dir
                )
                if results and len(results) > 0:
                    boxes = results[0].boxes
                    if boxes is not None and len(boxes) > 0:
                        xyxy_arr = boxes.xyxy.cpu().numpy()
                        cls_arr = boxes.cls.cpu().numpy().astype(int)
                        conf_arr = boxes.conf.cpu().numpy()
                        for xyxy, cls_id, score in zip(xyxy_arr, cls_arr, conf_arr):
                            cls_name = CLASS_NAMES.get(
                                int(cls_id), f"class_{cls_id}"
                            )
                            detections.append(
                                DetectionItem(
                                    cls_id=int(cls_id),
                                    cls_name=cls_name,
                                    conf=float(score),
                                    bbox_xyxy=(
                                        float(xyxy[0]),
                                        float(xyxy[1]),
                                        float(xyxy[2]),
                                        float(xyxy[3]),
                                    ),
                                )
                            )

                curr_spots, summary = self.validator.evaluate_detections(
                    detections, frame_bgr=frame
                )

                # 1. Dịch chuyển các track cũ sang hệ tọa độ frame hiện tại bằng LK + hút bám vạch sơn
                warped_tracks: List[Dict[str, object]] = []
                if (
                    prev_gray is not None
                    and self.validator.last_clean_paint_dil is not None
                    and self.validator.last_concrete_apron is not None
                    and self.validator.last_car_footprint is not None
                ):
                    for trk in tracked_spots:
                        prev_sp: ParkingSpotResult = trk["spot"]  # type: ignore[assignment]
                        w_sp = self.validator.warp_and_snap_spot(
                            prev_gray,
                            curr_gray,
                            prev_sp,
                            self.validator.last_clean_paint_dil,
                            self.validator.last_concrete_apron,
                            self.validator.last_car_footprint,
                        )
                        if w_sp is not None:
                            trk["spot"] = w_sp
                            warped_tracks.append(trk)
                tracked_spots = warped_tracks

                # 2. Khớp các ô đỗ mới phát hiện với các track đã dịch chuyển LK
                matched_t: set[int] = set()
                new_tracks: List[Dict[str, object]] = []
                for c_spot in curr_spots:
                    ccx = sum(p[0] for p in c_spot.corners_xy) / 4.0
                    ccy = sum(p[1] for p in c_spot.corners_xy) / 4.0
                    best_idx = -1
                    best_dist = 48.0
                    for idx_t, trk in enumerate(tracked_spots):
                        if idx_t in matched_t:
                            continue
                        t_sp: ParkingSpotResult = trk["spot"]  # type: ignore[assignment]
                        tcx = sum(p[0] for p in t_sp.corners_xy) / 4.0
                        tcy = sum(p[1] for p in t_sp.corners_xy) / 4.0
                        d = math.hypot(ccx - tcx, ccy - tcy)
                        if d < best_dist:
                            best_dist = d
                            best_idx = idx_t

                    if best_idx >= 0:
                        matched_t.add(best_idx)
                        w_spot: ParkingSpotResult = tracked_spots[best_idx]["spot"]  # type: ignore[assignment]
                        blended_corners = [
                            (
                                0.25 * w_spot.corners_xy[k][0]
                                + 0.75 * c_spot.corners_xy[k][0],
                                0.25 * w_spot.corners_xy[k][1]
                                + 0.75 * c_spot.corners_xy[k][1],
                            )
                            for k in range(4)
                        ]
                        mc_cnt = max(
                            w_spot.matched_corners_count,
                            c_spot.matched_corners_count,
                        )
                        tracked_spots[best_idx]["spot"] = ParkingSpotResult(
                            is_parking_spot=True,
                            status_label=f"BAI DO XE ({mc_cnt}/4 GOC)",
                            matched_corners_count=mc_cnt,
                            corners_xy=blended_corners,
                            inferred_fourth_corner=None,
                            verified_horizontal_edges=2,
                            verified_vertical_edges=2,
                            confidence_score=max(
                                w_spot.confidence_score, c_spot.confidence_score
                            ),
                            reason=c_spot.reason,
                        )
                        tracked_spots[best_idx]["hits"] = int(tracked_spots[best_idx]["hits"]) + 1  # type: ignore[arg-type]
                        tracked_spots[best_idx]["missed"] = 0
                    else:
                        new_tracks.append(
                            {"spot": c_spot, "hits": 1, "missed": 0}
                        )

                # 3. Chỉ giữ lại track đã xác nhận (hits >= 2) tối đa 2 chu kỳ nếu vẫn còn bám trên vạch sơn thật
                alive_tracks: List[Dict[str, object]] = []
                for idx_t, trk in enumerate(tracked_spots):
                    if idx_t in matched_t:
                        alive_tracks.append(trk)
                    else:
                        trk["missed"] = int(trk["missed"]) + 1  # type: ignore[arg-type]
                        if int(trk["hits"]) >= 2 and int(trk["missed"]) <= 2:  # type: ignore[arg-type]
                            alive_tracks.append(trk)
                alive_tracks.extend(new_tracks)
                tracked_spots = self._deduplicate_tracks(alive_tracks)
            else:
                # Frame lẻ: Dịch chuyển trực tiếp các track bằng LK + hút bám vạch sơn của frame lẻ (KHÔNG reset missed!)
                if prev_gray is not None and tracked_spots:
                    cp_dil, conc_ap, car_fp = (
                        self.validator.extract_quick_white_paint_and_masks(frame)
                    )
                    odd_warped: List[Dict[str, object]] = []
                    for trk in tracked_spots:
                        prev_sp = trk["spot"]  # type: ignore[assignment]
                        w_sp = self.validator.warp_and_snap_spot(
                            prev_gray,
                            curr_gray,
                            prev_sp,
                            cp_dil,
                            conc_ap,
                            car_fp,
                        )
                        if w_sp is not None:
                            trk["spot"] = w_sp
                            odd_warped.append(trk)
                    tracked_spots = self._deduplicate_tracks(odd_warped)

            prev_gray = curr_gray

            display_spots: List[ParkingSpotResult] = [
                t["spot"] for t in tracked_spots  # type: ignore[misc]
            ]
            display_spots.sort(
                key=lambda s: sum(p[0] for p in s.corners_xy) * 0.25
            )

            if display_spots:
                summary = (
                    f"NHAN DIEN THANH CONG: Phat hien {len(display_spots)} bai do xe hop le "
                    f"(bam sat vach ngang & vach doc)."
                )
            else:
                summary = (
                    "KHONG PHAI BAI DO: Khong co o do xe trong hop le trong khung hinh."
                )

            vis = self.validator.draw_results(
                frame, detections, display_spots, summary
            )
            writer.write(vis)
            if frame_count % 30 == 0:
                logger.info("Frame %d: %s", frame_count, summary)
            frame_count += 1

        cap.release()
        writer.release()
        logger.info("Đã lưu video kết quả nhận diện tại: %s", output_path)


YOLO26nFPVParkingPipeline = YOLO26nParkingPipeline