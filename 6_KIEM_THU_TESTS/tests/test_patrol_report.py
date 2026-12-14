"""Automated tests for UAV Patrol Lap Consolidated Reports."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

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

from config_and_types import ParkingSpotResult
from d_smart_park_web_server import create_web_app
from dual_pipeline import DualParkingPipeline
from k230_mini_cam_streamer import K230PatrolLapAccumulator
from patrol_lap_aggregator import PatrolLapManager
from vehicle_detector import CAR_SHA256
from web_integration_service import WebDualStreamManager


class _StubSlot:
    mode = "yolo"
    sha256 = "slot-sha-patrol-test"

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


def _make_zone_detections(n_occ: int, n_free: int, prefix: str = "Z") -> tuple[list[dict], list[dict]]:
    slots = []
    vehicles = []
    tot = n_occ + n_free
    for i in range(tot):
        row = i // 4
        col = i % 4
        cx = 160.0 + col * 240.0
        cy = 180.0 + row * 240.0
        occ = i < n_occ
        poly = [
            [cx - 45.0, cy - 55.0],
            [cx + 45.0, cy - 55.0],
            [cx + 45.0, cy + 55.0],
            [cx - 45.0, cy + 55.0],
        ]
        slots.append(
            {
                "slot_id": f"{prefix}-{i + 1:02d}",
                "polygon_xy": poly,
                "occupancy": "occupied" if occ else "free",
                "confidence": 0.92,
                "candidate_vehicle_ids": [i] if occ else [],
            }
        )
        if occ:
            vehicles.append(
                {
                    "vehicle_index": i,
                    "bbox_xyxy": [cx - 35.0, cy - 45.0, cx + 35.0, cy + 45.0],
                    "center_xy": [cx, cy],
                    "confidence": 0.91,
                }
            )
    return vehicles, slots


class PatrolReportTests(unittest.TestCase):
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
        self.app = create_web_app(
            db_path=self.root / "patrol_test.db",
            config_path=self.cfg_path,
            stream_manager=mgr,
        )

    def tearDown(self):
        ap = getattr(self.app.state, "ardupilot", None)
        if ap is not None:
            ap.disconnect(silent=True)
        self.tmpdir.cleanup()

    def test_multi_zone_patrol_aggregates_full_lot_not_last_scan(self):
        mgr = PatrolLapManager()
        mgr.start_lap(source="uav_test", trigger_start="auto")

        vehs_a, slots_a = _make_zone_detections(4, 2, prefix="A")
        gps_a = {"lat": 21.02850, "lon": 105.85410, "alt_rel_m": 15.0}
        for _ in range(3):
            mgr.ingest_frame(vehs_a, slots_a, gps=gps_a, scene_is_parking_lot=True)

        vehs_b, slots_b = _make_zone_detections(5, 1, prefix="B")
        gps_b = {"lat": 21.02890, "lon": 105.85410, "alt_rel_m": 15.0}
        for _ in range(3):
            mgr.ingest_frame(vehs_b, slots_b, gps=gps_b, scene_is_parking_lot=True)

        # Final scan over landing pad (not a parking lot, 0 cars / 0 slots)
        gps_pad = {"lat": 21.02820, "lon": 105.85410, "alt_rel_m": 4.0}
        for _ in range(2):
            mgr.ingest_frame([], [], gps=gps_pad, scene_is_parking_lot=False)

        rep = mgr.complete_lap(trigger_reason="ARDUPILOT_MISSION_COMPLETE")
        self.assertEqual(rep["total_vehicles"], 9)
        self.assertEqual(rep["total_slots"], 12)
        self.assertEqual(rep["occupied_slots"], 9)
        self.assertEqual(rep["free_slots"], 3)
        self.assertEqual(rep["occupancy_rate_pct"], 75.0)
        self.assertEqual(rep["last_scan"]["vehicles"], 0)
        self.assertEqual(rep["last_scan"]["total_slots"], 0)
        self.assertEqual(rep["trigger_reason"], "ARDUPILOT_MISSION_COMPLETE")

    def test_stationary_and_revisit_deduplication_prevents_double_counting(self):
        mgr = PatrolLapManager()
        mgr.start_lap(source="uav_hover", trigger_start="manual")

        vehs_base, slots_base = _make_zone_detections(5, 2, prefix="H")
        for f_idx in range(20):
            dx = (f_idx % 3 - 1) * 3.0
            dy = ((f_idx // 3) % 3 - 1) * 2.5
            jitter_slots = [
                {
                    **s,
                    "polygon_xy": [[p[0] + dx, p[1] + dy] for p in s["polygon_xy"]],
                }
                for s in slots_base
            ]
            jitter_vehs = [
                {
                    **v,
                    "bbox_xyxy": [v["bbox_xyxy"][0] + dx, v["bbox_xyxy"][1] + dy, v["bbox_xyxy"][2] + dx, v["bbox_xyxy"][3] + dy],
                    "center_xy": [v["center_xy"][0] + dx, v["center_xy"][1] + dy],
                }
                for v in vehs_base
            ]
            mgr.ingest_frame(jitter_vehs, jitter_slots, world_offset=(0.0, 0.0), scene_is_parking_lot=True)

        rep = mgr.complete_lap(trigger_reason="manual")
        self.assertEqual(rep["total_vehicles"], 5)
        self.assertEqual(rep["total_slots"], 7)
        self.assertEqual(rep["occupied_slots"], 5)
        self.assertEqual(rep["free_slots"], 2)

    def test_ardupilot_mock_mission_completion_generates_consolidated_report(self):
        with TestClient(self.app) as client:
            adm = client.post(
                "/api/auth/login",
                json={"username": os.environ.get("DSMART_ADMIN_USER", "admin_nitro"), "password": os.environ.get("DSMART_ADMIN_PASSWORD", "admin123")},
            )
            self.assertEqual(adm.status_code, 200)
            tok = adm.json()["token"]
            hdrs = {"X-Session-Token": tok}

            self.assertEqual(
                client.post("/api/ardupilot/connect", headers=hdrs, json={"port": "MOCK://SITL-DEMO", "baud": 57600}).status_code,
                200,
            )
            self.assertEqual(
                client.post("/api/ardupilot/arm", headers=hdrs, json={"arm": True, "confirm": True}).status_code,
                200,
            )
            self.assertEqual(
                client.post("/api/ardupilot/takeoff", headers=hdrs, json={"altitude_m": 3.0, "confirm": True}).status_code,
                200,
            )
            # Upload 2 close waypoints (~2m from home, 3m alt) so mock AUTO completes in ~2s
            st0 = client.get("/api/ardupilot/telemetry", headers=hdrs).json()["ardupilot"]
            lat0 = float(st0["home_lat"] or 21.028511)
            lon0 = float(st0["home_lon"] or 105.854167)
            self.assertEqual(
                client.post(
                    "/api/ardupilot/mission/upload",
                    headers=hdrs,
                    json={
                        "waypoints": [
                            {"lat": lat0 + 0.000018, "lon": lon0, "alt": 3.0},
                            {"lat": lat0 + 0.000018, "lon": lon0 + 0.000018, "alt": 3.0},
                        ],
                        "auto_rtl": True,
                    },
                ).status_code,
                200,
            )
            self.assertEqual(
                client.post("/api/ardupilot/mode", headers=hdrs, json={"mode": "AUTO"}).status_code,
                200,
            )

            k230_hdr = {"X-K230-Device-Key": "K230-EDGE-KEY-2026"}
            vehs1, slots1 = _make_zone_detections(2, 1, prefix="Z1")
            vehs2, slots2 = _make_zone_detections(1, 1, prefix="Z2")
            # Shift Zone 2 pixels far enough on canvas so GPS + pixel remain distinct
            for s in slots2:
                s["polygon_xy"] = [[p[0] + 180.0, p[1] + 220.0] for p in s["polygon_xy"]]
            for v in vehs2:
                v["center_xy"] = [v["center_xy"][0] + 180.0, v["center_xy"][1] + 220.0]
                v["bbox_xyxy"] = [v["bbox_xyxy"][0] + 180.0, v["bbox_xyxy"][1] + 220.0, v["bbox_xyxy"][2] + 180.0, v["bbox_xyxy"][3] + 220.0]

            for fid, (vv, ss, sg_ok) in enumerate([
                (vehs1, slots1, True),
                (vehs1, slots1, True),
                (vehs2, slots2, True),
                (vehs2, slots2, True),
                ([], [], False),
            ], start=1):
                r_k = client.post(
                    "/api/k230/telemetry",
                    headers=k230_hdr,
                    json={
                        "board_id": "canmv-k230-mini-01",
                        "frame_id": fid,
                        "width": 1280,
                        "height": 720,
                        "vehicles": vv,
                        "slots": ss,
                        "scene_guard": {"is_parking_lot": sg_ok},
                    },
                )
                self.assertEqual(r_k.status_code, 200)

            deadline = time.time() + 5.0
            completed = False
            while time.time() < deadline:
                ap_st = client.get("/api/ardupilot/telemetry", headers=hdrs).json()["ardupilot"]
                if int(ap_st.get("mission_completed_count", 0)) >= 1:
                    completed = True
                    break
                time.sleep(0.12)
            self.assertTrue(completed, "Mock ArduPilot mission should reach completion")

            latest_resp = client.get("/api/patrol/latest", headers=hdrs)
            self.assertEqual(latest_resp.status_code, 200)
            rep = latest_resp.json()["latest_report"]
            self.assertIsNotNone(rep)
            self.assertGreaterEqual(rep["total_slots"], 4)
            self.assertGreaterEqual(rep["occupied_slots"], 3)
            self.assertEqual(rep["last_scan"]["vehicles"], 0)

            reports_resp = client.get("/api/patrol/reports", headers=hdrs)
            self.assertEqual(reports_resp.status_code, 200)
            self.assertGreaterEqual(len(reports_resp.json()["reports"]), 1)

    def test_k230_patrol_lap_accumulator_and_api_rbac(self):
        acc = K230PatrolLapAccumulator()
        vehs1, slots1 = _make_zone_detections(3, 1, prefix="KA")
        for _ in range(3):
            acc.update(vehs1, slots1, scene_ok=True)
        vehs2, slots2 = _make_zone_detections(2, 2, prefix="KB")
        for s in slots2:
            s["polygon_xy"] = [[p[0], p[1] + 200.0] for p in s["polygon_xy"]]
        for v in vehs2:
            v["bbox_xyxy"] = [v["bbox_xyxy"][0], v["bbox_xyxy"][1] + 200.0, v["bbox_xyxy"][2], v["bbox_xyxy"][3] + 200.0]
        for _ in range(3):
            acc.update(vehs2, slots2, scene_ok=True)
        acc.update([], [], scene_ok=False)

        summary = acc.build_summary(lap_complete=True, trigger_reason="k230_test_lap")
        self.assertEqual(summary["total_vehicles"], 5)
        self.assertEqual(summary["total_slots"], 8)
        self.assertEqual(summary["occupied_slots"], 5)
        self.assertEqual(summary["free_slots"], 3)
        self.assertEqual(summary["last_scan"]["vehicles"], 0)

        with TestClient(self.app) as client:
            k230_res = client.post(
                "/api/k230/telemetry",
                headers={"X-K230-Device-Key": "K230-EDGE-KEY-2026"},
                json={
                    "board_id": "canmv-k230-mini-01",
                    "frame_id": 99,
                    "width": 1280,
                    "height": 720,
                    "vehicles": [],
                    "slots": [],
                    "patrol_lap": summary,
                    "patrol_lap_complete": True,
                },
            )
            self.assertEqual(k230_res.status_code, 200)
            k230_json = k230_res.json()
            self.assertIn("patrol_report", k230_json)
            self.assertEqual(k230_json["patrol_report"]["total_vehicles"], 5)
            self.assertEqual(k230_json["patrol_report"]["free_slots"], 3)

            v_tok = client.post(
                "/api/auth/login",
                json={"username": os.environ.get("DSMART_VIEWER_USER", "operator1"), "password": os.environ.get("DSMART_VIEWER_PASSWORD", "viewer123")},
            ).json()["token"]
            a_tok = client.post(
                "/api/auth/login",
                json={"username": os.environ.get("DSMART_ADMIN_USER", "admin_nitro"), "password": os.environ.get("DSMART_ADMIN_PASSWORD", "admin123")},
            ).json()["token"]

            self.assertEqual(client.get("/api/patrol/reports", headers={"X-Session-Token": v_tok}).status_code, 200)
            self.assertEqual(
                client.post("/api/patrol/start", headers={"X-Session-Token": v_tok}, json={"source": "v"}).status_code,
                403,
            )
            self.assertEqual(
                client.post("/api/patrol/complete", headers={"X-Session-Token": v_tok}, json={"trigger_reason": "v"}).status_code,
                403,
            )
            self.assertEqual(
                client.post("/api/patrol/start", headers={"X-Session-Token": a_tok}, json={"source": "a"}).status_code,
                200,
            )
            c_adm = client.post(
                "/api/patrol/complete",
                headers={"X-Session-Token": a_tok},
                json={
                    "trigger_reason": "admin_test",
                    "total_vehicles": 8,
                    "total_slots": 11,
                    "occupied_slots": 8,
                    "free_slots": 3,
                    "last_scan": {"vehicles": 1, "total_slots": 2, "occupied_slots": 1, "free_slots": 1},
                },
            )
            self.assertEqual(c_adm.status_code, 200)
            self.assertEqual(c_adm.json()["report"]["total_vehicles"], 8)
            self.assertEqual(c_adm.json()["report"]["free_slots"], 3)

    def test_smooth_pan_without_gps_constellation_prevents_naive_summing(self):
        mgr = PatrolLapManager()
        mgr.start_lap(source="video_pan_no_gps", trigger_start="auto")

        # 6 bays in one horizontal row (4 occupied, 2 free) panning -32px/frame in Y across 12 frames = 352px travel, NO GPS
        for t in range(12):
            vehs = []
            slots = []
            cy = 540.0 - t * 32.0
            for i in range(6):
                cx = 160.0 + i * 190.0
                occ = i < 4
                poly = [[cx - 42.0, cy - 52.0], [cx + 42.0, cy - 52.0], [cx + 42.0, cy + 52.0], [cx - 42.0, cy + 52.0]]
                slots.append({
                    "polygon_xy": poly,
                    "occupancy": "occupied" if occ else "free",
                    "confidence": 0.91,
                    "candidate_vehicle_ids": [i] if occ else [],
                })
                if occ:
                    vehs.append({
                        "vehicle_index": i,
                        "bbox_xyxy": [cx - 32.0, cy - 42.0, cx + 32.0, cy + 42.0],
                        "center_xy": [cx, cy],
                        "confidence": 0.90,
                    })
            mgr.ingest_frame(vehs, slots, gps=None, world_offset=(0.0, 0.0), scene_is_parking_lot=True)

        rep = mgr.complete_lap(trigger_reason="video_full_lap_complete")
        self.assertEqual(rep["aggregation_method"], "spatiotemporal_bayesian_constellation_v2")
        self.assertEqual(rep["total_vehicles"], 4)
        self.assertEqual(rep["total_slots"], 6)
        self.assertEqual(rep["occupied_slots"], 4)
        self.assertEqual(rep["free_slots"], 2)

    def test_gps_heading_180_return_pass_and_revisit_car_exit_bayesian_update(self):
        mgr = PatrolLapManager()
        mgr.start_lap(source="uav_2pass", trigger_start="auto")

        # Pass 1 flying North (heading_deg=0): 4 bays (Slots 0,1,2 occupied; Slot 3 free)
        gps_north = {"lat": 21.02850, "lon": 105.85410, "alt_rel_m": 15.0, "heading_deg": 0.0}
        bays = [(300.0, 220.0), (520.0, 220.0), (740.0, 220.0), (960.0, 220.0)]
        for _ in range(3):
            slots, vehs = [], []
            for idx, (cx, cy) in enumerate(bays):
                occ = idx < 3
                slots.append({
                    "polygon_xy": [[cx - 40, cy - 50], [cx + 40, cy - 50], [cx + 40, cy + 50], [cx - 40, cy + 50]],
                    "occupancy": "occupied" if occ else "free",
                    "confidence": 0.92,
                    "candidate_vehicle_ids": [idx] if occ else [],
                })
                if occ:
                    vehs.append({
                        "vehicle_index": idx,
                        "bbox_xyxy": [cx - 30, cy - 40, cx + 30, cy + 40],
                        "center_xy": [cx, cy],
                        "confidence": 0.91,
                    })
            mgr.ingest_frame(vehs, slots, gps=gps_north, scene_is_parking_lot=True)

        # Pass 2 flying South (heading_deg=180): image rotates 180 deg around (640, 360), and car in bay 0 left
        gps_south = {"lat": 21.02850, "lon": 105.85410, "alt_rel_m": 15.0, "heading_deg": 180.0}
        for _ in range(5):
            slots, vehs = [], []
            for idx, (cx0, cy0) in enumerate(bays):
                cx = 1280.0 - cx0
                cy = 720.0 - cy0
                occ = idx in (1, 2)
                slots.append({
                    "polygon_xy": [[cx - 40, cy - 50], [cx + 40, cy - 50], [cx + 40, cy + 50], [cx - 40, cy + 50]],
                    "occupancy": "occupied" if occ else "free",
                    "confidence": 0.92,
                    "candidate_vehicle_ids": [idx] if occ else [],
                })
                if occ:
                    vehs.append({
                        "vehicle_index": idx,
                        "bbox_xyxy": [cx - 30, cy - 40, cx + 30, cy + 40],
                        "center_xy": [cx, cy],
                        "confidence": 0.91,
                    })
            mgr.ingest_frame(vehs, slots, gps=gps_south, scene_is_parking_lot=True)

        rep = mgr.complete_lap(trigger_reason="ARDUPILOT_MISSION_COMPLETE")
        self.assertEqual(rep["total_slots"], 4)
        self.assertEqual(rep["occupied_slots"], 2)
        self.assertEqual(rep["free_slots"], 2)
        self.assertEqual(rep["total_vehicles"], 2)
        self.assertGreaterEqual(rep["reasoning"]["revisit_state_changes"], 1)

    def test_noise_rejection_moving_aisle_car_and_unslotted_parked_car(self):
        mgr = PatrolLapManager()
        mgr.start_lap(source="uav_reasoning", trigger_start="manual")

        vehs_base, slots_base = _make_zone_detections(3, 1, prefix="R")
        for t in range(10):
            slots_t = [dict(s) for s in slots_base]
            vehs_t = [dict(v) for v in vehs_base]
            # Stationary car parked outside painted lines (valid parked car!)
            vehs_t.append({
                "vehicle_index": 50,
                "bbox_xyxy": [890.0, 500.0, 960.0, 590.0],
                "center_xy": [925.0, 545.0],
                "confidence": 0.90,
            })
            # Moving car driving along aisle across 8 frames (+35px/frame = 245px displacement)
            if t < 8:
                mx = 120.0 + t * 35.0
                vehs_t.append({
                    "vehicle_index": 99,
                    "bbox_xyxy": [mx - 30.0, 510.0, mx + 30.0, 570.0],
                    "center_xy": [mx, 540.0],
                    "confidence": 0.91,
                })
            # Single-frame high-confidence false flash at frame 4
            if t == 4:
                slots_t.append({
                    "polygon_xy": [[1060.0, 480.0], [1140.0, 480.0], [1140.0, 580.0], [1060.0, 580.0]],
                    "occupancy": "free",
                    "confidence": 0.95,
                    "candidate_vehicle_ids": [],
                })
                vehs_t.append({
                    "vehicle_index": 88,
                    "bbox_xyxy": [1070.0, 120.0, 1130.0, 190.0],
                    "center_xy": [1100.0, 155.0],
                    "confidence": 0.95,
                })
            mgr.ingest_frame(vehs_t, slots_t, world_offset=(0.0, 0.0), scene_is_parking_lot=True)

        rep = mgr.complete_lap(trigger_reason="manual")
        self.assertEqual(rep["total_slots"], 4)
        self.assertEqual(rep["occupied_slots"], 3)
        self.assertEqual(rep["free_slots"], 1)
        self.assertEqual(rep["total_vehicles"], 4)
        self.assertGreaterEqual(rep["reasoning"]["noise_rejected"], 2)
        self.assertGreaterEqual(rep["reasoning"]["transient_filtered"], 1)
        self.assertEqual(rep["reasoning"]["unslotted_vehicles"], 1)

    def test_k230_accumulator_smooth_pan_and_noise_rejection(self):
        acc = K230PatrolLapAccumulator()
        for t in range(10):
            vehs = []
            slots = []
            cy = 500.0 - t * 28.0
            for i in range(6):
                cx = 160.0 + i * 190.0
                occ = i < 4
                slots.append({
                    "polygon_xy": [[cx - 40, cy - 48], [cx + 40, cy - 48], [cx + 40, cy + 48], [cx - 40, cy + 48]],
                    "occupancy": "occupied" if occ else "free",
                    "confidence": 0.91,
                    "candidate_vehicle_ids": [i] if occ else [],
                })
                if occ:
                    vehs.append({"bbox_xyxy": [cx - 30, cy - 38, cx + 30, cy + 38], "confidence": 0.90})
            if t == 3:
                slots.append({"polygon_xy": [[1120, 480], [1200, 480], [1200, 560], [1120, 560]], "occupancy": "free", "confidence": 0.94})
            acc.update(vehs, slots, scene_ok=True)

        summary = acc.build_summary(lap_complete=True, trigger_reason="k230_pan_test")
        self.assertEqual(summary["aggregation_method"], "spatiotemporal_bayesian_constellation_v2")
        self.assertEqual(summary["total_slots"], 6)
        self.assertEqual(summary["occupied_slots"], 4)
        self.assertEqual(summary["free_slots"], 2)
        self.assertEqual(summary["total_vehicles"], 4)
        self.assertGreaterEqual(summary["reasoning"]["noise_rejected"], 1)

    def test_rotating_camera_cam_step_sim_and_low_conf_unslotted_rejection(self):
        import math

        mgr = PatrolLapManager()
        mgr.start_lap(source="uav_yaw_90", trigger_start="auto")

        bays = [(260.0, 220.0), (480.0, 220.0), (700.0, 220.0), (920.0, 220.0)]

        def _rot_pt(x, y, ang_rad):
            dx, dy = x - 640.0, y - 360.0
            ca, sa = math.cos(ang_rad), math.sin(ang_rad)
            return (640.0 + ca * dx - sa * dy, 360.0 + sa * dx + ca * dy)

        prev_ang = 0.0
        for step_idx in range(10):
            cur_ang = (step_idx * 10.0) * math.pi / 180.0
            d_ang = cur_ang - prev_ang
            prev_ang = cur_ang
            step_sim = None if step_idx == 0 else {"a": math.cos(d_ang), "b": math.sin(d_ang), "tx": 0.0, "ty": 0.0}

            slots_t, vehs_t = [], []
            for idx, (bx, by) in enumerate(bays):
                cx, cy = _rot_pt(bx, by, cur_ang)
                occ = idx < 3
                poly = [
                    list(_rot_pt(bx - 38.0, by - 48.0, cur_ang)),
                    list(_rot_pt(bx + 38.0, by - 48.0, cur_ang)),
                    list(_rot_pt(bx + 38.0, by + 48.0, cur_ang)),
                    list(_rot_pt(bx - 38.0, by + 48.0, cur_ang)),
                ]
                slots_t.append({
                    "polygon_xy": poly,
                    "occupancy": "occupied" if occ else "free",
                    "confidence": 0.91,
                    "candidate_vehicle_ids": [idx] if occ else [],
                })
                if occ:
                    vehs_t.append({
                        "vehicle_index": idx,
                        "bbox_xyxy": [cx - 30.0, cy - 30.0, cx + 30.0, cy + 30.0],
                        "center_xy": [cx, cy],
                        "confidence": 0.90,
                    })
            # Inject recurring low-confidence (0.38) false positive far outside any bay
            fx, fy = _rot_pt(1080.0, 560.0, cur_ang)
            vehs_t.append({
                "vehicle_index": 77,
                "bbox_xyxy": [fx - 45.0, fy - 45.0, fx + 45.0, fy + 45.0],
                "center_xy": [fx, fy],
                "confidence": 0.38,
            })
            mgr.ingest_frame(vehs_t, slots_t, cam_step_sim=step_sim, scene_is_parking_lot=True)

        rep = mgr.complete_lap(trigger_reason="manual")
        self.assertEqual(rep["total_slots"], 4)
        self.assertEqual(rep["occupied_slots"], 3)
        self.assertEqual(rep["free_slots"], 1)
        self.assertEqual(rep["total_vehicles"], 3)
        self.assertEqual(rep["reasoning"]["unslotted_vehicles"], 0)


if __name__ == "__main__":
    unittest.main()
