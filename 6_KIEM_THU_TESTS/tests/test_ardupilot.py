"""Automated tests for ArduPilot MAVLink integration (service + REST API + RBAC)."""
from __future__ import annotations

import asyncio
import json
import math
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

from ardupilot_mavlink_service import ArduPilotMavlinkService, list_serial_ports
from d_smart_park_web_server import create_web_app
from dual_pipeline import DualParkingPipeline
from vehicle_detector import CAR_SHA256
from config_and_types import ParkingSpotResult
from web_integration_service import WebDualStreamManager


class _StubSlot:
    mode = "yolo"
    sha256 = "slot-sha-ap-test"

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


class TestArduPilotIntegration(unittest.TestCase):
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
        pipeline = DualParkingPipeline(
            slot_detector=_StubSlot(),
            car_detector=_StubCar(),
        )
        mgr = WebDualStreamManager(config_path=self.cfg_path, pipeline=pipeline)
        self.app = create_web_app(
            db_path=self.root / "ap_test.db",
            config_path=self.cfg_path,
            stream_manager=mgr,
        )

    def tearDown(self):
        ap = getattr(self.app.state, "ardupilot", None)
        if ap is not None:
            ap.disconnect(silent=True)
        self.tmpdir.cleanup()

    def test_serial_ports_listing_and_invalid_port_error(self):
        ports_info = list_serial_ports()
        self.assertIn("ports", ports_info)
        self.assertTrue(any(p["device"] == "MOCK://SITL-DEMO" and p["is_mock"] for p in ports_info["ports"]))

        svc = ArduPilotMavlinkService()
        with self.assertRaises(ValueError):
            svc.connect("", 57600)
        with self.assertRaises(RuntimeError):
            svc.connect("COM254", 57600)
        svc.disconnect(silent=True)

    def test_ardupilot_rbac_and_mock_flight_lifecycle(self):
        async def call_asgi(method: str, path: str, body: dict | None = None, token: str | None = None):
            headers = [(b"content-type", b"application/json")]
            if token:
                headers.append((b"x-session-token", token.encode("utf-8")))
            raw_body = json.dumps(body).encode("utf-8") if body is not None else b""
            scope = {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": method,
                "scheme": "http",
                "path": path,
                "query_string": b"",
                "headers": headers,
                "client": ("127.0.0.1", 12345),
                "server": ("127.0.0.1", 8000),
            }
            sent = False
            responses = []

            async def receive():
                nonlocal sent
                if not sent:
                    sent = True
                    return {"type": "http.request", "body": raw_body, "more_body": False}
                return {"type": "http.disconnect"}

            async def send(message):
                responses.append(message)

            await self.app(scope, receive, send)
            status_code = next(r["status"] for r in responses if r["type"] == "http.response.start")
            body_bytes = b"".join(r.get("body", b"") for r in responses if r["type"] == "http.response.body")
            return status_code, json.loads(body_bytes.decode("utf-8"))

        async def run_flow():
            # 1. Unauthenticated rejected
            code, _ = await call_asgi("GET", "/api/ardupilot/telemetry")
            self.assertEqual(code, 401)

            # 2. Login viewer & admin
            code, viewer_auth = await call_asgi(
                "POST", "/api/auth/login", {"username": "operator1", "password": "viewer123"}
            )
            self.assertEqual(code, 200)
            vtok = viewer_auth["token"]

            code, admin_auth = await call_asgi(
                "POST", "/api/auth/login", {"username": "admin_nitro", "password": "admin123"}
            )
            self.assertEqual(code, 200)
            atok = admin_auth["token"]

            # 3. Viewer can read ports & telemetry, blocked from control (403)
            code, ports_data = await call_asgi("GET", "/api/ardupilot/ports", token=vtok)
            self.assertEqual(code, 200)
            self.assertTrue(len(ports_data["ports"]) >= 1)

            code, tel_data = await call_asgi("GET", "/api/ardupilot/telemetry", token=vtok)
            self.assertEqual(code, 200)
            self.assertFalse(tel_data["ardupilot"]["connected"])

            for ctrl_path, payload in [
                ("/api/ardupilot/connect", {"port": "MOCK://SITL-DEMO", "baud": 57600}),
                ("/api/ardupilot/mode", {"mode": "RTL"}),
                ("/api/ardupilot/arm", {"arm": True, "confirm": True}),
                ("/api/ardupilot/takeoff", {"altitude_m": 10.0, "confirm": True}),
                ("/api/ardupilot/goto", {"lat": 21.029, "lon": 105.854, "altitude_m": 15.0}),
                ("/api/ardupilot/mission/upload", {"waypoints": [{"lat": 21.029, "lon": 105.854, "alt": 15.0}]}),
            ]:
                code, _ = await call_asgi("POST", ctrl_path, payload, token=vtok)
                self.assertEqual(code, 403, f"Expected 403 for viewer on {ctrl_path}")

            # 4. Admin connects to MOCK://SITL-DEMO
            code, conn_res = await call_asgi(
                "POST", "/api/ardupilot/connect", {"port": "MOCK://SITL-DEMO", "baud": 57600}, token=atok
            )
            self.assertEqual(code, 200)
            ap = conn_res["ardupilot"]
            self.assertTrue(ap["connected"])
            self.assertTrue(ap["is_mock"])
            self.assertEqual(ap["gps_fix_type"], 3)
            self.assertGreater(ap["satellites"], 5)
            for k in ("lat", "lon", "alt_rel_m", "battery_v", "heading_deg"):
                self.assertTrue(math.isfinite(ap[k]))

            # 5. ARM requires confirm=True
            code, _ = await call_asgi("POST", "/api/ardupilot/arm", {"arm": True, "confirm": False}, token=atok)
            self.assertEqual(code, 400)

            code, arm_res = await call_asgi("POST", "/api/ardupilot/arm", {"arm": True, "confirm": True}, token=atok)
            self.assertEqual(code, 200)
            self.assertTrue(arm_res["state"]["armed"])

            # 6. Takeoff, GUIDED Go-To, Mission Upload (3 waypoints), Modes
            code, to_res = await call_asgi(
                "POST", "/api/ardupilot/takeoff", {"altitude_m": 12.0, "confirm": True}, token=atok
            )
            self.assertEqual(code, 200)
            self.assertEqual(to_res["state"]["flight_mode"], "GUIDED")

            code, goto_res = await call_asgi(
                "POST", "/api/ardupilot/goto", {"lat": 21.0291, "lon": 105.8547, "altitude_m": 18.0}, token=atok
            )
            self.assertEqual(code, 200)

            wps = [
                {"lat": 21.0290, "lon": 105.8545, "alt": 15.0},
                {"lat": 21.0292, "lon": 105.8550, "alt": 16.0},
                {"lat": 21.0287, "lon": 105.8551, "alt": 15.0},
            ]
            code, mis_res = await call_asgi(
                "POST", "/api/ardupilot/mission/upload", {"waypoints": wps, "auto_rtl": True}, token=atok
            )
            self.assertEqual(code, 200)
            self.assertEqual(mis_res["count"], 3)

            for m in ("AUTO", "RTL", "LAND"):
                code, m_res = await call_asgi("POST", "/api/ardupilot/mode", {"mode": m}, token=atok)
                self.assertEqual(code, 200)
                self.assertEqual(m_res["mode"], m)

            # Let mock tick advance once & verify finite path/altitude
            await asyncio.sleep(0.25)
            code, latest = await call_asgi("GET", "/api/ardupilot/telemetry", token=atok)
            self.assertEqual(code, 200)
            self.assertGreaterEqual(len(latest["ardupilot"]["flight_path"]), 1)

            # 7. Clear path, clear mission, disconnect
            code, _ = await call_asgi("POST", "/api/ardupilot/clear_path", {}, token=atok)
            self.assertEqual(code, 200)
            code, _ = await call_asgi("POST", "/api/ardupilot/mission/clear", {}, token=atok)
            self.assertEqual(code, 200)
            code, disc_res = await call_asgi("POST", "/api/ardupilot/disconnect", {}, token=atok)
            self.assertEqual(code, 200)
            self.assertFalse(disc_res["ardupilot"]["connected"])

        asyncio.run(run_flow())


if __name__ == "__main__":
    unittest.main()
