#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Công cụ mở rộng dataset & fine-tune theo Hướng A cho mô hình ô đỗ 3 lớp
({0: corner, 1: horizontal_line, 2: vertical_line}) mà KHÔNG xóa dữ liệu cũ.

Các chế độ sử dụng:
1. Xem thống kê dataset hiện tại:
   python 4_TRAIN_VA_XUAT_MODEL/huong_a_expand_and_train.py --stats
2. Trích frame sắc nét, lọc trùng, tự gắn nhãn sơ bộ (hoặc ảnh negative) vào 5_DATASETS/datasets/fpv_parking:
   python 4_TRAIN_VA_XUAT_MODEL/huong_a_expand_and_train.py --extract --videos <video_hoặc_thư_mục> [--neg-videos <video_nền_sai>]
3. Mở công cụ rà soát & chỉnh tay 4 góc trên 5_DATASETS/datasets/fpv_parking:
   python 4_TRAIN_VA_XUAT_MODEL/huong_a_expand_and_train.py --label
4. Train / fine-tune + xuất .pt & .onnx vào 2_MODELS/weights/:
   python 4_TRAIN_VA_XUAT_MODEL/huong_a_expand_and_train.py --train --epochs 100 --batch 16 --device 0
"""

from __future__ import annotations

import argparse
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

import cv2
import numpy as np

_THIS_DIR = Path(__file__).resolve().parent
ROOT = _THIS_DIR.parent if (_THIS_DIR.parent / "5_DATASETS").exists() else _THIS_DIR
for _cand in (_THIS_DIR, ROOT / "3_CODE_THUAT_TOAN", ROOT / "2_MODELS", ROOT / "5_DATASETS"):
    if _cand.exists() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

DEFAULT_DATASET_ROOT = ROOT / "5_DATASETS" / "datasets" / "fpv_parking"
DEFAULT_SLOT_PT = ROOT / "2_MODELS" / "weights" / "parking_slot_yolo26n_best.pt"
VIDEO_EXTS = {".mp4", ".avi", ".mov", ".mkv", ".webm", ".m4v"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp"}


def collect_dataset_stats(dataset_root: Path = DEFAULT_DATASET_ROOT) -> Dict[str, Any]:
    """Thống kê số ảnh positive/negative và phân bố nhãn 3 lớp theo từng split train/val/test."""
    stats: Dict[str, Any] = {
        "dataset_root": str(dataset_root),
        "splits": {},
        "total_images": 0,
    }
    for sp in ("train", "val", "test"):
        img_dir = dataset_root / "images" / sp
        lbl_dir = dataset_root / "labels" / sp
        imgs = (
            sorted(
                p
                for p in img_dir.iterdir()
                if p.is_file() and p.suffix.lower() in IMAGE_EXTS
            )
            if img_dir.exists()
            else []
        )
        pos_cnt = 0
        neg_cnt = 0
        cls_counts = {0: 0, 1: 0, 2: 0}
        for img_p in imgs:
            lbl_p = lbl_dir / f"{img_p.stem}.txt"
            lines: List[str] = []
            if lbl_p.is_file():
                lines = [
                    ln.strip()
                    for ln in lbl_p.read_text(encoding="utf-8", errors="ignore").splitlines()
                    if ln.strip()
                ]
            if lines:
                pos_cnt += 1
                for ln in lines:
                    try:
                        cid = int(float(ln.split()[0]))
                        if cid in cls_counts:
                            cls_counts[cid] += 1
                    except Exception:
                        pass
            else:
                neg_cnt += 1
        stats["splits"][sp] = {
            "images": len(imgs),
            "pos_images": pos_cnt,
            "neg_images": neg_cnt,
            "class_counts": cls_counts,
        }
        stats["total_images"] += len(imgs)
    return stats


def print_dataset_stats(stats: Dict[str, Any]) -> None:
    print(f"Dataset root: {stats['dataset_root']} (Tong {stats['total_images']} anh)")
    for sp, info in stats["splits"].items():
        cc = info["class_counts"]
        print(
            f"  - {sp:<5}: {info['images']:>4} anh "
            f"(pos={info['pos_images']}, neg={info['neg_images']}) | "
            f"corner={cc[0]}, h_line={cc[1]}, v_line={cc[2]}"
        )


def _sanitize_stem(name: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_")
    return (clean or "src")[:40]


def _fit_max_1280x720(bgr: np.ndarray) -> np.ndarray:
    h, w = bgr.shape[:2]
    if w <= 1280 and h <= 720:
        return bgr
    scale = min(1280.0 / float(w), 720.0 / float(h))
    nw = max(64, int(round(w * scale)))
    nh = max(64, int(round(h * scale)))
    return cv2.resize(bgr, (nw, nh), interpolation=cv2.INTER_AREA)


def _compute_sharpness(bgr: np.ndarray) -> float:
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def _thumb_96x54(bgr: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    return cv2.resize(gray, (96, 54), interpolation=cv2.INTER_AREA).astype(np.int16)


def _collect_media_sources(raw_inputs: Iterable[str]) -> Tuple[List[Path], List[Path]]:
    videos: List[Path] = []
    images: List[Path] = []
    seen: set[Path] = set()
    for item in raw_inputs:
        p = Path(item).expanduser()
        if not p.exists():
            print(f"[CANH BAO] Khong tim thay duong dan: {p}")
            continue
        candidates = sorted(p.rglob("*")) if p.is_dir() else [p]
        for c in candidates:
            if not c.is_file():
                continue
            rc = c.resolve()
            if rc in seen:
                continue
            ext = c.suffix.lower()
            if ext in VIDEO_EXTS:
                seen.add(rc)
                videos.append(rc)
            elif ext in IMAGE_EXTS:
                seen.add(rc)
                images.append(rc)
    return videos, images


def build_yolo_prelabel_fn(
    slot_pt: Path = DEFAULT_SLOT_PT,
    conf: float = 0.35,
) -> Callable[[np.ndarray], List[str]]:
    """Tạo hàm tự gắn nhãn 3 lớp từ model hiện có (hoặc fallback Top-Hat nếu chưa có weights)."""
    if slot_pt.is_file():
        try:
            from ultralytics import YOLO

            model = YOLO(str(slot_pt))

            def _predict_lines(bgr: np.ndarray) -> List[str]:
                h, w = bgr.shape[:2]
                if h <= 0 or w <= 0:
                    return []
                res = model.predict(bgr, conf=conf, iou=0.45, save=False, verbose=False)[0]
                if res is None or res.boxes is None or len(res.boxes) == 0:
                    return []
                out: List[str] = []
                xyxy = res.boxes.xyxy.cpu().numpy()
                cls_arr = res.boxes.cls.cpu().numpy()
                for box, cid_f in zip(xyxy, cls_arr):
                    cid = int(cid_f)
                    if cid not in (0, 1, 2):
                        continue
                    x1, y1, x2, y2 = float(box[0]), float(box[1]), float(box[2]), float(box[3])
                    cx = min(max(((x1 + x2) * 0.5) / w, 0.0), 1.0)
                    cy = min(max(((y1 + y2) * 0.5) / h, 0.0), 1.0)
                    bw = min(max((x2 - x1) / w, 0.008), 1.0)
                    bh = min(max((y2 - y1) / h, 0.008), 1.0)
                    out.append(f"{cid} {cx:.6f} {cy:.6f} {bw:.6f} {bh:.6f}")
                return out

            return _predict_lines
        except Exception as exc:
            print(f"[CANH BAO] Khong nap duoc YOLO weights ({exc}), dung Top-Hat fallback.")

    from fpv_dataset_builder import FPVVideoDatasetBuilder

    helper = FPVVideoDatasetBuilder(dataset_root=DEFAULT_DATASET_ROOT, clean_existing=False)

    def _fallback_lines(bgr: np.ndarray) -> List[str]:
        return helper.auto_prelabel_frame(bgr)

    return _fallback_lines


def _extract_sharp_frames_from_video(
    video_path: Path,
    stride_sec: float,
    blur_threshold: float,
    dedup_mad: float,
    max_frames: int,
) -> List[Tuple[int, np.ndarray]]:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return []
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        if not (1.0 <= fps <= 120.0):
            fps = 30.0
        step_frames = max(1, int(round(fps * max(0.05, stride_sec))))
        selected: List[Tuple[int, np.ndarray]] = []
        last_thumb: Optional[np.ndarray] = None
        f_idx = 0
        while len(selected) < max_frames:
            if step_frames > 1 and f_idx > 0:
                for _ in range(step_frames - 1):
                    if not cap.grab():
                        return selected
                    f_idx += 1
            ret, bgr = cap.read()
            if not ret or bgr is None:
                break
            bgr_fit = _fit_max_1280x720(bgr)
            sharp = _compute_sharpness(bgr_fit)
            if sharp >= blur_threshold:
                th = _thumb_96x54(bgr_fit)
                if last_thumb is None or float(np.mean(np.abs(th - last_thumb))) >= dedup_mad:
                    selected.append((f_idx, bgr_fit))
                    last_thumb = th
            f_idx += 1
        return selected
    finally:
        cap.release()


def _imread_unicode(path: Path) -> Optional[np.ndarray]:
    if not path.is_file():
        return None
    data = np.fromfile(str(path), dtype=np.uint8)
    if data.size == 0:
        return None
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def _imwrite_unicode(path: Path, bgr: np.ndarray, quality: int = 94) -> None:
    ok, enc = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok or enc is None:
        raise RuntimeError(f"Khong ma hoa duoc JPEG cho {path}")
    path.write_bytes(enc.tobytes())


def _write_labeled_sample(
    dataset_root: Path,
    split: str,
    stem: str,
    bgr: np.ndarray,
    label_lines: List[str],
) -> None:
    img_dir = dataset_root / "images" / split
    lbl_dir = dataset_root / "labels" / split
    img_dir.mkdir(parents=True, exist_ok=True)
    lbl_dir.mkdir(parents=True, exist_ok=True)
    _imwrite_unicode(img_dir / f"{stem}.jpg", bgr, quality=94)
    content = ("\n".join(label_lines) + "\n") if label_lines else ""
    (lbl_dir / f"{stem}.txt").write_text(content, encoding="utf-8")


def _temporal_split_indices(total: int, val_ratio: float) -> int:
    if total < 4 or val_ratio <= 0.0:
        return total
    val_cnt = max(1, int(round(total * min(0.5, val_ratio))))
    return max(1, total - val_cnt)


def extract_and_prelabel_videos(
    dataset_root: Path,
    pos_inputs: List[str],
    neg_inputs: Optional[List[str]] = None,
    stride_sec: float = 0.6,
    blur_threshold: float = 40.0,
    dedup_mad: float = 4.5,
    max_frames_per_video: int = 250,
    val_ratio: float = 0.20,
    conf: float = 0.35,
    prefix: str = "custom",
    prelabel_fn: Optional[Callable[[np.ndarray], List[str]]] = None,
) -> Dict[str, int]:
    """Trích frame từ video/ảnh nguồn, tách train/val theo block thời gian và gắn nhãn sơ bộ."""
    summary = {"added_pos_train": 0, "added_pos_val": 0, "added_neg_train": 0, "added_neg_val": 0}
    clean_prefix = _sanitize_stem(prefix)

    pos_videos, pos_images = _collect_media_sources(pos_inputs)
    neg_videos, neg_images = _collect_media_sources(neg_inputs or [])

    if (pos_videos or pos_images) and prelabel_fn is None:
        prelabel_fn = build_yolo_prelabel_fn(DEFAULT_SLOT_PT, conf=conf)

    for v_path in pos_videos:
        v_tag = _sanitize_stem(v_path.stem)
        samples = _extract_sharp_frames_from_video(
            v_path, stride_sec, blur_threshold, dedup_mad, max_frames_per_video
        )
        cut = _temporal_split_indices(len(samples), val_ratio)
        for pos_i, (f_idx, bgr) in enumerate(samples):
            split = "train" if pos_i < cut else "val"
            stem = f"{clean_prefix}_{v_tag}_f{f_idx:05d}"
            lines = prelabel_fn(bgr) if prelabel_fn is not None else []
            _write_labeled_sample(dataset_root, split, stem, bgr, lines)
            summary[f"added_pos_{split}"] += 1

    if pos_images:
        img_samples: List[Tuple[Path, np.ndarray]] = []
        for im_p in pos_images:
            bgr = _imread_unicode(im_p)
            if bgr is not None:
                bgr_fit = _fit_max_1280x720(bgr)
                if _compute_sharpness(bgr_fit) >= blur_threshold:
                    img_samples.append((im_p, bgr_fit))
        cut = _temporal_split_indices(len(img_samples), val_ratio)
        for idx_i, (im_p, bgr_fit) in enumerate(img_samples):
            split = "train" if idx_i < cut else "val"
            stem = f"{clean_prefix}_img_{_sanitize_stem(im_p.stem)}"
            lines = prelabel_fn(bgr_fit) if prelabel_fn is not None else []
            _write_labeled_sample(dataset_root, split, stem, bgr_fit, lines)
            summary[f"added_pos_{split}"] += 1

    neg_blur = min(blur_threshold, max(2.0, blur_threshold * 0.35))
    for nv_path in neg_videos:
        nv_tag = _sanitize_stem(nv_path.stem)
        samples = _extract_sharp_frames_from_video(
            nv_path, stride_sec, neg_blur, dedup_mad, max(20, max_frames_per_video // 2)
        )
        cut = _temporal_split_indices(len(samples), val_ratio)
        for pos_i, (f_idx, bgr) in enumerate(samples):
            split = "train" if pos_i < cut else "val"
            stem = f"{clean_prefix}_neg_{nv_tag}_f{f_idx:05d}"
            _write_labeled_sample(dataset_root, split, stem, bgr, [])
            summary[f"added_neg_{split}"] += 1

    if neg_images:
        n_cut = _temporal_split_indices(len(neg_images), val_ratio)
        for idx_i, im_p in enumerate(neg_images):
            bgr = _imread_unicode(im_p)
            if bgr is None:
                continue
            bgr_fit = _fit_max_1280x720(bgr)
            split = "train" if idx_i < n_cut else "val"
            stem = f"{clean_prefix}_negimg_{_sanitize_stem(im_p.stem)}"
            _write_labeled_sample(dataset_root, split, stem, bgr_fit, [])
            summary[f"added_neg_{split}"] += 1

    return summary


def stage_video_for_labeling(
    video_path: Path,
    stage_dir: Path,
    stride_sec: float = 0.7,
    blur_threshold: float = 40.0,
    dedup_mad: float = 4.5,
    max_frames: int = 80,
    prefix: str = "",
) -> int:
    """Trích frame tuần tự từ 1 video duy nhất vào stage_dir để gán nhãn Optical Flow [A] mượt."""
    v_path = Path(video_path).expanduser()
    if not v_path.is_file():
        raise FileNotFoundError(f"Khong tim thay video staging: {v_path}")
    samples = _extract_sharp_frames_from_video(
        v_path, stride_sec, blur_threshold, dedup_mad, max_frames
    )
    tag = _sanitize_stem(prefix) if prefix else _sanitize_stem(v_path.stem)
    img_dir = stage_dir / "images" / "train"
    lbl_dir = stage_dir / "labels" / "train"
    img_dir.mkdir(parents=True, exist_ok=True)
    lbl_dir.mkdir(parents=True, exist_ok=True)
    for f_idx, bgr in samples:
        stem = f"{tag}_f{f_idx:05d}"
        _imwrite_unicode(img_dir / f"{stem}.jpg", bgr, quality=94)
        lbl_p = lbl_dir / f"{stem}.txt"
        if not lbl_p.exists():
            lbl_p.write_text("", encoding="utf-8")
    return len(samples)


def merge_staged_into_dataset(
    stage_dirs: List[Path],
    dataset_root: Path,
    val_ratio: float = 0.20,
    include_empty_as_neg: bool = False,
) -> Dict[str, int]:
    """Gộp các ảnh đã gán nhãn từ thư mục staging vào dataset chính mà không xóa dữ liệu cũ."""
    summary = {"merged_train": 0, "merged_val": 0, "skipped_empty": 0}
    for s_dir in stage_dirs:
        s_path = Path(s_dir).expanduser()
        img_root = s_path / "images"
        lbl_root = s_path / "labels"
        if not img_root.exists():
            continue
        imgs = sorted(
            p for p in img_root.rglob("*")
            if p.is_file() and p.suffix.lower() in IMAGE_EXTS
        )
        eligible: List[Tuple[Path, str]] = []
        stage_tag = _sanitize_stem(s_path.name)
        for img_p in imgs:
            rel_parent = img_p.parent.relative_to(img_root)
            lbl_p = lbl_root / rel_parent / f"{img_p.stem}.txt"
            if not lbl_p.is_file() and lbl_root.exists():
                lbl_cands = list(lbl_root.rglob(f"{img_p.stem}.txt"))
                if lbl_cands:
                    lbl_p = lbl_cands[0]
            lines: List[str] = []
            if lbl_p.is_file():
                for ln in lbl_p.read_text(encoding="utf-8", errors="ignore").splitlines():
                    parts = ln.strip().split()
                    if len(parts) < 5:
                        continue
                    try:
                        cid = int(float(parts[0]))
                        cx, cy, bw, bh = (float(parts[1]), float(parts[2]), float(parts[3]), float(parts[4]))
                    except ValueError:
                        continue
                    if cid in (0, 1, 2) and 0.0 <= cx <= 1.0 and 0.0 <= cy <= 1.0 and 0.002 <= bw <= 1.0 and 0.002 <= bh <= 1.0:
                        lines.append(f"{cid} {cx:.6f} {cy:.6f} {bw:.6f} {bh:.6f}")
            if lines or include_empty_as_neg:
                eligible.append((img_p, ("\n".join(lines) + "\n") if lines else ""))
            else:
                summary["skipped_empty"] += 1
        cut = _temporal_split_indices(len(eligible), val_ratio)
        for idx_i, (img_p, lbl_txt) in enumerate(eligible):
            split = "train" if idx_i < cut else "val"
            out_stem = f"stg_{stage_tag}_{_sanitize_stem(img_p.stem)}"
            out_img_dir = dataset_root / "images" / split
            out_lbl_dir = dataset_root / "labels" / split
            out_img_dir.mkdir(parents=True, exist_ok=True)
            out_lbl_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(img_p, out_img_dir / f"{out_stem}{img_p.suffix.lower()}")
            (out_lbl_dir / f"{out_stem}.txt").write_text(lbl_txt, encoding="utf-8")
            summary[f"merged_{split}"] += 1
    return summary


def _load_quads_from_yolo_file(txt_path: Path, w: int, h: int) -> List[np.ndarray]:
    """Đọc các tứ giác 4 góc từ file nhãn YOLO 3 lớp (4 corner + 4 edge mỗi ô)."""
    lines = [ln.strip().split() for ln in txt_path.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip()]
    quads: List[np.ndarray] = []
    i = 0
    while i + 7 < len(lines):
        if all(int(float(lines[i + k][0])) == 0 for k in range(4)):
            q = np.array(
                [[float(lines[i + k][1]) * w, float(lines[i + k][2]) * h] for k in range(4)],
                dtype=np.float32,
            )
            quads.append(q)
            i += 8
        else:
            i += 1
    return quads


def _quads_to_3class_yolo_lines(quads: List[np.ndarray], img_w: int, img_h: int) -> List[str]:
    """Sinh nhãn YOLO 3 lớp chuẩn đồng nhất với CLEAN_POS_LABELS (gồm cả đường xiên)."""
    lines: List[str] = []
    for q in quads:
        for px, py in q:
            cx = min(max(float(px) / img_w, 0.0), 1.0)
            cy = min(max(float(py) / img_h, 0.0), 1.0)
            lines.append(f"0 {cx:.6f} {cy:.6f} 0.038000 0.050000")
        edges = [(q[0], q[1]), (q[1], q[2]), (q[2], q[3]), (q[3], q[0])]
        for p1, p2 in edges:
            dx = abs(float(p2[0]) - float(p1[0]))
            dy = abs(float(p2[1]) - float(p1[1]))
            cx = min(max(0.5 * (float(p1[0]) + float(p2[0])) / img_w, 0.0), 1.0)
            cy = min(max(0.5 * (float(p1[1]) + float(p2[1])) / img_h, 0.0), 1.0)
            if dx >= dy:
                cls_id = 1
                bw = min(max(dx / img_w + 0.012, 0.040), 1.0)
                bh = min(max(dy / img_h + 0.012, 0.040), 1.0)
            else:
                cls_id = 2
                bw = min(max(dx / img_w + 0.012, 0.038), 1.0)
                bh = min(max(dy / img_h + 0.012, 0.040), 1.0)
            lines.append(f"{cls_id} {cx:.6f} {cy:.6f} {bw:.6f} {bh:.6f}")
    return lines


def _orb_step_homography(det: Any, bf: Any, ga: np.ndarray, gb: np.ndarray) -> Optional[np.ndarray]:
    kp1, d1 = det.detectAndCompute(ga, None)
    kp2, d2 = det.detectAndCompute(gb, None)
    if d1 is None or d2 is None or len(kp1) < 20 or len(kp2) < 20:
        return None
    matches = bf.knnMatch(d1, d2, k=2)
    good = [pair[0] for pair in matches if len(pair) == 2 and pair[0].distance < 0.78 * pair[1].distance]
    if len(good) < 20:
        return None
    src = np.float32([kp1[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
    dst = np.float32([kp2[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
    H, mask = cv2.findHomography(src, dst, cv2.RANSAC, 4.0)
    if H is None or mask is None:
        return None
    inl = int(mask.sum())
    ratio = float(inl) / float(len(good))
    det2 = float(np.linalg.det(H[:2, :2]))
    if inl < 25 or ratio < 0.30 or not (0.85 <= det2 <= 1.18):
        return None
    return H


def propagate_anchor_quads_orb(
    video_path: Path,
    anchor_frame: int,
    anchor_label: Path,
    dataset_root: Path,
    prefix: str = "orb",
    step: int = 2,
    blur_threshold: float = 30.0,
    dedup_mad: float = 2.0,
    max_frames: int = 80,
) -> Dict[str, int]:
    """Bám dày ORB+RANSAC xuôi/ngược từ 1 khung neo chuẩn và sinh nhãn sạch vào dataset."""
    v_path = Path(video_path).expanduser()
    lbl_path = Path(anchor_label).expanduser()
    if not v_path.is_file():
        raise FileNotFoundError(f"Khong tim thay video: {v_path}")
    if not lbl_path.is_file():
        raise FileNotFoundError(f"Khong tim thay nhan khung neo: {lbl_path}")

    cap = cv2.VideoCapture(str(v_path))
    if not cap.isOpened():
        raise RuntimeError(f"Khong mo duoc video: {v_path}")
    frames: List[np.ndarray] = []
    try:
        while True:
            ret, bgr = cap.read()
            if not ret or bgr is None:
                break
            frames.append(_fit_max_1280x720(bgr))
    finally:
        cap.release()

    if not frames or not (0 <= anchor_frame < len(frames)):
        raise ValueError(f"anchor_frame={anchor_frame} nam ngoai pham vi 0..{max(0, len(frames) - 1)}")

    h, w = frames[anchor_frame].shape[:2]
    anchor_quads = _load_quads_from_yolo_file(lbl_path, w, h)
    if not anchor_quads:
        raise ValueError(f"Khong doc duoc tu giac nao trong {lbl_path}")
    anchor_areas = [max(100.0, float(cv2.contourArea(q))) for q in anchor_quads]

    det = cv2.ORB_create(nfeatures=2500)
    bf = cv2.BFMatcher(cv2.NORM_HAMMING)
    grays = [cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY) for fr in frames]

    homographies: Dict[int, np.ndarray] = {anchor_frame: np.eye(3, dtype=np.float64)}
    for direction in (-1, 1):
        cur_H = np.eye(3, dtype=np.float64)
        prev_idx = anchor_frame
        idx = anchor_frame + direction * step
        while 0 <= idx < len(frames):
            H_step = _orb_step_homography(det, bf, grays[prev_idx], grays[idx])
            if H_step is None:
                break
            cur_H = H_step @ cur_H
            homographies[idx] = cur_H
            prev_idx = idx
            idx += direction * step

    clean_prefix = _sanitize_stem(prefix)
    summary = {"orb_train": 0, "orb_val": 0, "cropped_frames": 0, "tracked_frames": len(homographies)}
    last_thumb: Optional[np.ndarray] = None
    kept_idx = 0
    full_min_quads = max(1, int(round(0.80 * len(anchor_quads))))

    for f_idx in sorted(homographies.keys()):
        if kept_idx >= max_frames:
            break
        if f_idx != anchor_frame and ((f_idx - anchor_frame) % max(2, step * 2) != 0):
            continue
        bgr = frames[f_idx]
        if f_idx != anchor_frame and _compute_sharpness(bgr) < blur_threshold:
            continue
        th = _thumb_96x54(bgr)
        if f_idx != anchor_frame and last_thumb is not None and float(np.mean(np.abs(th - last_thumb))) < dedup_mad:
            continue

        g = grays[f_idx]
        col_mean = g.mean(axis=0)
        nz = np.where(col_mean > 12.0)[0]
        ax0 = int(nz[0]) if len(nz) > 32 else 0
        ax1 = int(nz[-1]) if len(nz) > 32 else (w - 1)

        H = homographies[f_idx]
        valid_quads: List[np.ndarray] = []
        for q, anc_area in zip(anchor_quads, anchor_areas):
            tp = cv2.perspectiveTransform(q.reshape(-1, 1, 2), H).reshape(-1, 2)
            area = float(cv2.contourArea(tp.astype(np.float32)))
            if (
                np.all(tp[:, 0] >= ax0 + 6.0)
                and np.all(tp[:, 0] <= ax1 - 6.0)
                and np.all(tp[:, 1] >= 4.0)
                and np.all(tp[:, 1] <= h - 4.0)
                and 0.45 * anc_area <= area <= 2.20 * anc_area
            ):
                valid_quads.append(tp.astype(np.float32))

        out_bgr = bgr
        out_quads = valid_quads
        if len(valid_quads) >= full_min_quads:
            pass
        elif len(valid_quads) >= 8:
            min_qx = float(min(np.min(q[:, 0]) for q in valid_quads))
            max_qx = float(max(np.max(q[:, 0]) for q in valid_quads))
            cx0 = max(ax0, int(math.floor(min_qx - 28.0)))
            cx1 = min(ax1 + 1, int(math.ceil(max_qx + 28.0)))
            if (cx1 - cx0) < 240:
                continue
            out_bgr = bgr[:, cx0:cx1]
            out_quads = [q - np.array([cx0, 0.0], dtype=np.float32) for q in valid_quads]
            summary["cropped_frames"] += 1
        else:
            continue

        oh, ow = out_bgr.shape[:2]
        yolo_lines = _quads_to_3class_yolo_lines(out_quads, ow, oh)
        split = "val" if (f_idx != anchor_frame and kept_idx % 5 == 4) else "train"
        stem = f"{clean_prefix}_f{f_idx:05d}"
        _write_labeled_sample(dataset_root, split, stem, out_bgr, yolo_lines)
        summary[f"orb_{split}"] += 1
        last_thumb = th
        kept_idx += 1

    return summary


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Mở rộng dữ liệu & fine-tune theo Hướng A cho model ô đỗ 3 lớp."
    )
    parser.add_argument("--dataset-dir", type=str, default=str(DEFAULT_DATASET_ROOT))
    parser.add_argument("--stats", action="store_true", help="In thống kê dataset hiện tại")
    parser.add_argument("--extract", action="store_true", help="Trích frame & tự gắn nhãn sơ bộ vào dataset")
    parser.add_argument("--stage-video", type=str, default="", help="Trích tuần tự 1 video vào thư mục staging để gán nhãn [A]")
    parser.add_argument("--stage-dir", type=str, default="", help="Thư mục staging đầu ra cho --stage-video")
    parser.add_argument("--merge-from", nargs="+", default=[], help="Gộp các thư mục staging đã gán nhãn vào dataset chính")
    parser.add_argument("--include-empty-as-neg", action="store_true", help="Khi merge, giữ cả ảnh chưa gắn nhãn làm ảnh negative")
    parser.add_argument("--propagate-anchor", action="store_true", help="Bám dày ORB+RANSAC từ 1 khung neo chuẩn và ghi thẳng vào dataset")
    parser.add_argument("--video", type=str, default="", help="Đường dẫn video cho --propagate-anchor")
    parser.add_argument("--anchor-frame", type=int, default=0, help="Chỉ số frame của khung neo chuẩn")
    parser.add_argument("--anchor-label", type=str, default="", help="File .txt nhãn khung neo chuẩn")
    parser.add_argument("--label", action="store_true", help="Mở giao diện rà soát & chấm 4 góc quick_label_fpv")
    parser.add_argument("--train", action="store_true", help="Huấn luyện fine-tune & xuất .pt/.onnx")

    parser.add_argument("--videos", nargs="+", default=[], help="Video/thư mục bãi xe cần trích frame")
    parser.add_argument("--neg-videos", nargs="+", default=[], help="Video/ảnh nền không phải bãi xe (negative)")
    parser.add_argument("--stride-sec", type=float, default=0.6)
    parser.add_argument("--blur-threshold", type=float, default=40.0)
    parser.add_argument("--dedup-mad", type=float, default=4.5)
    parser.add_argument("--max-frames", type=int, default=250)
    parser.add_argument("--val-ratio", type=float, default=0.20)
    parser.add_argument("--conf", type=float, default=0.35)
    parser.add_argument("--prefix", type=str, default="custom")

    parser.add_argument("--epochs", type=int, default=100)
    parser.add_argument("--imgsz", type=int, default=640)
    parser.add_argument("--batch", type=int, default=16)
    parser.add_argument("--device", type=str, default="0")
    args = parser.parse_args()

    dataset_root = Path(args.dataset_dir)
    has_action = bool(args.extract or args.stage_video or args.merge_from or args.propagate_anchor or args.label or args.train)
    if args.stats or not has_action:
        print_dataset_stats(collect_dataset_stats(dataset_root))
        if not has_action:
            return 0

    if args.stage_video:
        v_p = Path(args.stage_video)
        s_dir = Path(args.stage_dir) if args.stage_dir else (ROOT / "5_DATASETS" / "staging_bay_test" / _sanitize_stem(v_p.stem))
        cnt = stage_video_for_labeling(
            video_path=v_p,
            stage_dir=s_dir,
            stride_sec=args.stride_sec,
            blur_threshold=args.blur_threshold,
            dedup_mad=args.dedup_mad,
            max_frames=args.max_frames,
            prefix=(args.prefix if args.prefix != "custom" else ""),
        )
        print(f"[STAGE XONG] {cnt} frame sac net -> {s_dir}")

    if args.extract:
        if not args.videos and not args.neg_videos:
            print("[LOI] Can truyen --videos <duong_dan> (hoac --neg-videos) khi dung --extract.")
            return 2
        res = extract_and_prelabel_videos(
            dataset_root=dataset_root,
            pos_inputs=args.videos,
            neg_inputs=args.neg_videos,
            stride_sec=args.stride_sec,
            blur_threshold=args.blur_threshold,
            dedup_mad=args.dedup_mad,
            max_frames_per_video=args.max_frames,
            val_ratio=args.val_ratio,
            conf=args.conf,
            prefix=args.prefix,
        )
        print(
            "[EXTRACT XONG] "
            f"+pos(train={res['added_pos_train']}, val={res['added_pos_val']}), "
            f"+neg(train={res['added_neg_train']}, val={res['added_neg_val']})"
        )
        print_dataset_stats(collect_dataset_stats(dataset_root))

    if args.merge_from:
        m_res = merge_staged_into_dataset(
            stage_dirs=[Path(x) for x in args.merge_from],
            dataset_root=dataset_root,
            val_ratio=args.val_ratio,
            include_empty_as_neg=args.include_empty_as_neg,
        )
        print(
            "[MERGE XONG] "
            f"+train={m_res['merged_train']}, +val={m_res['merged_val']}, "
            f"skipped_empty={m_res['skipped_empty']}"
        )
        print_dataset_stats(collect_dataset_stats(dataset_root))

    if args.propagate_anchor:
        if not args.video or not args.anchor_label:
            print("[LOI] Can truyen --video va --anchor-label khi dung --propagate-anchor.")
            return 2
        o_res = propagate_anchor_quads_orb(
            video_path=Path(args.video),
            anchor_frame=args.anchor_frame,
            anchor_label=Path(args.anchor_label),
            dataset_root=dataset_root,
            prefix=args.prefix if args.prefix != "custom" else "orb",
            blur_threshold=args.blur_threshold,
            dedup_mad=args.dedup_mad,
            max_frames=args.max_frames,
        )
        print(
            "[ORB PROPAGATE XONG] "
            f"tracked={o_res['tracked_frames']} | +train={o_res['orb_train']}, "
            f"+val={o_res['orb_val']}, cropped={o_res['cropped_frames']}"
        )
        print_dataset_stats(collect_dataset_stats(dataset_root))

    if args.label:
        from quick_label_fpv import FPVQuickLabelerApp

        app = FPVQuickLabelerApp(dataset_dir=str(dataset_root))
        app.win.mainloop()

    if args.train:
        cmd = [
            sys.executable,
            str(_THIS_DIR / "train_parking_slot_model.py"),
            "--force-train",
            "--export-onnx",
            "--epochs",
            str(args.epochs),
            "--imgsz",
            str(args.imgsz),
            "--batch",
            str(args.batch),
            "--device",
            str(args.device),
        ]
        print("[RUN]", " ".join(cmd))
        return subprocess.call(cmd)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
