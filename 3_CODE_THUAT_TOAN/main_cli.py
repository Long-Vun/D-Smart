#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
File 5: `main_cli.py`
=====================
Chức năng:
- Điểm vào chính (Entry-point CLI) kết nối 4 module:
  1. `config_and_types.py`
  2. `fpv_dataset_builder.py`
  3. `geometry_validator.py`
  4. `yolo26n_trainer_and_infer.py`
- Cung cấp 5 chế độ chạy dòng lệnh rõ ràng:
  * `prepare`  : Trích xuất frame từ video mẫu (.mp4/.avi), lọc mờ, gợi ý nhãn sơ bộ và tạo YAML.
  * `train`    : Huấn luyện YOLO26n trên GPU Acer Nitro V 15.
  * `predict`  : Chạy nhận diện và nối góc 3/4 hoặc 4/4 trên video/camera FPV.
  * `export`   : Xuất mô hình ra ONNX / TensorRT (`nms=False`).
  * `selftest` : Chạy bộ kiểm thử tự động 3 kịch bản (4/4 góc, 3/4 góc, và <3/4 góc).
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from typing import Dict, Optional

import cv2

from config_and_types import DetectionItem
from fpv_dataset_builder import FPVVideoDatasetBuilder
from geometry_validator import ParkingSpotGeometryValidator
from yolo26n_trainer_and_infer import YOLO26nParkingPipeline

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("FPV_YOLO26n_Parking.MainCLI")


