#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Công cụ Xuất & Biên dịch 2 Mô hình AI sang định dạng Edge AI (.onnx & .kmodel) cho CanMV K230 Mini
==================================================================================================
- Giữ nguyên 100% (Read-Only) file gốc `weights/car-baseline-85cc33d3868c.pt` và `weights/parking_slot_yolo26n_best.pt`.
- Bước 1: Xuất 2 mô hình PyTorch (.pt) sang chuẩn ONNX opset 12 tối ưu cho KPU K230 (`640x360` hoặc `640x640`):
    1. `exported_k230_models/car_yolo_k230.onnx` (Model nhận diện xe chạy liên tục 30 FPS trên KPU)
    2. `exported_k230_models/slot_3class_yolo_k230.onnx` (Model 3 lớp góc/vạch kẻ chạy định kỳ 3s/lần)
- Bước 2: Nếu môi trường đã cài đặt `nncase` và `nncase-kpu`, tự động lượng tử hóa INT8 (PTQ) với tập ảnh hiệu chuẩn
  `datasets/fpv_parking/images/val` để sinh ra:
    1. `exported_k230_models/car_yolo_k230.kmodel`
    2. `exported_k230_models/slot_3class_yolo_k230.kmodel`
- Bước 3: Xuất file cấu hình `exported_k230_models/k230_edge_config.json` để nạp lên thẻ nhớ CanMV K230 Mini.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

_this_dir = Path(__file__).resolve().parent
ROOT = _this_dir.parent if (_this_dir.parent / "2_MODELS").exists() or (_this_dir.parent / "3_CODE_THUAT_TOAN").exists() else _this_dir

def _find_path(rel_paths: List[Path]) -> Path:
    for p in rel_paths:
        if p.exists():
            return p
    return rel_paths[0]

CAR_PT_PATH = _find_path([
    ROOT / "2_MODELS" / "weights" / "car-baseline-85cc33d3868c.pt",
    ROOT / "weights" / "car-baseline-85cc33d3868c.pt",
])
SLOT_PT_PATH = _find_path([
    ROOT / "2_MODELS" / "weights" / "parking_slot_yolo26n_best.pt",
    ROOT / "weights" / "parking_slot_yolo26n_best.pt",
])
CALIB_DIR = _find_path([
    ROOT / "5_DATASETS" / "datasets" / "fpv_parking" / "images" / "val",
    ROOT / "datasets" / "fpv_parking" / "images" / "val",
])
OUT_DIR = (ROOT / "2_MODELS" / "exported_k230_models") if (ROOT / "2_MODELS").exists() else (ROOT / "exported_k230_models")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def export_pt_to_onnx(pt_path: Path, out_onnx_path: Path, imgsz: int = 640) -> Dict[str, Any]:
    """Export a YOLO .pt checkpoint to ONNX without mutating the source .pt file."""
    if not pt_path.is_file():
        return {"status": "missing_source", "source": str(pt_path)}

    orig_sha = sha256_file(pt_path)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    # Work on a temporary copy so Ultralytics never writes next to the protected weights/ folder
    tmp_pt = OUT_DIR / f"_tmp_{pt_path.name}"
    shutil.copy2(pt_path, tmp_pt)
    try:
        from ultralytics import YOLO

        model = YOLO(str(tmp_pt))
        exported = model.export(
            format="onnx",
            imgsz=imgsz,
            opset=12,
            simplify=False,
            dynamic=False,
        )
        exp_path = Path(str(exported))
        if exp_path.is_file():
            shutil.move(str(exp_path), str(out_onnx_path))
        post_sha = sha256_file(pt_path)
        assert orig_sha == post_sha, "Source .pt checksum changed unexpectedly!"
        return {
            "status": "exported_onnx",
            "source_pt": str(pt_path),
            "source_sha256": orig_sha,
            "onnx_path": str(out_onnx_path),
            "onnx_size_mb": round(out_onnx_path.stat().st_size / (1024 * 1024), 3) if out_onnx_path.is_file() else 0.0,
        }
    except Exception as exc:
        return {
            "status": "onnx_export_skipped",
            "source_pt": str(pt_path),
            "source_sha256": orig_sha,
            "reason": str(exc),
        }
    finally:
        tmp_pt.unlink(missing_ok=True)


