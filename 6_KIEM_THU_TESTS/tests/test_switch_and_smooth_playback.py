"""Regression tests for switch freeze, motion-lock drop, and video smoothness."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

os.environ.setdefault("DSMART_NO_PRELOAD", "1")

_this_file = Path(__file__).resolve()
ROOT = _this_file.parents[2]
for _p in [
    ROOT,
    ROOT / "3_CODE_THUAT_TOAN",
    ROOT / "6_KIEM_THU_TESTS",
    ROOT / "1_MO_WEB",
    ROOT / "2_MODELS",
]:
    if _p.exists() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from fastapi.testclient import TestClient

import d_smart_park_web_server as srv
from config_and_types import ParkingSpotResult
from dual_pipeline import DualParkingPipeline
from vehicle_detector import CAR_SHA256
from web_integration_service import WebDualStreamManager


class _StubSlot:
    mode = "yolo"
    sha256 = "slot-sha-switch-test"

    def load(self):
        return self

    def predict(self, frame):
        return [
            ParkingSpotResult(True, "source", 4, [(10, 10), (70, 10), (70, 70), (10, 70)], None, 2, 2, 0.9, "ok")
        ], "ok"


class _StubCar:
    sha256 = CAR_SHA256

    def load(self):
        return self

    def predict(self, frame):
        return []


def _make_sample_jpeg_bytes() -> bytes:
    img = np.full((360, 640, 3), 165, dtype=np.uint8)
    cv2.rectangle(img, (120, 100), (200, 220), (245, 245, 245), 2)
    cv2.rectangle(img, (240, 100), (320, 220), (35, 35, 40), -1)
    ok, enc = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 72])
    assert ok
    return enc.tobytes()


class SwitchAndSmoothPlaybackTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmpdir.name)
        self.cfg_path = self.root / "dual_config.json"
        self.cfg_path.write_text(
            json.dumps(
                {
                    "slot_mode": "yolo",
                    "slot_weights": "weights/parking_slot_yolo26n_best.pt",
                    "slot_conf": 0.25,
                    "car_weights": "weights/car-baseline-85cc33d3868c.pt",
                    "car_conf": 0.25,
                    "car_imgsz": 640,
                    "device": "cpu",
                }
            ),
            encoding="utf-8",
        )
        pipeline = DualParkingPipeline(slot_detector=_StubSlot(), car_detector=_StubCar())
        mgr = WebDualStreamManager(config_path=self.cfg_path, pipeline=pipeline)
        self.app = srv.create_web_app(
            db_path=self.root / "switch_test.db",
            config_path=self.cfg_path,
            stream_manager=mgr,
        )

    def tearDown(self):
        ap = getattr(self.app.state, "ardupilot", None)
        if ap is not None:
            ap.disconnect(silent=True)
        self.tmpdir.cleanup()

    def test_infer_dual_raw_latest_wins_no_deadlock(self):
        jpg_bytes = _make_sample_jpeg_bytes()
        with TestClient(self.app) as client:
            r_login = client.post(
                "/api/auth/login",
                json={"username": "admin_nitro", "password": "admin123"},
            )
            self.assertEqual(r_login.status_code, 200)
            token = r_login.json()["token"]

            # 1. Static request with X-Reset-Cache: 1 must always run to completion ("ok")
            r_static = client.post(
                "/api/frame/infer_dual_raw",
                headers={
                    "X-Session-Token": token,
                    "Content-Type": "image/jpeg",
                    "X-Reset-Cache": "1",
                },
                content=jpg_bytes,
            )
            self.assertEqual(r_static.status_code, 200)
            self.assertEqual(r_static.json().get("status"), "ok")

            # 2. Burst of X-Infer-Latest: 1 requests queued behind _INFER_EXEC supersedes older frames cleanly
            ready_barrier = threading.Event()

            def _blocker():
                ready_barrier.wait(timeout=2.0)

            blocker_fut = srv._INFER_EXEC.submit(_blocker)
            try:
                with ThreadPoolExecutor(max_workers=4) as pool:
                    futs = [
                        pool.submit(
                            lambda: client.post(
                                "/api/frame/infer_dual_raw",
                                headers={
                                    "X-Session-Token": token,
                                    "Content-Type": "image/jpeg",
                                    "X-Infer-Latest": "1",
                                },
                                content=jpg_bytes,
                            )
                        )
                        for _ in range(4)
                    ]
                    import time

                    time.sleep(0.15)
                    ready_barrier.set()
                    responses = [f.result(timeout=15.0) for f in futs]
            finally:
                ready_barrier.set()
                blocker_fut.result(timeout=5.0)

            statuses = []
            for resp in responses:
                self.assertEqual(resp.status_code, 200)
                st = resp.json().get("status")
                self.assertIn(st, ("ok", "superseded"))
                statuses.append(st)
            self.assertIn("ok", statuses)
            self.assertIn("superseded", statuses)

    def test_frontend_switch_safety_and_anti_freeze_invariants(self):
        app_js = (ROOT / "1_MO_WEB" / "assets" / "dsmart_app.js").read_text(encoding="utf-8")
        html_src = (ROOT / "1_MO_WEB" / "d_smart_park_web.html").read_text(encoding="utf-8")

        self.assertLess(len(html_src.encode("utf-8")), 160000)
        self.assertIn("dsmart_fpv_engine.js?v=20261216a", html_src)
        self.assertIn("dsmart_app.js?v=20261216a", html_src)
        self.assertIn("object-fit:contain", html_src)
        self.assertIn("BBox Xe (Inspector)", html_src)
        chk_cars_attrs = html_src.split('id="chkShowCars"', 1)[1].split('>', 1)[0]
        self.assertNotIn("checked", chk_cars_attrs.lower())
        self.assertIn("btnApWebSerial", html_src)
        self.assertIn("aspect-video", html_src)
        self.assertNotIn("max-w-[1031px]", html_src)

        # Must NEVER silently drop backend responses forever during fast motion
        self.assertNotIn("if (rtShift.bestMad > 32.0) {\n              return;\n            }", app_js)
        self.assertNotIn("if (rtShift.bestMad > 32.0) {\r\n              return;\r\n            }", app_js)

        # Must have timeout, watchdog, cooldown fallback, guarded finally, and X-Infer-Latest
        self.assertIn("reqTimeoutId", app_js)
        self.assertIn("reqTimedOut", app_js)
        self.assertIn("_backendCooldownUntil", app_js)
        self.assertIn("lastProgressPerf", app_js)
        self.assertIn("nowFast - _lastBackInferLaunchPerf) > 5200", app_js)
        self.assertIn("'X-Infer-Latest'", app_js)
        self.assertIn("if (_backendInferAbort === inferAc) {\n          _backendInferAbort = null;\n          _backendInferInFlight = false;\n        }", app_js.replace("\r\n", "\n"))

        # Must cleanly abort K230 polls/MJPEG and cancel rVFC when switching to another video
        self.assertIn("_k230PollAbort", app_js)
        self.assertIn("_k230CtrlAbort", app_js)
        self.assertIn("im.onload = null;", app_js)
        self.assertIn("im.onerror = null;", app_js)
        self.assertIn("cancelVideoFrameCallback", app_js)

        # Smooth playback loop: zero-copy native compositor + async motion capture + deferred DOM refresh
        self.assertIn("hasNewVideoFrame", app_js)
        self.assertIn("refreshUI(false, { skipCanvas: true })", app_js)
        self.assertIn("getContext('2d', { alpha: true })", app_js)
        self.assertIn("_scheduleAsyncVideoMotionSample", app_js)
        self.assertIn("isNativeHwVideo", app_js)
        self.assertIn("_forceCanvasDraw", app_js)
        self.assertIn("frameFreezeCount", app_js)
        self.assertIn("lastDecodedPerf", app_js)
        self.assertIn("oldBmp !== apv.currentBitmap", app_js)
        self.assertIn("_lastBackendAppliedFrameId", app_js)
        self.assertIn("_lastBackendRttMs", app_js)
        self.assertIn("isSlowCloudBackend", app_js)
        self.assertIn("cumDx1280", app_js)
        self.assertIn("reqCapCumDx", app_js)
        self.assertIn("isSlowCloud", app_js)
        self.assertIn("asyncBusySince", app_js)
        self.assertNotIn("rtSevereMismatch", app_js)
        self.assertIn("_loadWatchdogTimer", app_js)
        self.assertIn("_estimateAffine64x36", app_js)
        self.assertIn("_applySimPt", app_js)
        self.assertIn("liveSim", app_js)
        self.assertIn("dispLiveSim", app_js)
        self.assertIn("_refineSim64x36", app_js)
        self.assertIn("keyLuma", app_js)
        self.assertIn("worldSim", app_js)
        self.assertIn("const rDot = isDenseSlots ? 1.4 : 2.0;", app_js)
        self.assertIn("ctx.clip()", app_js)
        self.assertIn("_backendResetCacheNext", app_js)
        self.assertIn("'X-Reset-Cache'", app_js)
        self.assertIn("_aiWorkerReqSeq", app_js)
        self.assertIn("reqGen", app_js)
        self.assertIn("strongConcretePaintLot", app_js)
        self.assertIn("videoFrameReadyForAi", app_js)
        self.assertNotIn("if (_lastBackendAppliedFrameId - frameId < 120)", app_js)
        self.assertNotIn("const curFrame = appState.dynamicVideoDetections?.frame_id || 0;", app_js)

        # 8-point v20261215b accuracy, sync, Homography, Hungarian & clean pill/table invariants
        self.assertIn("fitVideoToCanvas", app_js)
        self.assertIn("_estimateHomography64x36", app_js)
        self.assertIn("_applyHomographyPt", app_js)
        self.assertIn("overlayConfAlpha", app_js)
        self.assertIn("_rvfcMediaTimeMs", app_js)
        self.assertIn("_detHistoryRing", app_js)
        self.assertIn("_solveHungarianMaxWeight", app_js)
        self.assertIn("_vehicleFootprintPoly", app_js)
        self.assertIn("consistency_conflict", app_js)
        self.assertIn("Đang trong khung hình", app_js)
        self.assertIn("Ngoài khung hình", app_js)
        self.assertIn("/4 góc", app_js)
        self.assertIn("_isSlotCentroidOut", app_js)
        self.assertIn("manualConflict", app_js)
        self.assertIn("| Cần rà:", app_js)
        self.assertIn("_suppressNextSeekClearUntil", app_js)
        self.assertIn("_lastOverlayClearPerf", app_js)
        self.assertIn("headStartLimitMs", app_js)
        self.assertIn("_backendEverSucceeded", app_js)
        self.assertIn("detAgeMs", app_js)
        self.assertNotIn("((nowFast - _videoLoadedPerfMs) < 20000)", app_js)
        self.assertNotIn("pathHCaps", app_js)

        fpv_js = (ROOT / "1_MO_WEB" / "assets" / "dsmart_fpv_engine.js").read_text(encoding="utf-8")
        self.assertIn("reqGen, reqSeq", fpv_js)
        self.assertIn("strongConcretePaintLot", fpv_js)

        srv_src = (ROOT / "1_MO_WEB" / "d_smart_park_web_server.py").read_text(encoding="utf-8")
        self.assertIn("cap.grab()", srv_src)
        self.assertIn("_is_cloud_cpu", srv_src)
        self.assertNotIn("_m.predict(np.zeros((360, 640, 3)", srv_src)

    def test_server_video_chunk_session_sequential_and_forward_skip_frames(self):
        import cv2
        import numpy as np
        from fastapi.testclient import TestClient

        vid_path = self.root / "sample_freeze_test.avi"
        fourcc = cv2.VideoWriter_fourcc(*"MJPG")
        writer = cv2.VideoWriter(str(vid_path), fourcc, 25.0, (160, 120))
        try:
            for idx in range(8):
                frame = np.full((120, 160, 3), min(255, idx * 32), dtype=np.uint8)
                writer.write(frame)
        finally:
            writer.release()

        raw_bytes = vid_path.read_bytes()
        with TestClient(self.app) as client:
            tok = client.post(
                "/api/auth/login",
                json={"username": "admin_nitro", "password": "admin123"},
            ).json()["token"]
            hdrs = {"X-Session-Token": tok}

            up_res = client.post(
                "/api/video/upload_chunk?upload_id=ut_vid_1&offset=0&file_name=sample_freeze_test.avi",
                headers={**hdrs, "Content-Type": "application/octet-stream"},
                content=raw_bytes,
            )
            self.assertEqual(up_res.status_code, 200)

            open_res = client.post(
                "/api/video/open_session",
                headers=hdrs,
                json={"upload_id": "ut_vid_1", "file_name": "sample_freeze_test.avi"},
            )
            self.assertEqual(open_res.status_code, 200)
            s_data = open_res.json()
            sid = s_data["session_id"]
            self.assertGreaterEqual(s_data["total_frames"], 6)

            def _mean_luma(frame_idx: int) -> float:
                r = client.get(f"/api/video/frame?session_id={sid}&frame_idx={frame_idx}", headers=hdrs)
                self.assertEqual(r.status_code, 200)
                arr = np.frombuffer(r.content, dtype=np.uint8)
                img = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
                self.assertIsNotNone(img)
                return float(np.mean(img))

            lum0 = _mean_luma(0)
            lum1 = _mean_luma(1)
            lum5 = _mean_luma(5)  # forward skip delta=4 exercises cap.grab()
            lum7 = _mean_luma(7)
            self.assertLess(lum0, lum1)
            self.assertLess(lum1, lum5)
            self.assertLess(lum5, lum7)

    def test_hungarian_1to1_footprint_and_slot_iou_guard(self):
        # 1. Ground footprint must shrink horizontally and toward lower body
        poly, area, center = srv._vehicle_ground_footprint_1280([100.0, 200.0, 200.0, 300.0])
        xs = [p[0] for p in poly]
        ys = [p[1] for p in poly]
        self.assertGreater(min(xs), 100.0)
        self.assertLess(max(xs), 200.0)
        self.assertGreater(min(ys), 200.0 + 0.25 * 100.0)
        self.assertLess(max(ys), 300.0)
        self.assertGreater(area, 0.0)
        self.assertTrue(100.0 < center[0] < 200.0)

        # 2. Hungarian maximizes total bipartite weight (beats greedy 0.90+0.10=1.00 with 0.85+0.80=1.65)
        pairs = srv._solve_hungarian_max_weight([[0.90, 0.85], [0.80, 0.10]])
        self.assertEqual([(r, c) for r, c, _ in pairs], [(0, 1), (1, 0)])
        self.assertAlmostEqual(sum(sc for _, _, sc in pairs), 1.65, places=6)

        # 3. Non-overlap IoU guard enforces IoU <= 0.10 across all kept slot pairs
        s0 = {"slot_index": 1, "polygon_xy": [[100.0, 100.0], [200.0, 100.0], [200.0, 260.0], [100.0, 260.0]]}
        s1 = {"slot_index": 2, "polygon_xy": [[150.0, 100.0], [250.0, 100.0], [250.0, 260.0], [150.0, 260.0]]}
        s2 = {"slot_index": 3, "polygon_xy": [[400.0, 100.0], [500.0, 100.0], [500.0, 260.0], [400.0, 260.0]]}
        kept = srv._enforce_slot_non_overlap_iou([s0, s1, s2], max_iou=0.10)
        self.assertGreaterEqual(len(kept), 2)
        self.assertTrue(any(k["slot_index"] == 3 for k in kept))
        for i in range(len(kept)):
            for j in range(i + 1, len(kept)):
                iou = srv._compute_slot_pair_iou(kept[i]["polygon_xy"], kept[j]["polygon_xy"])
                self.assertLessEqual(iou, 0.10 + 1e-6)

    def test_wide_slot_splitting_and_aisle_protruding_filter(self):
        def _rect_poly(x0, y0, w, h):
            return [[x0, y0], [x0 + w, y0], [x0 + w, y0 + h], [x0, y0 + h]]

        # 1. Wide 170x160 double-car polygon merged next to 4 normal 80x160 bays must split into 2 bays,
        # while a perpendicular 160x80 single-car bay must stay intact (not sliced in half).
        slots_in = [
            {"slot_index": i, "polygon_xy": _rect_poly(60.0 + i * 90.0, 80.0, 80.0, 160.0)}
            for i in range(4)
        ] + [
            {"slot_index": 4, "polygon_xy": _rect_poly(430.0, 80.0, 170.0, 160.0)},
            {"slot_index": 5, "polygon_xy": _rect_poly(630.0, 80.0, 160.0, 80.0)},
        ]
        split_out = srv._split_oversized_wide_slots(slots_in)
        self.assertEqual(len(split_out), 7)
        for s in split_out[4:6]:
            xs = [p[0] for p in s["polygon_xy"]]
            ys = [p[1] for p in s["polygon_xy"]]
            self.assertTrue(75.0 <= (max(xs) - min(xs)) <= 90.0)
            self.assertAlmostEqual(max(ys) - min(ys), 160.0, places=1)
        xs_perp = [p[0] for p in split_out[6]["polygon_xy"]]
        ys_perp = [p[1] for p in split_out[6]["polygon_xy"]]
        self.assertAlmostEqual(max(xs_perp) - min(xs_perp), 160.0, places=1)
        self.assertAlmostEqual(max(ys_perp) - min(ys_perp), 80.0, places=1)

        # 2. Isolated unoccupied aisle slot jutting in front of a parked row must be dropped while row slots remain intact
        row_slots = [
            {
                "slot_index": i,
                "occupancy": "occupied",
                "candidate_vehicle_ids": [i],
                "polygon_xy": _rect_poly(80.0 + i * 95.0, 60.0, 80.0, 160.0),
            }
            for i in range(6)
        ]
        aisle_phantom = {
            "slot_index": 6,
            "occupancy": "free",
            "candidate_vehicle_ids": [],
            "polygon_xy": _rect_poly(270.0, 226.0, 80.0, 160.0),
        }
        filtered = srv._filter_aisle_protruding_slots(row_slots + [aisle_phantom])
        self.assertEqual([s["slot_index"] for s in filtered], [0, 1, 2, 3, 4, 5])


if __name__ == "__main__":
    unittest.main()