def run_self_test_and_demo(
    sample_video_path: Optional[Path] = None,
    output_preview_path: Optional[Path] = None,
) -> Dict[str, object]:
    """
    Chạy kiểm thử tự động toàn bộ thuật toán hình học trong `geometry_validator.py`:
    - Kịch bản 1: Đủ 4/4 góc + vạch ngang + vạch dọc -> BÃI ĐỖ XE (4/4 GÓC).
    - Kịch bản 2: Chỉ có 3/4 góc + vạch ngang + vạch dọc -> Nội suy góc thứ 4 -> BÃI ĐỖ XE (3/4 GÓC).
    - Kịch bản 3: Chỉ có 2/4 góc hoặc thiếu vạch nối -> KHÔNG PHẢI BÃI ĐỖ.
    """
    validator = ParkingSpotGeometryValidator()

    # Kịch bản 1: 4/4 góc
    case_4_of_4 = [
        DetectionItem(0, "corner", 0.92, (195, 195, 205, 205)),  # TL (200, 200)
        DetectionItem(0, "corner", 0.89, (395, 200, 405, 210)),  # TR (400, 205)
        DetectionItem(0, "corner", 0.91, (385, 445, 395, 455)),  # BR (390, 450)
        DetectionItem(0, "corner", 0.87, (185, 440, 195, 450)),  # BL (190, 445)
        DetectionItem(1, "horizontal_line", 0.88, (200, 196, 400, 210)),
        DetectionItem(1, "horizontal_line", 0.84, (190, 440, 390, 454)),
        DetectionItem(2, "vertical_line", 0.90, (186, 200, 204, 445)),
        DetectionItem(2, "vertical_line", 0.86, (386, 205, 404, 450)),
    ]
    spots_4, msg_4 = validator.evaluate_detections(case_4_of_4)
    assert (
        len(spots_4) == 1
        and spots_4[0].is_parking_spot
        and spots_4[0].matched_corners_count == 4
    ), f"Lỗi kiểm thử 4/4 góc: {msg_4}"

    # Kịch bản 2: 3/4 góc (góc BR bị che khuất)
    case_3_of_4 = [
        DetectionItem(0, "corner", 0.90, (595, 195, 605, 205)),  # TL (600, 200) - Pivot
        DetectionItem(0, "corner", 0.85, (795, 200, 805, 210)),  # TR (800, 205)
        DetectionItem(0, "corner", 0.88, (585, 440, 595, 450)),  # BL (590, 445)
        DetectionItem(1, "horizontal_line", 0.86, (600, 196, 800, 210)),
        DetectionItem(2, "vertical_line", 0.89, (586, 200, 604, 445)),
        DetectionItem(2, "vertical_line", 0.81, (784, 205, 802, 450)),
    ]
    spots_3, msg_3 = validator.evaluate_detections(case_3_of_4)
    assert (
        len(spots_3) == 1
        and spots_3[0].is_parking_spot
        and spots_3[0].matched_corners_count == 3
    ), f"Lỗi kiểm thử 3/4 góc: {msg_3}"

    # Kịch bản 3: < 3/4 góc (Không phải bãi đỗ)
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

    if sample_video_path and Path(sample_video_path).exists() and output_preview_path:
        cap = cv2.VideoCapture(str(sample_video_path))
        ret, frame = cap.read()
        cap.release()
        if ret:
            frame_resized = cv2.resize(frame, (1280, 720))
            combined_demo_dets = case_4_of_4 + case_3_of_4
            demo_spots, demo_msg = validator.evaluate_detections(combined_demo_dets)
            vis = validator.draw_results(
                frame_resized, combined_demo_dets, demo_spots, demo_msg
            )
            Path(output_preview_path).parent.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(output_preview_path), vis)
            logger.info("Đã lưu ảnh minh họa kết quả tại: %s", output_preview_path)

    return {
        "case_4_of_4": {
            "valid": spots_4[0].is_parking_spot,
            "status": spots_4[0].status_label,
            "msg": msg_4,
        },
        "case_3_of_4": {
            "valid": spots_3[0].is_parking_spot,
            "status": spots_3[0].status_label,
            "inferred_corner": spots_3[0].inferred_fourth_corner,
            "msg": msg_3,
        },
        "case_invalid": {"valid": False, "msg": msg_inv},
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="CLI Quản lý Huấn luyện & Nhận diện Bãi Đỗ Xe YOLO26n cho Drone FPV 5-inch"
    )
    sub = parser.add_subparsers(dest="mode", required=False)

    # 1. Chế độ prepare
    p_prep = sub.add_parser("prepare", help="Trích xuất frame từ video mẫu và tạo dataset YAML")
    p_prep.add_argument(
        "--videos",
        nargs="+",
        default=["test 1.mp4", "test 2.mp4"],
        help="Danh sách đường dẫn các video mẫu (.mp4, .avi)",
    )
    p_prep.add_argument("--dataset-dir", type=str, default="datasets/fpv_parking")
    p_prep.add_argument("--step", type=int, default=35)
    p_prep.add_argument("--undistort", action="store_true", help="Khử méo góc rộng camera FPV")
    p_prep.add_argument(
        "--auto-prelabel",
        action="store_true",
        help="Tự động gợi ý nhãn sơ bộ (corner, horizontal_line, vertical_line) bằng OpenCV",
    )

    # 2. Chế độ train
    p_train = sub.add_parser("train", help="Huấn luyện mô hình YOLO26n trên GPU")
    p_train.add_argument("--data", type=str, default="datasets/fpv_parking/parking_fpv_dataset.yaml")
    p_train.add_argument("--model", type=str, default="yolo26n.pt")
    p_train.add_argument("--epochs", type=int, default=150)
    p_train.add_argument("--imgsz", type=int, default=640)
    p_train.add_argument("--batch", type=int, default=16)
    p_train.add_argument("--device", type=str, default="0")

    # 3. Chế độ predict
    p_pred = sub.add_parser("predict", help="Chạy nhận diện bãi đỗ xe trên video/stream FPV")
    p_pred.add_argument("--weights", type=str, required=True, help="Đường dẫn file best.pt")
    p_pred.add_argument("--source", type=str, required=True, help="Đường dẫn video hoặc ID camera")
    p_pred.add_argument("--output", type=str, default="fpv_parking_output.mp4")
    p_pred.add_argument("--conf", type=float, default=0.30)

    # 4. Chế độ export
    p_exp = sub.add_parser("export", help="Xuất mô hình YOLO26n sang ONNX/TensorRT (nms=False)")
    p_exp.add_argument("--weights", type=str, required=True, help="Đường dẫn file best.pt")
    p_exp.add_argument("--format", type=str, default="onnx", help="onnx hoặc engine (TensorRT)")
    p_exp.add_argument("--imgsz", type=int, default=640)

    # 5. Chế độ selftest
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
            enable_auto_prelabel=True,
            clean_existing=True,
        )
        video_list = [Path(v) for v in args.videos]
        total = builder.extract_frames_from_videos(
            video_list, sample_every_n_frames=args.step
        )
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
        pipeline.predict_video_or_stream(
            source=args.source, output_path=args.output, conf=args.conf
        )

    elif args.mode == "export":
        pipeline = YOLO26nParkingPipeline(model_weights=args.weights)
        pipeline.export_for_fpv_edge(export_format=args.format, imgsz=args.imgsz)

    else:
        sample_vid = getattr(args, "sample_video", "") or ""
        preview_out = getattr(args, "preview_out", "") or ""
        res = run_self_test_and_demo(
            sample_video_path=Path(sample_vid) if sample_vid else None,
            output_preview_path=Path(preview_out) if preview_out else None,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()