def _configure_nncase_plugin_env() -> List[str]:
    """Locate nncase_kpu / K230 target plugin DLLs and configure NNCASE_PLUGIN_PATH + Windows DLL search paths."""
    import os
    plugin_dirs: List[str] = []
    candidates: List[Path] = []
    for mod_name in ("nncase_kpu", "nncase"):
        try:
            mod = __import__(mod_name)
            mp = Path(mod.__file__).resolve().parent
            candidates.extend([mp, mp.parent])
        except Exception:
            pass
    seen = set()
    for base in candidates:
        if not base.is_dir():
            continue
        # Chỉ quét nông (không rglob toàn site-packages: rất chậm và có thể treo hàng chục phút)
        scan_dirs = [base] + [d for d in (base / "modules" / "kpu", base / "modules", base / "kpu") if d.is_dir()]
        for sd in scan_dirs:
            for pat in ("*k230*.dll", "*K230*.dll", "*k230*.so", "*K230*.so"):
                for fp in sd.glob(pat):
                    d = str(fp.parent)
                    if d not in seen:
                        seen.add(d)
                        plugin_dirs.append(d)
    if plugin_dirs:
        prev = os.environ.get("NNCASE_PLUGIN_PATH", "")
        merged = [d for d in plugin_dirs if d not in prev.split(os.pathsep)]
        if merged:
            os.environ["NNCASE_PLUGIN_PATH"] = (
                os.pathsep.join(merged) + (os.pathsep + prev if prev else "")
            )
        if hasattr(os, "add_dll_directory"):
            for d in plugin_dirs:
                try:
                    os.add_dll_directory(d)
                except Exception:
                    pass
    return plugin_dirs


def _letterbox_rgb_nchw(bgr, dst_w: int = 640, dst_h: int = 640):
    """Letterbox BGR image to RGB uint8 NCHW [1, 3, dst_h, dst_w] with pad=114 matching CanMV K230 ai2d."""
    import cv2
    import numpy as np
    h, w = bgr.shape[:2]
    r = min(float(dst_w) / max(1, w), float(dst_h) / max(1, h))
    nw, nh = int(round(w * r)), int(round(h * r))
    resized = cv2.resize(bgr, (nw, nh), interpolation=cv2.INTER_LINEAR)
    top = (dst_h - nh) // 2
    left = (dst_w - nw) // 2
    canvas = np.full((dst_h, dst_w, 3), 114, dtype=np.uint8)
    canvas[top : top + nh, left : left + nw] = resized
    rgb = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB)
    return np.ascontiguousarray(np.transpose(rgb, (2, 0, 1))[np.newaxis, :, :, :], dtype=np.uint8)


