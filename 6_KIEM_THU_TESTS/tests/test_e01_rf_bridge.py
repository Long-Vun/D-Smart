"""Automated tests for Ebyte E01-2G4M27SX binary+CRC16 protocol and ESP32 USB bridge."""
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
from esp32_rf_serial_service import (
    E01_MSG_LAP_COMPLETE,
    E01_MSG_LIVE,
    E01_PACKET_SIZE,
    Esp32RfSerialService,
    pack_e01_rf_packet,
    unpack_e01_rf_packet,
)
from k230_mini_cam_streamer import (
    pack_e01_rf_packet as k230_pack_e01_rf_packet,
    unpack_e01_rf_packet as k230_unpack_e01_rf_packet,
)
from vehicle_detector import CAR_SHA256
from web_integration_service import WebDualStreamManager


class _StubSlot:
    mode = "yolo"
    sha256 = "slot-sha-rf-test"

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


class E01RfBridgeTests(unittest.TestCase):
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
            db_path=self.root / "rf_test.db",
            config_path=self.cfg_path,
            stream_manager=mgr,
        )

    def tearDown(self):
        rf = getattr(self.app.state, "rf_service", None)
        if rf is not None:
            rf.disconnect(silent=True)
        ap = getattr(self.app.state, "ardupilot", None)
        if ap is not None:
            ap.disconnect(silent=True)
        self.tmpdir.cleanup()

    def test_k230_and_ground_e01_binary_crc16_parity_and_corruption_rejection(self):
        raw_k230 = k230_pack_e01_rf_packet(
            msg_type=E01_MSG_LAP_COMPLETE,
            lap_number=3,
            frames_scanned=412,
            total_vehicles=14,
            total_slots=18,
            occupied_slots=14,
            free_slots=4,
            last_scan_vehicles=1,
            last_scan_free=0,
            duration_sec=42.5,
            seq=77,
        )
        raw_srv = pack_e01_rf_packet(
            msg_type=E01_MSG_LAP_COMPLETE,
            lap_number=3,
            frames_scanned=412,
            total_vehicles=14,
            total_slots=18,
            occupied_slots=14,
            free_slots=4,
            last_scan_vehicles=1,
            last_scan_free=0,
            duration_sec=42.5,
            seq=77,
        )
        self.assertEqual(len(raw_k230), E01_PACKET_SIZE)
        self.assertEqual(raw_k230, raw_srv)

        dec_srv = unpack_e01_rf_packet(raw_k230)
        dec_k230 = k230_unpack_e01_rf_packet(raw_srv)
        self.assertIsNotNone(dec_srv)
        self.assertIsNotNone(dec_k230)
        self.assertEqual(dec_srv["type"], "lap")
        self.assertEqual(dec_srv["lap_number"], 3)
        self.assertEqual(dec_srv["frames_scanned"], 412)
        self.assertEqual(dec_srv["total_vehicles"], 14)
        self.assertEqual(dec_srv["total_slots"], 18)
        self.assertEqual(dec_srv["occupied_slots"], 14)
        self.assertEqual(dec_srv["free_slots"], 4)
        self.assertEqual(dec_srv["last_scan"]["vehicles"], 1)
        self.assertEqual(dec_srv["last_scan"]["free_slots"], 0)
        self.assertEqual(dec_srv["duration_sec"], 42.5)
        self.assertEqual(dec_srv["seq"], 77)

        # Flip 1 bit in each of the 18 byte positions -> CRC/Sync must reject every single one
        for bit_idx in range(E01_PACKET_SIZE):
            corrupted = bytearray(raw_k230)
            corrupted[bit_idx] ^= 0x01
            self.assertIsNone(unpack_e01_rf_packet(bytes(corrupted)), f"Byte {bit_idx} flip not caught")
            self.assertIsNone(k230_unpack_e01_rf_packet(bytes(corrupted)))

    def test_esp32_rf_service_dedup_and_mock_lifecycle(self):
        svc = Esp32RfSerialService()
        live_ev = []
        lap_ev = []
        svc.set_callbacks(on_live=live_ev.append, on_lap_complete=lap_ev.append)

        try:
            with self.assertRaises(ValueError):
                svc.connect("C:\\evil\\path.txt")

            st = svc.connect("MOCK://E01-DEMO", baud=115200)
            self.assertTrue(st["connected"])
            deadline = time.time() + 3.0
            while time.time() < deadline and len(lap_ev) < 1:
                time.sleep(0.05)

            self.assertGreaterEqual(len(live_ev), 2)
            self.assertEqual(len(lap_ev), 1)
            self.assertEqual(lap_ev[0]["total_vehicles"], 9)
            self.assertEqual(lap_ev[0]["free_slots"], 3)

            # Repeated lap_complete with identical (lap_number, seq) must be deduplicated
            dup_pkt = unpack_e01_rf_packet(
                pack_e01_rf_packet(E01_MSG_LAP_COMPLETE, 1, 360, 9, 12, 9, 3, 0, 0, 36.2, 103)
            )
            r_dup = svc.ingest_json_payload(dup_pkt)
            self.assertTrue(r_dup["duplicate_ignored"])
            self.assertEqual(len(lap_ev), 1)
        finally:
            svc.disconnect(silent=True)

    def test_rf_api_ingest_json_and_rbac(self):
        with TestClient(self.app) as client:
            v_tok = client.post(
                "/api/auth/login",
                json={"username": os.environ.get("DSMART_VIEWER_USER", "operator1"), "password": os.environ.get("DSMART_VIEWER_PASSWORD", "viewer123")},
            ).json()["token"]
            a_tok = client.post(
                "/api/auth/login",
                json={"username": os.environ.get("DSMART_ADMIN_USER", "admin_nitro"), "password": os.environ.get("DSMART_ADMIN_PASSWORD", "admin123")},
            ).json()["token"]

            # Viewer RBAC blocks control endpoints
            self.assertEqual(
                client.post("/api/rf/connect", headers={"X-Session-Token": v_tok}, json={"port": "MOCK://E01-DEMO"}).status_code,
                403,
            )
            self.assertEqual(
                client.post(
                    "/api/rf/ingest_json",
                    headers={"X-Session-Token": v_tok},
                    json={"type": "live", "lap_number": 1, "total_vehicles": 2, "total_slots": 4, "occupied_slots": 2, "free_slots": 2, "seq": 1},
                ).status_code,
                403,
            )

            # Corrupt CRC packet rejected with 400
            bad_res = client.post(
                "/api/rf/ingest_json",
                headers={"X-Session-Token": a_tok},
                json={"type": "error", "crc_ok": False, "crc_errors": 1},
            )
            self.assertEqual(bad_res.status_code, 400)

            # Valid live -> lap complete sequence via Web Serial JSON ingest
            r_live = client.post(
                "/api/rf/ingest_json",
                headers={"X-Session-Token": a_tok},
                json={
                    "schema": "dsmart.rf.e01.v1",
                    "type": "live",
                    "lap_number": 2,
                    "frames_scanned": 120,
                    "total_vehicles": 6,
                    "total_slots": 8,
                    "occupied_slots": 6,
                    "free_slots": 2,
                    "last_scan": {"vehicles": 3, "free_slots": 1},
                    "duration_sec": 15.0,
                    "seq": 201,
                    "crc_ok": True,
                },
            )
            self.assertEqual(r_live.status_code, 200)

            r_lap = client.post(
                "/api/rf/ingest_json",
                headers={"X-Session-Token": a_tok},
                json={
                    "schema": "dsmart.rf.e01.v1",
                    "type": "lap",
                    "lap_number": 2,
                    "frames_scanned": 310,
                    "total_vehicles": 11,
                    "total_slots": 15,
                    "occupied_slots": 11,
                    "free_slots": 4,
                    "last_scan": {"vehicles": 0, "free_slots": 0},
                    "duration_sec": 38.4,
                    "seq": 202,
                    "crc_ok": True,
                },
            )
            self.assertEqual(r_lap.status_code, 200)
            rep = r_lap.json()["latest_patrol_report"]
            self.assertIsNotNone(rep)
            self.assertEqual(rep["total_vehicles"], 11)
            self.assertEqual(rep["total_slots"], 15)
            self.assertEqual(rep["occupied_slots"], 11)
            self.assertEqual(rep["free_slots"], 4)
            self.assertEqual(rep["last_scan"]["vehicles"], 0)
            self.assertEqual(rep["trigger_reason"], "esp32_rf_e01_lap_complete")

            reports_res = client.get("/api/patrol/reports", headers={"X-Session-Token": v_tok})
            self.assertEqual(reports_res.status_code, 200)
            self.assertGreaterEqual(len(reports_res.json()["reports"]), 1)

            st_res = client.get("/api/rf/status", headers={"X-Session-Token": v_tok})
            self.assertEqual(st_res.status_code, 200)
            self.assertEqual(st_res.json()["rf"]["crc_errors"], 1)
            self.assertEqual(st_res.json()["rf"]["rx_lap_reports"], 1)


if __name__ == "__main__":
    unittest.main()
