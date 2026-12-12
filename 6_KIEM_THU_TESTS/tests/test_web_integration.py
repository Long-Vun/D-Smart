"""Comprehensive unit & integration tests for D-SMART-PARK-WEB integration layer."""
from __future__ import annotations

import csv
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

import cv2
import numpy as np

_this_file = Path(__file__).resolve()
_candidates = [_this_file.parents[2], _this_file.parents[1], Path.cwd(), Path.cwd().parent]
ROOT = _this_file.parents[1]
for _c in _candidates:
    if (_c / "3_CODE_THUAT_TOAN").exists() or (_c / "2_MODELS").exists():
        ROOT = _c
        break

for _p in [
    ROOT,
    ROOT / "3_CODE_THUAT_TOAN",
    ROOT / "6_KIEM_THU_TESTS",
    ROOT / "1_MO_WEB",
    ROOT / "2_MODELS",
    ROOT / "4_TRAIN_VA_XUAT_MODEL",
    ROOT / "5_DATASETS",
]:
    if _p.exists() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from config_and_types import ParkingSpotResult
from configure_dual import validate_selected_slot_weight
from dual_pipeline import DualParkingPipeline
from vehicle_detector import CAR_SHA256, CAR_WEIGHT
from verify_preserved import verify
from web_integration_service import (
    TransactionalConfigManager,
    WebDualStreamManager,
    check_permission,
    export_synchronized_bundle,
    format_review_packet_for_ui,
    is_packet_valid_for_display,
    sanitize_source_url,
    validate_safe_source_path,
)


class DummySlotDetector:
    def __init__(self, spots=None, mode="yolo", fail=False, delay_s=0.0):
        self.spots = spots or []
        self.mode = mode
        self.fail = fail
        self.delay_s = delay_s
        self.sha256 = "slot-sha256-mock" if mode == "yolo" else None

    def load(self):
        if self.fail:
            raise RuntimeError("Slot branch failed to load")

    def predict(self, frame):
        if self.delay_s > 0:
            time.sleep(self.delay_s)
        if self.fail:
            raise RuntimeError("Slot branch runtime failure")
        return self.spots, "mock-slot-summary"


class DummyCarDetector:
    def __init__(self, cars=None, fail=False, delay_s=0.0):
        self.cars = cars or []
        self.fail = fail
        self.delay_s = delay_s
        self.sha256 = CAR_SHA256

    def load(self):
        if self.fail:
            raise RuntimeError("Car branch failed to load")

    def predict(self, frame):
        if self.delay_s > 0:
            time.sleep(self.delay_s)
        if self.fail:
            raise RuntimeError("Car branch runtime failure")
        return self.cars


def make_spot(points=None):
    pts = points or [(10, 10), (70, 10), (70, 70), (10, 70)]
    return ParkingSpotResult(True, "source", 4, pts, None, 2, 2, 0.92, "valid_4_of_4")