def try_compile_onnx_to_kmodel(
    onnx_path: Path,
    kmodel_path: Path,
    calib_dir: Path,
    input_width: int = 640,
    input_height: int = 640,
    calib_max: int = 64,
) -> Dict[str, Any]:
    """Compile .onnx to INT8 .kmodel using Canaan nncase + nncase-kpu with RGB letterbox calibration."""
    if not onnx_path.is_file():
        return {"status": "skipped_no_onnx", "kmodel_path": str(kmodel_path)}
    try:
        plugin_dirs = _configure_nncase_plugin_env()
        import nncase  # type: ignore
        import numpy as np
        import cv2
    except ImportError:
        return {
            "status": "nncase_not_installed",
            "message": (
                "Chưa cài đặt nncase + nncase-kpu trên môi trường hiện tại. "
                "Đã tạo sẵn file .onnx để biên dịch sang .kmodel."
            ),
            "kmodel_path": str(kmodel_path),
        }

    try:
        compile_options = nncase.CompileOptions()
        compile_options.target = "k230"
        compile_options.preprocess = True
        # CanMV K230 Sensor.RGBP888 + ai2d provides planar RGB (NCHW uint8 0..255) -> swapRB MUST be False!
        compile_options.swapRB = False
        compile_options.input_shape = [1, 3, input_height, input_width]
        compile_options.input_type = "uint8"
        compile_options.input_range = [0, 1]
        compile_options.mean = [0, 0, 0]
        compile_options.std = [1, 1, 1]
        compile_options.input_layout = "NCHW"

        compiler = nncase.Compiler(compile_options)
        with onnx_path.open("rb") as f:
            compiler.import_onnx(f.read(), nncase.ImportOptions())

        ptq_options = nncase.PTQTensorOptions()
        ptq_options.quant_type = "uint8"
        ptq_options.w_quant_type = "uint8"
        calib_imgs = []
        if calib_dir.is_dir():
            # Dùng toàn bộ ảnh train + val + test (không chỉ 16 ảnh val) để thống kê INT8 đại diện hơn
            root_imgs = calib_dir.parent
            for sub in (calib_dir.name, "train", "test"):
                d = root_imgs / sub
                if d.is_dir():
                    calib_imgs += sorted(d.glob("*.jpg")) + sorted(d.glob("*.png"))
            seen_c, uniq_c = set(), []
            for pth in calib_imgs:
                if str(pth) not in seen_c:
                    seen_c.add(str(pth))
                    uniq_c.append(pth)
            calib_imgs = uniq_c
        samples = []
        for img_p in calib_imgs:
            im = cv2.imdecode(np.fromfile(str(img_p), dtype=np.uint8), cv2.IMREAD_COLOR)
            if im is None:
                continue
            # Chuẩn hóa về đúng 640x360 như camera K230 (rồi letterbox 114) để thống kê khớp thiết bị thật
            im = cv2.resize(im, (640, 360), interpolation=cv2.INTER_AREA)
            variants = [im, cv2.flip(im, 1)]
            # Tăng cường: sáng/tối (ngoài trời nắng gắt / râm) + zoom 1.3x (drone bay thấp)
            variants.append(cv2.convertScaleAbs(im, alpha=1.0, beta=-28))
            variants.append(cv2.convertScaleAbs(im, alpha=1.0, beta=24))
            zh, zw = int(360 / 1.3), int(640 / 1.3)
            y0, x0 = (360 - zh) // 2, (640 - zw) // 2
            variants.append(cv2.resize(im[y0:y0 + zh, x0:x0 + zw], (640, 360), interpolation=cv2.INTER_LINEAR))
            for v_im in variants:
                samples.append([_letterbox_rgb_nchw(v_im, input_width, input_height)])
        if len(samples) > calib_max:
            step_c = len(samples) / float(calib_max)
            samples = [samples[int(i * step_c)] for i in range(calib_max)]
        if samples:
            ptq_options.samples_count = len(samples)
            ptq_options.set_tensor_data(samples)
            compiler.use_ptq(ptq_options)

        compiler.compile()
        kmodel_bytes = compiler.gencode_tobytes()
        kmodel_path.write_bytes(kmodel_bytes)
        return {
            "status": "compiled_kmodel",
            "kmodel_path": str(kmodel_path),
            "kmodel_size_mb": round(len(kmodel_bytes) / (1024 * 1024), 3),
            "kmodel_sha256": sha256_file(kmodel_path),
            "input_layout": "NCHW_RGB888_UINT8",
            "input_size": [input_width, input_height],
            "calib_samples": len(samples),
            "calib_images": len(calib_imgs),
            "plugin_dirs": plugin_dirs,
        }
    except Exception as exc:
        return {
            "status": "kmodel_compile_failed",
            "kmodel_path": str(kmodel_path),
            "reason": str(exc),
        }


