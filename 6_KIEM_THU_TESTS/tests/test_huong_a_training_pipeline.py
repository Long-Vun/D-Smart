"""Unit tests for Huong A dataset expansion, deduplication, and 3-class training path resolution."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

_THIS_FILE = Path(__file__).resolve()
ROOT = _THIS_FILE.parents[2]
for _p in (ROOT, ROOT / "4_TRAIN_VA_XUAT_MODEL", ROOT / "3_CODE_THUAT_TOAN", ROOT / "5_DATASETS"):
    if _p.exists() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import huong_a_expand_and_train as huong_a
import train_parking_slot_model as tps


class HuongATrainingPipelineTests(unittest.TestCase):
    def test_train_script_resolves_one_source_paths_and_preserves_custom_labels(self):
        ds_root = tps.resolve_dataset_root()
        weights_dir = tps.resolve_weights_dir()
        cfg_path = tps.resolve_dual_config_path()

        self.assertEqual(ds_root.resolve(), (ROOT / "5_DATASETS" / "datasets" / "fpv_parking").resolve())
        self.assertEqual(weights_dir.resolve(), (ROOT / "2_MODELS" / "weights").resolve())
        self.assertEqual(cfg_path.resolve(), (ROOT / "2_MODELS" / "dual_config.json").resolve())
        self.assertTrue((ds_root / "parking_fpv_dataset.yaml").is_file())

        with tempfile.TemporaryDirectory(prefix="ut_huong_a_prep_") as td:
            tmp_ds = Path(td)
            for sp in ("train", "val"):
                (tmp_ds / "images" / sp).mkdir(parents=True, exist_ok=True)
                (tmp_ds / "labels" / sp).mkdir(parents=True, exist_ok=True)

            stale_cache = tmp_ds / "labels" / "train.cache"
            stale_cache.write_bytes(b"stale")

            dummy_img = np.full((64, 64, 3), 128, dtype=np.uint8)
            cv2.imwrite(str(tmp_ds / "images" / "train" / "custom_001.jpg"), dummy_img)
            (tmp_ds / "labels" / "train" / "custom_001.txt").write_text(
                "0 0.500000 0.500000 0.030000 0.030000\n"
                "9 0.500000 0.500000 0.100000 0.100000\n"
                "1 1.500000 0.500000 0.100000 0.100000\n",
                encoding="utf-8",
            )
            cv2.imwrite(str(tmp_ds / "images" / "train" / "neg_001.jpg"), dummy_img)
            cv2.imwrite(str(tmp_ds / "images" / "val" / "val_001.jpg"), dummy_img)
            (tmp_ds / "labels" / "val" / "val_001.txt").write_text(
                "2 0.300000 0.400000 0.025000 0.150000\n",
                encoding="utf-8",
            )

            tps.prepare_clean_fpv_dataset(tmp_ds, reset_baseline=False)

            self.assertFalse(stale_cache.exists())
            self.assertTrue((tmp_ds / "images" / "train" / "custom_001.jpg").is_file())
            cleaned_train = (tmp_ds / "labels" / "train" / "custom_001.txt").read_text(encoding="utf-8").splitlines()
            self.assertEqual(cleaned_train, ["0 0.500000 0.500000 0.030000 0.030000"])
            self.assertTrue((tmp_ds / "labels" / "train" / "neg_001.txt").is_file())
            self.assertEqual((tmp_ds / "labels" / "train" / "neg_001.txt").read_text(encoding="utf-8"), "")
            val_lines = (tmp_ds / "labels" / "val" / "val_001.txt").read_text(encoding="utf-8").splitlines()
            self.assertEqual(val_lines, ["2 0.300000 0.400000 0.025000 0.150000"])

    def test_huong_a_extract_sharp_dedup_and_negative_split(self):
        with tempfile.TemporaryDirectory(prefix="ut_huong_a_ext_") as td:
            root = Path(td)
            pos_vid = root / "drone_lot.avi"
            neg_vid = root / "tennis_court.avi"
            ds_dir = root / "fpv_parking"

            fourcc = cv2.VideoWriter_fourcc(*"MJPG")
            w_pos = cv2.VideoWriter(str(pos_vid), fourcc, 20.0, (320, 180))
            try:
                frames = []
                for idx in range(6):
                    img = np.full((180, 320, 3), 135, dtype=np.uint8)
                    x0 = 20 + idx * 35
                    cv2.rectangle(img, (x0, 30), (x0 + 60, 140), (255, 255, 255), 3)
                    frames.append(img)
                    if idx == 1:
                        # Exact duplicate frame right after idx=1 to test dedup
                        frames.append(img.copy())
                for fr in frames:
                    w_pos.write(fr)
            finally:
                w_pos.release()

            w_neg = cv2.VideoWriter(str(neg_vid), fourcc, 20.0, (320, 180))
            try:
                for idx in range(4):
                    img = np.full((180, 320, 3), 90, dtype=np.uint8)
                    x0 = 20 + idx * 55
                    cv2.rectangle(img, (x0, 20), (x0 + 90, 160), (220, 150, 60), 4)
                    cv2.line(img, (x0, 90), (x0 + 90, 90), (255, 255, 255), 3)
                    w_neg.write(img)
            finally:
                w_neg.release()

            summary = huong_a.extract_and_prelabel_videos(
                dataset_root=ds_dir,
                pos_inputs=[str(pos_vid)],
                neg_inputs=[str(neg_vid)],
                stride_sec=0.05,
                blur_threshold=8.0,
                dedup_mad=2.5,
                val_ratio=0.25,
                prefix="testlot",
                prelabel_fn=lambda _bgr: [
                    "0 0.250000 0.300000 0.030000 0.040000",
                    "1 0.350000 0.300000 0.080000 0.030000",
                    "2 0.250000 0.500000 0.030000 0.180000",
                ],
            )

            self.assertEqual(summary["added_pos_train"] + summary["added_pos_val"], 6)
            self.assertGreaterEqual(summary["added_pos_train"], 4)
            self.assertGreaterEqual(summary["added_pos_val"], 1)
            self.assertEqual(summary["added_neg_train"] + summary["added_neg_val"], 4)
            self.assertGreaterEqual(summary["added_neg_val"], 1)

            stats = huong_a.collect_dataset_stats(ds_dir)
            self.assertEqual(stats["total_images"], 10)
            self.assertEqual(stats["splits"]["train"]["pos_images"], summary["added_pos_train"])
            self.assertEqual(stats["splits"]["train"]["neg_images"], summary["added_neg_train"])
            self.assertEqual(stats["splits"]["val"]["pos_images"], summary["added_pos_val"])
            self.assertEqual(stats["splits"]["val"]["neg_images"], summary["added_neg_val"])
            self.assertEqual(stats["splits"]["train"]["class_counts"][0], summary["added_pos_train"])
            self.assertEqual(stats["splits"]["val"]["class_counts"][2], summary["added_pos_val"])

    def test_stage_video_and_merge_staged_into_dataset(self):
        with tempfile.TemporaryDirectory(prefix="ut_huong_a_stage_") as td:
            root = Path(td)
            vid = root / "flight_a.avi"
            stage_dir = root / "staging" / "flight_a"
            ds_dir = root / "fpv_parking"

            fourcc = cv2.VideoWriter_fourcc(*"MJPG")
            w = cv2.VideoWriter(str(vid), fourcc, 20.0, (320, 180))
            try:
                for idx in range(5):
                    img = np.full((180, 320, 3), 130, dtype=np.uint8)
                    cv2.rectangle(img, (20 + idx * 40, 30), (75 + idx * 40, 140), (255, 255, 255), 3)
                    w.write(img)
            finally:
                w.release()

            cnt = huong_a.stage_video_for_labeling(
                video_path=vid,
                stage_dir=stage_dir,
                stride_sec=0.05,
                blur_threshold=8.0,
                dedup_mad=2.5,
                max_frames=10,
            )
            self.assertEqual(cnt, 5)
            lbl_files = sorted((stage_dir / "labels" / "train").glob("*.txt"))
            self.assertEqual(len(lbl_files), 5)
            # Label first 4 frames, leave 5th frame empty -> only labeled 4 merged by default
            for lf in lbl_files[:4]:
                lf.write_text("0 0.250000 0.350000 0.030000 0.040000\n", encoding="utf-8")

            m_res = huong_a.merge_staged_into_dataset([stage_dir], ds_dir, val_ratio=0.25, include_empty_as_neg=False)
            self.assertEqual(m_res["merged_train"], 3)
            self.assertEqual(m_res["merged_val"], 1)
            self.assertEqual(m_res["skipped_empty"], 1)


if __name__ == "__main__":
    unittest.main()
