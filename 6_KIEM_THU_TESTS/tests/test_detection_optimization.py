"""Automated regression tests for inference optimization, raw binary upload & K230 slot smoothing."""
from __future__ import annotations

import ast
import base64
import math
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

    def test_dark_pillarbox_bounds_and_scene_guard_outdoor_lot(self) -> None:
        img = np.full((360, 640, 3), 165, dtype=np.uint8)
        # Green canopy band at top
        img[0:44, :560] = (38, 128, 44)
        # Uniform dark right pillarbox bar (luma ~30, std=0)
        img[:, 560:] = (28, 30, 32)
        # White vertical stall lines & horizontal cap
        for x in (80, 150, 220, 290, 360):
            cv2.line(img, (x, 82), (x, 220), (242, 242, 242), 3)
        cv2.line(img, (80, 82), (360, 82), (242, 242, 242), 3)
        # Warm reddish/beige parked cars with dark windshields (triggers skin/vivid thresholds if outdoor lot isn't handled)
        for bx0, color_bgr in ((90, (70, 95, 195)), (160, (125, 155, 200)), (230, (85, 120, 185))):
            cv2.rectangle(img, (bx0, 94), (bx0 + 50, 206), color_bgr, -1)
            cv2.rectangle(img, (bx0 + 6, 118), (bx0 + 44, 146), (34, 36, 42), -1)
        ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
        self.assertTrue(ok)

        r = self.client.post(
            "/api/frame/infer_dual_raw",
            content=buf.tobytes(),
            headers={"Content-Type": "image/jpeg", "X-Session-Token": self.token},
        )
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d["status"], "ok")
        self.assertTrue(d["scene_guard"]["is_parking_lot"])
        ab = d.get("active_bounds")
        self.assertIsInstance(ab, list)
        self.assertEqual(len(ab), 4)
        self.assertLessEqual(ab[2], 564.0)

        hulls = []
        for s in d["slots"]:
            pts = np.asarray(s["polygon_xy"], dtype=np.float32)
            self.assertLessEqual(float(pts[:, 0].max()), ab[2] + 0.5)
            h = cv2.convexHull(pts.reshape(-1, 1, 2))
            a = float(cv2.contourArea(h))
            for oh, oa in hulls:
                inter, _ = cv2.intersectConvexConvex(h, oh)
                union = max(1.0, a + oa - float(inter))
                self.assertLessEqual(float(inter) / union, 0.025)
            hulls.append((h, a))

    def test_outdoor_lot_with_blue_court_vs_indoor_vivid_scene_guard(self) -> None:
        # 1. Outdoor parking lot next to muted blue sports court + shadows (concrete < 0.50, dark >= 0.12, vivid_ng >= 0.06) -> must pass
        lot = np.full((360, 640, 3), 160, dtype=np.uint8)
        lot[0:48, :] = (40, 145, 50)            # Green trees (~13% green_ratio >= 0.04)
        for x in (60, 120, 180, 240, 300, 360):
            cv2.line(lot, (x, 78), (x, 192), (242, 242, 242), 3)
        cv2.line(lot, (60, 78), (360, 78), (242, 242, 242), 3)
        lot[205:270, 0:440] = (58, 60, 62)      # Shaded curb/asphalt (keeps concrete_ratio in [0.28, 0.50))
        lot[270:360, 0:440] = (32, 34, 38)      # Deep tree/building shadows (~17% dark_ratio >= 0.12)
        lot[220:360, 440:640] = (195, 138, 86)  # Muted blue court (~12% vivid_ng >= 0.06, sat ~0.56 < 0.62)
        ok_lot, buf_lot = cv2.imencode(".jpg", lot, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
        self.assertTrue(ok_lot)
        r_lot = self.client.post(
            "/api/frame/infer_dual_raw",
            content=buf_lot.tobytes(),
            headers={"Content-Type": "image/jpeg", "X-Session-Token": self.token},
        )
        self.assertEqual(r_lot.status_code, 200)
        d_lot = r_lot.json()
        self.assertTrue(d_lot["scene_guard"]["is_parking_lot"], f"Unexpected reject: {d_lot['scene_guard']}")

        # 2. Dark indoor scene with vivid colored rectangles (no trees / green_ratio == 0) -> must reject
        indoor = np.full((360, 640, 3), 26, dtype=np.uint8)
        indoor[40:140, 40:200] = (20, 25, 220)   # vivid red
        indoor[40:140, 240:420] = (220, 95, 20)  # vivid blue
        indoor[180:280, 100:340] = (180, 30, 190) # vivid magenta
        ok_in, buf_in = cv2.imencode(".jpg", indoor, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
        self.assertTrue(ok_in)
        r_in = self.client.post(
            "/api/frame/infer_dual_raw",
            content=buf_in.tobytes(),
            headers={"Content-Type": "image/jpeg", "X-Session-Token": self.token},
        )
        self.assertEqual(r_in.status_code, 200)
        self.assertFalse(r_in.json()["scene_guard"]["is_parking_lot"])

    def test_uav_lot_rectangular_slots_and_no_tilted_outliers(self) -> None:
        img_dir = ROOT / "5_DATASETS" / "datasets" / "fpv_parking" / "images" / "test"
        p1 = img_dir / "test_1_f01785.jpg"
        p2 = img_dir / "test_2_f00560.jpg"
        if not (p1.exists() and p2.exists()):
            self.skipTest("Sample UAV test frames not present")

        for fp, check_outlier in ((p1, True), (p2, False)):
            r = self.client.post(
                "/api/frame/infer_dual_raw",
                content=fp.read_bytes(),
                headers={"Content-Type": "image/jpeg", "X-Session-Token": self.token},
            )
            self.assertEqual(r.status_code, 200)
            d = r.json()
            self.assertTrue(d["scene_guard"]["is_parking_lot"])
            slots = d["slots"]
            self.assertGreaterEqual(len(slots), 4)

            hulls = []
            axes = []
            for s in slots:
                pts = s["polygon_xy"]
                self.assertEqual(len(pts), 4)
                angs = []
                for k in range(4):
                    p_a, p_b = pts[k], pts[(k + 1) % 4]
                    angs.append(math.degrees(math.atan2(p_b[1] - p_a[1], p_b[0] - p_a[0])) % 180.0)
                skew02 = min(abs(angs[0] - angs[2]), 180.0 - abs(angs[0] - angs[2]))
                skew13 = min(abs(angs[1] - angs[3]), 180.0 - abs(angs[1] - angs[3]))
                corner = abs(((angs[1] - angs[0]) % 180.0) - 90.0)
                self.assertLessEqual(skew02, 4.0)
                self.assertLessEqual(skew13, 4.0)
                self.assertLessEqual(corner, 6.0)
                axes.append(angs[1] if abs(angs[1] - 90.0) <= abs(angs[0] - 90.0) else angs[0])

                h = cv2.convexHull(np.asarray(pts, dtype=np.float32).reshape(-1, 1, 2))
                a = max(1.0, float(cv2.contourArea(h)))
                for oh, oa in hulls:
                    inter, _ = cv2.intersectConvexConvex(h, oh)
                    self.assertLessEqual(float(inter) / min(a, oa), 0.02)
                hulls.append((h, a))

            if check_outlier and axes:
                med = float(np.median(axes))
                for ax in axes:
                    dev = min(abs(ax - med), 180.0 - abs(ax - med))
                    self.assertLessEqual(dev, 22.0, f"Tilted outlier slot axis {ax:.1f} vs median {med:.1f}")

    def test_motorbike_asphalt_strip_rejected_and_dense_lot_recall(self) -> None:
        img_dir = ROOT / "5_DATASETS" / "datasets" / "fpv_parking" / "images" / "test"
        p_moto = img_dir / "test_1_f00490.jpg"
        p_dense = img_dir / "test_1_f01050.jpg"
        if not (p_moto.exists() and p_dense.exists()):
            self.skipTest("Sample UAV test frames not present")

        # 1. Motorbike dark-asphalt row along left road must have 0 car/slot false positives
        r1 = self.client.post(
            "/api/frame/infer_dual_raw",
            content=p_moto.read_bytes(),
            headers={"Content-Type": "image/jpeg", "X-Session-Token": self.token},
        )
        self.assertEqual(r1.status_code, 200)
        d1 = r1.json()
        self.assertGreaterEqual(len(d1["slots"]), 5)
        for c in d1["vehicles"]:
            bx = c["bbox_xyxy"]
            cx, cy = 0.5 * (bx[0] + bx[2]), 0.5 * (bx[1] + bx[3])
            self.assertFalse((cx < 580.0 and cy > 520.0) or (cx < 480.0 and cy > 180.0), f"Motorbike strip car FP: {bx}")
        for s in d1["slots"]:
            pts = s["polygon_xy"]
            cx = sum(p[0] for p in pts) / len(pts)
            cy = sum(p[1] for p in pts) / len(pts)
            self.assertFalse((cx < 580.0 and cy > 520.0) or (cx < 480.0 and cy > 180.0), f"Motorbike strip slot FP: {cx:.1f},{cy:.1f}")

        # 2. Dense lot must keep high recall (>= 11 slots), 0 motorbike strip FPs, and zero overlap
        r2 = self.client.post(
            "/api/frame/infer_dual_raw",
            content=p_dense.read_bytes(),
            headers={"Content-Type": "image/jpeg", "X-Session-Token": self.token},
        )
        self.assertEqual(r2.status_code, 200)
        d2 = r2.json()
        self.assertGreaterEqual(len(d2["slots"]), 11)
        hulls = []
        for s in d2["slots"]:
            pts = np.asarray(s["polygon_xy"], dtype=np.float32)
            cx = float(pts[:, 0].mean())
            self.assertGreaterEqual(cx, 110.0, f"Far-left motorbike strip slot FP at cx={cx:.1f}")
            h = cv2.convexHull(pts.reshape(-1, 1, 2))
            a = max(1.0, float(cv2.contourArea(h)))
            for oh, oa in hulls:
                inter, _ = cv2.intersectConvexConvex(h, oh)
                self.assertLessEqual(float(inter) / min(a, oa), 0.02)
            hulls.append((h, a))


if __name__ == "__main__":
    unittest.main()
