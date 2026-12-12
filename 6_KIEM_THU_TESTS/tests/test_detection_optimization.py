"""Automated regression tests for inference optimization, raw binary upload & K230 slot smoothing."""
from __future__ import annotations

import ast
import base64
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("DSMART_NO_PRELOAD", "1")

_this_file = Path(__file__).resolve()
ROOT = _this_file.parents[2]
for _p in [ROOT, ROOT / "1_MO_WEB", ROOT / "3_CODE_THUAT_TOAN", ROOT / "6_KIEM_THU_TESTS"]:
    if _p.exists() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import cv2
import numpy as np
from fastapi.testclient import TestClient

from d_smart_park_web_server import create_web_app
from k230_mini_cam_streamer import (
    CAR_AI_INTERVAL_SEC,
    SLOT_UPDATE_INTERVAL_SEC,
    TELEMETRY_MAX_HZ,
    K230InterleavedEdgeEngine,
)


def _make_sample_parking_jpeg(w: int = 640, h: int = 360) -> bytes:
    """Create a realistic concrete parking-lot frame with white T/L lines and 1 dark-window vehicle."""
    img = np.full((h, w, 3), 155, dtype=np.uint8)
    # White parking bay lines
    for x in (180, 260, 340, 420):
        cv2.line(img, (x, 110), (x, 250), (242, 242, 242), 3)
    cv2.line(img, (180, 110), (420, 110), (242, 242, 242), 3)
    # Parked sedan in slot 1 (188..252, 125..238)
    cv2.rectangle(img, (190, 128), (250, 236), (225, 225, 230), -1)
    cv2.rectangle(img, (196, 150), (244, 178), (35, 38, 44), -1)
    ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 75])
    assert ok
    return buf.tobytes()


class DetectionOptimizationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "opt_test.db"
        self.cfg_path = Path(self.tmp_dir.name) / "dual_cfg.json"
        self.cfg_path.write_text('{"mode": "dual"}', encoding="utf-8")
        self.app = create_web_app(
            config_path=str(self.cfg_path),
            db_path=str(self.db_path),
        )
        self.client = TestClient(self.app)
        login_res = self.client.post(
            "/api/auth/login",
            json={"username": "admin_nitro", "password": os.environ.get("DSMART_ADMIN_PASSWORD", "admin123")},
        )
        self.assertEqual(login_res.status_code, 200)
        self.token = login_res.json()["token"]

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_infer_dual_raw_parity_and_validation(self) -> None:
        jpg = _make_sample_parking_jpeg()
        # 1. Unauthorized without session token -> 401
        r_unauth = self.client.post("/api/frame/infer_dual_raw", content=jpg, headers={"Content-Type": "image/jpeg"})
        self.assertEqual(r_unauth.status_code, 401)

        # 2. Empty or corrupt body -> 400
        r_empty = self.client.post(
            "/api/frame/infer_dual_raw",
            content=b"",
            headers={"Content-Type": "image/jpeg", "X-Session-Token": self.token},
        )
        self.assertEqual(r_empty.status_code, 400)
        r_bad = self.client.post(
            "/api/frame/infer_dual_raw",
            content=b"not-a-valid-jpeg",
            headers={"Content-Type": "image/jpeg", "X-Session-Token": self.token},
        )
        self.assertEqual(r_bad.status_code, 400)

        # 3. Oversized > 4MB -> 413
        r_big = self.client.post(
            "/api/frame/infer_dual_raw",
            content=b"x" * (4 * 1024 * 1024 + 16),
            headers={"Content-Type": "image/jpeg", "X-Session-Token": self.token},
        )
        self.assertEqual(r_big.status_code, 413)

        # 4. Valid raw JPEG -> 200 matching JSON /api/frame/infer_dual schema & results
        r_raw = self.client.post(
            "/api/frame/infer_dual_raw",
            content=jpg,
            headers={"Content-Type": "image/jpeg", "X-Session-Token": self.token},
        )
        self.assertEqual(r_raw.status_code, 200)
        d_raw = r_raw.json()

        b64 = "data:image/jpeg;base64," + base64.b64encode(jpg).decode("ascii")
        r_json = self.client.post(
            "/api/frame/infer_dual",
            json={"jpeg_base64": b64},
            headers={"X-Session-Token": self.token},
        )
        self.assertEqual(r_json.status_code, 200)
        d_json = r_json.json()

        for key in ("status", "width", "height", "vehicles", "slots", "free_slots", "occupied_slots", "exec_ms"):
            self.assertIn(key, d_raw)
        self.assertEqual(d_raw["status"], "ok")
        self.assertEqual(d_raw["width"], 640)
        self.assertEqual(d_raw["height"], 360)
        self.assertEqual(len(d_raw["vehicles"]), len(d_json["vehicles"]))
        self.assertEqual(len(d_raw["slots"]), len(d_json["slots"]))

    def test_k230_edge_timing_and_slot_antiflicker(self) -> None:
        self.assertGreaterEqual(CAR_AI_INTERVAL_SEC, 0.35)
        self.assertLessEqual(SLOT_UPDATE_INTERVAL_SEC, 2.5)
        self.assertGreaterEqual(TELEMETRY_MAX_HZ, 5.0)

        eng = K230InterleavedEdgeEngine(width=640, height=360, slot_interval_sec=SLOT_UPDATE_INTERVAL_SEC)
        # Confirmed bay (seen twice via horizontal_line pair) vs 1-hit ghost bay
        h_bay1 = [100.0, 80.0, 160.0, 86.0, 0.90]
        h_bay1_bot = [100.0, 180.0, 160.0, 186.0, 0.90]
        h_ghost = [360.0, 80.0, 420.0, 86.0, 0.85]
        h_ghost_bot = [360.0, 180.0, 420.0, 186.0, 0.85]

        # Scan 1: bay1 + ghost
        eng.update_slot_layout([], [h_bay1, h_bay1_bot, h_ghost, h_ghost_bot], [], now_sec=1.0)
        self.assertEqual(len(eng.cached_slots), 2)
        bay1_id = eng.cached_slots[0]["slot_id"]

        # Scan 2: bay1 pans by +10px (should trigger fast alpha=0.70 blend, keeping confirmed hits=2), ghost drops out -> dropped after 1 miss!
        h_bay1_pan = [110.0, 80.0, 170.0, 86.0, 0.90]
        h_bay1_bot_pan = [110.0, 180.0, 170.0, 186.0, 0.90]
        eng.update_slot_layout([], [h_bay1_pan, h_bay1_bot_pan], [], now_sec=3.0)
        self.assertEqual(len(eng.cached_slots), 1)
        self.assertEqual(eng.cached_slots[0]["slot_id"], bay1_id)
        self.assertGreater(eng.cached_slots[0]["polygon"][0][0], 106.0)
        self.assertEqual(eng.slot_hits.get(bay1_id), 2)

        # Scans 3 & 4: confirmed bay1 temporarily occluded twice (0 slots detected) -> MUST survive up to 2 misses without blinking!
        eng.update_slot_layout([], [], [], now_sec=5.0)
        self.assertEqual(len(eng.cached_slots), 1)
        eng.update_slot_layout([], [], [], now_sec=7.0)
        self.assertEqual(len(eng.cached_slots), 1)
        # Scan 5 (3rd miss) -> pruned cleanly
        eng.update_slot_layout([], [], [], now_sec=9.0)
        self.assertEqual(len(eng.cached_slots), 0)

    def test_k230_micropython_compatibility_constraints(self) -> None:
        k230_src = (ROOT / "3_CODE_THUAT_TOAN" / "k230_mini_cam_streamer.py").read_text(encoding="utf-8")
        # 1. Must parse cleanly and never call math.hypot or 1-arg np.where (both absent on CanMV MicroPython)
        tree = ast.parse(k230_src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr == "hypot":
                    self.fail("math.hypot call found in k230_mini_cam_streamer.py (not supported on MicroPython)")
                if node.func.attr == "where" and len(node.args) == 1:
                    self.fail("1-arg np.where found in k230_mini_cam_streamer.py (breaks ulab)")


if __name__ == "__main__":
    unittest.main()