def make_car(idx=0, bbox=None):
    b = bbox or [15.0, 15.0, 55.0, 55.0]
    return {
        "vehicle_index": idx,
        "class_id": 0,
        "class_name": "car",
        "confidence": 0.88,
        "bbox_xyxy": b,
        "center_xy": [(b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0],
    }


class WebIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.zeros((120, 160, 3), dtype=np.uint8)
        self.admin_user = {"authenticated": True, "username": "admin1", "role": "admin"}
        self.viewer_user = {"authenticated": True, "username": "operator1", "role": "viewer"}

    def test_preserved_files_and_car_weight_untouched(self):
        report = verify()
        self.assertEqual(report["car_model"]["sha256"], CAR_SHA256)
        self.assertEqual(len(report["original_files"]), 7)

    def test_configure_dual_rejects_car_baseline_as_slot_weight(self):
        with self.assertRaisesRegex(ValueError, "car-baseline-85cc33d3868c.pt"):
            validate_selected_slot_weight(str(CAR_WEIGHT))

    def test_ui_formatter_honest_review_semantics_and_ambiguous_flag(self):
        pipeline = DualParkingPipeline(
            DummySlotDetector([make_spot(), make_spot([(12, 12), (72, 12), (72, 72), (12, 72)])], mode="yolo"),
            DummyCarDetector([make_car()]),
        )
        raw = pipeline.process_frame(self.frame, 5, 250.0, stream_id="cam-1")
        ui = format_review_packet_for_ui(raw)

        self.assertEqual(ui["schema"], "dsmart.dual.review.v1")
        self.assertFalse(ui["alerting_enabled"])
        self.assertEqual(ui["alerts"], [])
        self.assertIsNone(ui["cards"]["occupied_confirmed"]["value"])
        self.assertEqual(ui["cards"]["occupied_confirmed"]["display"], "Chưa xác nhận")
        self.assertIsNone(ui["cards"]["free_confirmed"]["value"])
        self.assertEqual(ui["cards"]["free_confirmed"]["display"], "Chưa xác nhận")
        self.assertEqual(ui["cards"]["vehicles"]["value"], 1)
        self.assertEqual(ui["cards"]["visible_slots"]["value"], 2)
        self.assertTrue(all(s["occupancy"] == "unknown" for s in ui["slots"]))
        self.assertTrue(all(s["needs_inspection"] for s in ui["slots"]))
        self.assertTrue(all("Cần kiểm tra" in s["badges"] for s in ui["slots"]))

    def test_ui_formatter_geometry_banner_and_degraded_branch(self):
        pipeline = DualParkingPipeline(
            DummySlotDetector([make_spot()], mode="geometry"),
            DummyCarDetector(fail=True),
        )
        raw = pipeline.process_frame(self.frame, 1, 33.3, stream_id="cam-geo")
        ui = format_review_packet_for_ui(raw)

        self.assertEqual(ui["status"], "degraded")
        self.assertEqual(ui["slot_mode_banner"], "Ô đỗ: hình học, chưa dùng YOLO")
        self.assertFalse(ui["slot_yolo_active"])
        self.assertIsNone(ui["cards"]["vehicles"]["value"])
        self.assertEqual(ui["cards"]["vehicles"]["display"], "Lỗi nhánh")
        self.assertEqual(ui["cards"]["visible_slots"]["value"], 1)

    def test_rtsp_and_url_credential_sanitization(self):
        raw_rtsp = "rtsp://camera_admin:SuperSecret123!@192.168.1.50:554/Streaming/Channels/101?token=abcdef&channel=1"
        cleaned = sanitize_source_url(raw_rtsp)
        self.assertNotIn("SuperSecret123!", cleaned)
        self.assertNotIn("abcdef", cleaned)
        self.assertIn("rtsp://***:***@192.168.1.50:554/Streaming/Channels/101", cleaned)
        self.assertIn("token=%2A%2A%2A", cleaned)

    def test_source_path_validation_blocks_traversal_and_protected_files(self):
        with self.assertRaises(PermissionError):
            validate_safe_source_path("../../../etc/passwd")
        with self.assertRaises(PermissionError):
            validate_safe_source_path(ROOT / "preservation_manifest.json")
        with self.assertRaises(PermissionError):
            validate_safe_source_path(CAR_WEIGHT)

        kind, url = validate_safe_source_path("rtsp://user:pass@10.0.0.2:554/live")
        self.assertEqual(kind, "stream_url")

    def test_rbac_permission_checks(self):
        with self.assertRaises(PermissionError):
            check_permission(None, "view_stream")
        with self.assertRaises(PermissionError):
            check_permission({"authenticated": False, "role": "admin"}, "view_stream")

        check_permission(self.viewer_user, "view_stream")
        check_permission(self.viewer_user, "export_report")
        with self.assertRaises(PermissionError):
            check_permission(self.viewer_user, "update_config")

        check_permission(self.admin_user, "update_config")

    def test_transactional_config_update_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "dual_config.json"
            initial_cfg = {
                "car_weights": str(CAR_WEIGHT),
                "car_conf": 0.35,
                "car_imgsz": 640,
                "slot_mode": "geometry",
                "slot_weights": None,
                "slot_conf": 0.30,
                "device": "cpu",
            }
            cfg_path.write_text(json.dumps(initial_cfg), encoding="utf-8")

            mgr = TransactionalConfigManager(
                config_path=cfg_path,
                pipeline_Builder=lambda c: DualParkingPipeline(
                    DummySlotDetector(mode=c["slot_mode"]),
                    DummyCarDetector(),
                ),
            )

            with self.assertRaisesRegex(ValueError, "car-baseline-85cc33d3868c.pt"):
                mgr.update_config(
                    {"slot_mode": "yolo", "slot_weights": str(CAR_WEIGHT)},
                    user_context=self.admin_user,
                )
            saved = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["slot_mode"], "geometry")
            self.assertIsNone(saved["slot_weights"])

            res = mgr.update_config({"slot_conf": 0.40}, user_context=self.admin_user)
            self.assertEqual(res["status"], "updated")
            self.assertAlmostEqual(res["config"]["slot_conf"], 0.40)

    def test_live_stream_bounded_queue_drops_old_frames_and_prevents_double_start(self):
        pipeline = DualParkingPipeline(
            DummySlotDetector([make_spot()], delay_s=0.06),
            DummyCarDetector([make_car()]),
        )
        mgr = WebDualStreamManager(pipeline=pipeline)
        start1 = mgr.start_live_session("rtsp://admin:secret@192.168.1.10/live", user_context=self.viewer_user)
        start2 = mgr.start_live_session("rtsp://admin:secret@192.168.1.10/live", user_context=self.viewer_user)
        self.assertEqual(start1["status"], "started")
        self.assertEqual(start2["status"], "already_running")
        self.assertEqual(start1["stream_id"], start2["stream_id"])
        self.assertNotIn("secret", start1["source"])

        for fid in range(1, 7):
            mgr.submit_live_frame(self.frame, fid, fid * 40.0)
            if fid == 1:
                time.sleep(0.015)

        self.assertTrue(mgr.wait_for_live_idle(timeout=3.0))
        latest = mgr.get_latest_synchronized_packet()
        self.assertIsNotNone(latest)
        self.assertEqual(latest["frame_id"], 6)
        self.assertGreaterEqual(latest["telemetry"]["dropped_frames"], 3)

        stale = mgr.submit_live_frame(self.frame, 2, 80.0)
        self.assertFalse(stale["queued"])
        self.assertEqual(stale["reason"], "stale_frame_id")

        logout_res = mgr.on_user_logout()
        self.assertEqual(logout_res["status"], "stopped")
        self.assertTrue(logout_res["session_cleared"])
        self.assertIsNone(mgr.get_latest_synchronized_packet())

    def test_offline_video_seek_and_synchronized_export_csv_formula_escaping(self):
        pipeline = DualParkingPipeline(
            DummySlotDetector([make_spot()]),
            DummyCarDetector([make_car()]),
        )
        mgr = WebDualStreamManager(pipeline=pipeline)
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            vid_path = d / "sample.avi"
            writer = cv2.VideoWriter(str(vid_path), cv2.VideoWriter_fourcc(*"MJPG"), 10.0, (160, 120))
            for i in range(5):
                writer.write(np.full((120, 160, 3), i * 30, dtype=np.uint8))
            writer.release()

            report = mgr.run_offline_video_review(
                vid_path,
                d / "review_out",
                stride=2,
                allowed_roots=[d],
                user_context=self.viewer_user,
            )
            self.assertEqual(report["frames_processed"], 3)
            self.assertFalse(report["occupancy_confirmed"])
            self.assertFalse(report["alerts_enabled"])

            old_stream_id = report["stream_id"]
            seek_info = mgr.seek_offline(target_frame_id=10)
            self.assertNotEqual(seek_info["stream_id"], old_stream_id)
            self.assertFalse(
                is_packet_valid_for_display(
                    {"schema": "dsmart.dual.review.v1", "stream_id": old_stream_id, "frame_id": 11},
                    expected_stream_id=seek_info["stream_id"],
                )
            )

            ui_pkt = mgr.process_offline_frame(self.frame, 10, 1000.0, expected_stream_id=seek_info["stream_id"])
            ui_pkt["raw_packet"]["stream_id"] = "=CMD|' /C calc'!A0"
            bundle = export_synchronized_bundle(
                self.frame,
                ui_pkt["raw_packet"],
                d / "export_bundle",
                source_label="=HYPERLINK(\"http://evil.tld\")",
            )
            self.assertTrue(Path(bundle["jpeg_path"]).is_file())
            self.assertTrue(Path(bundle["json_path"]).is_file())
            self.assertTrue(Path(bundle["csv_path"]).is_file())

            raw_bytes = Path(bundle["csv_path"]).read_bytes()
            self.assertTrue(raw_bytes.startswith(b"\xef\xbb\xbf"))
            with Path(bundle["csv_path"]).open("r", encoding="utf-8-sig") as f:
                rows = list(csv.reader(f))
            self.assertTrue(rows[1][0].startswith("'=CMD"))
            self.assertTrue(rows[1][3].startswith("'=HYPERLINK"))
            self.assertEqual(rows[1][8], "unknown")
            self.assertEqual(rows[1][9], "Chưa xác nhận")



    def test_apv_video_stream_and_offline_review(self):
        from web_integration_service import APVStreamCapture, open_video_capture_optimized
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            apv_path = d / "fpv_flight_01.apv"
            # Build a synthetic .apv stream with APV header + 4 JPEG frames
            chunks = [b"APV\x00FPS=60\x00\x00"]
            for i in range(4):
                img = np.full((100, 120, 3), 40 + i * 35, dtype=np.uint8)
                ok, buf = cv2.imencode(".jpg", img)
                self.assertTrue(ok)
                chunks.append(buf.tobytes())
            apv_path.write_bytes(b"".join(chunks))

            cap = open_video_capture_optimized(apv_path)
            self.assertTrue(cap.isOpened())
            self.assertEqual(cap.get(cv2.CAP_PROP_FPS), 60.0)
            self.assertEqual(cap.get(cv2.CAP_PROP_FRAME_COUNT), 4.0)
            ok0, frm0 = cap.read()
            self.assertTrue(ok0)
            self.assertEqual(frm0.shape, (100, 120, 3))
            cap.release()

            mgr = WebDualStreamManager(pipeline_factory=lambda _cfg: DualParkingPipeline(DummySlotDetector([make_spot()]), DummyCarDetector([make_car()])))
            rep = mgr.run_offline_video_review(
                apv_path,
                d / "apv_review_out",
                stride=2,
                allowed_roots=[d],
                user_context={"authenticated": True, "username": "op1", "role": "viewer"},
            )
            self.assertEqual(rep["frames_processed"], 2)
            self.assertEqual(rep["source_fps"], 60.0)
            self.assertTrue((d / "apv_review_out" / "review.mp4").is_file())


if __name__ == "__main__":
    unittest.main()