def write_edge_deploy_config(out_dir: Path, report: Dict[str, Any]) -> Path:
    cfg = {
        "schema": "dsmart.k230.edge.deploy.v1",
        "board": "CanMV K230 Mini (Kendryte K230 Dual RISC-V C908 + 6-TOPS INT8 KPU)",
        "execution_strategy": {
            "mode": "interleaved_dual_kmodel",
            "description": (
                "Chạy car_yolo_k230.kmodel liên tục ở 30 FPS để phát hiện xe ra/vào tức thì; "
                "chạy slot_3class_yolo_k230.kmodel định kỳ mỗi 3.0 giây để cập nhật lưới ô đỗ trong RAM."
            ),
            "car_kmodel_file": "/sdcard/k230_models/car_yolo_k230.kmodel",
            "slot_3class_kmodel_file": "/sdcard/k230_models/slot_3class_yolo_k230.kmodel",
            "car_target_fps": 30,
            "slot_update_interval_sec": 3.0,
            "telemetry_push_mode": "stream_and_telemetry",
            "independent_channel_control": {
                "stream_toggle_supported": True,
                "telemetry_toggle_supported": True,
                "control_endpoint": "/api/k230/control",
            },
            "event_snapshot_interval_sec": 2.5,
        },
        "models": {
            "car_detector": {
                "classes": {0: "car"},
                "input_size": [640, 640],
                "conf_threshold": 0.32,
                "iou_threshold": 0.45,
            },
            "slot_3class_detector": {
                "classes": {0: "corner", 1: "horizontal_line", 2: "vertical_line"},
                "input_size": [640, 640],
                "conf_threshold": 0.24,
                "iou_threshold": 0.45,
            },
        },
        "web_server_telemetry_endpoint": "/api/k230/telemetry",
        "web_server_stream_push_endpoint": "/api/k230/push_frame",
        "web_server_control_endpoint": "/api/k230/control",
        "device_key": "K230-EDGE-KEY-2026",
        "export_report": report,
    }
    cfg_path = out_dir / "k230_edge_config.json"
    cfg_path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    return cfg_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Xuất 2 model YOLO sang ONNX/KMODEL cho CanMV K230 Mini Edge AI")
    parser.add_argument("--imgsz", type=int, default=640, help="Kích thước input tensor (mặc định 640)")
    parser.add_argument("--skip-onnx", action="store_true", help="Chỉ xuất cấu hình triển khai, bỏ qua bước chạy export ONNX")
    parser.add_argument("--recompile-only", action="store_true", help="Giữ nguyên file .onnx hiện có, chỉ biên dịch lại .kmodel (tập hiệu chuẩn mới)")
    parser.add_argument("--calib-max", type=int, default=64, help="Số mẫu hiệu chuẩn INT8 tối đa (mặc định 64)")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print("=" * 78)
    print("  XUẤT MÔ HÌNH EDGE AI CHO BO MẠCH CANMV K230 MINI (ONNX -> KMODEL INT8)")
    print("=" * 78)

    report: Dict[str, Any] = {"car_model": {}, "slot_3class_model": {}}
    car_onnx = OUT_DIR / "car_yolo_k230.onnx"
    slot_onnx = OUT_DIR / "slot_3class_yolo_k230.onnx"
    car_kmodel = OUT_DIR / "car_yolo_k230.kmodel"
    slot_kmodel = OUT_DIR / "slot_3class_yolo_k230.kmodel"

    if args.recompile_only:
        print("[RECOMPILE] Giữ nguyên ONNX, biên dịch lại .kmodel với tập hiệu chuẩn mở rộng...")
        report["car_model"]["kmodel"] = try_compile_onnx_to_kmodel(car_onnx, car_kmodel, CALIB_DIR, args.imgsz, args.imgsz, args.calib_max)
        print(f"      car  -> {report['car_model']['kmodel'].get('status')}")
        report["slot_3class_model"]["kmodel"] = try_compile_onnx_to_kmodel(slot_onnx, slot_kmodel, CALIB_DIR, args.imgsz, args.imgsz, args.calib_max)
        print(f"      slot -> {report['slot_3class_model']['kmodel'].get('status')}")
    elif not args.skip_onnx:
        print("[1/3] Đang xuất model Nhận diện Xe (car-baseline-85cc33d3868c.pt) sang ONNX...")
        report["car_model"]["onnx"] = export_pt_to_onnx(CAR_PT_PATH, car_onnx, imgsz=args.imgsz)
        print(f"      -> Trạng thái: {report['car_model']['onnx'].get('status')}")

        print("[2/3] Đang xuất model Ô đỗ 3 lớp (parking_slot_yolo26n_best.pt) sang ONNX...")
        report["slot_3class_model"]["onnx"] = export_pt_to_onnx(SLOT_PT_PATH, slot_onnx, imgsz=args.imgsz)
        print(f"      -> Trạng thái: {report['slot_3class_model']['onnx'].get('status')}")

        print("[3/3] Kiểm tra trình biên dịch Canaan nncase (ONNX -> .kmodel INT8)...")
        report["car_model"]["kmodel"] = try_compile_onnx_to_kmodel(car_onnx, car_kmodel, CALIB_DIR, args.imgsz, args.imgsz, args.calib_max)
        report["slot_3class_model"]["kmodel"] = try_compile_onnx_to_kmodel(slot_onnx, slot_kmodel, CALIB_DIR, args.imgsz, args.imgsz, args.calib_max)
    else:
        report["status"] = "config_only"

    cfg_path = write_edge_deploy_config(OUT_DIR, report)
    print("-" * 78)
    print(f"[HOÀN TẤT] Thư mục xuất Edge AI K230 Mini : {OUT_DIR}")
    print(f"           File cấu hình lập lịch 2 model : {cfg_path}")
    print("=" * 78)
    return 0


if __name__ == "__main__":
    import os as _os
    _os._exit(main())
