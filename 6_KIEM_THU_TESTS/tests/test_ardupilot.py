"""Automated tests for ArduPilot MAVLink integration (service + REST API + RBAC)."""
from __future__ import annotations

import asyncio
import json
import math
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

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
        from unittest.mock import patch
        env = patch.dict(os.environ, K230_DEVICE_KEY="test-device-key-no-hardware", K230_BOARD_ID="canmv-k230-mini-01")
        env.start()
        self.addCleanup(env.stop)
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

    def test_gps_raw_int_fallback_mission_protocol_and_set_home(self):
        from pymavlink import mavutil

        svc = ArduPilotMavlinkService()
        # 1. Simulate real-FC GPS_RAW_INT fallback when GLOBAL_POSITION_INT is absent
        with svc._state_lock:
            svc._state["connected"] = True
            svc._state["is_mock"] = False
            svc._state["link_alive"] = True
            svc._last_hb_mono = time.monotonic()

        class _Msg:
            def __init__(self, mtype, **kw):
                self._t = mtype
                for k, v in kw.items():
                    setattr(self, k, v)

            def get_type(self):
                return self._t

        svc._handle_mavlink_message(
            _Msg("GPS_RAW_INT", fix_type=3, satellites_visible=12, eph=95, lat=210300000, lon=1058500000, alt=15000)
        )
        st = svc.get_state()
        self.assertEqual(st["gps_fix_type"], 3)
        self.assertTrue(st["gps_ready"])
        self.assertAlmostEqual(st["lat"], 21.03, places=4)
        self.assertAlmostEqual(st["lon"], 105.85, places=4)
        self.assertAlmostEqual(st["home_lat"], 21.03, places=4)

        # 2. GPS2_RAW fallback overrides weaker GPS1 fix_type=1
        svc._handle_mavlink_message(
            _Msg("GPS_RAW_INT", fix_type=1, satellites_visible=3, eph=999, lat=0, lon=0, alt=0)
        )
        self.assertEqual(svc.get_state()["gps_fix_type"], 1)
        self.assertFalse(svc.get_state()["gps_ready"])
        svc._handle_mavlink_message(
            _Msg("GPS2_RAW", fix_type=3, satellites_visible=11, eph=110, lat=210400000, lon=1058600000, alt=20000)
        )
        st2 = svc.get_state()
        self.assertEqual(st2["gps_fix_type"], 3)
        self.assertTrue(st2["gps_ready"])
        self.assertAlmostEqual(st2["lat"], 21.04, places=4)

        # 3. Real FC rejects AUTO when GPS < 3D Fix
        svc._handle_mavlink_message(
            _Msg("GPS_RAW_INT", fix_type=2, satellites_visible=6, eph=220, lat=210400000, lon=1058600000, alt=20000)
        )
        with self.assertRaises(RuntimeError):
            svc.set_mode("AUTO")

        # 4. Stubbed real-FC Mission Upload (no premature mission_clear_all, float + int requests, NAV_TAKEOFF on ground)
        sent_log = []

        class _StubMav:
            def __init__(self, outer):
                self.outer = outer

            def mission_clear_all_send(self, *args):
                sent_log.append(("CLEAR", args))

            def mission_count_send(self, t_sys, t_comp, count, mtype):
                sent_log.append(("COUNT", count))
                def _drive():
                    time.sleep(0.02)
                    # seq 0 via legacy MISSION_REQUEST (float), rest via MISSION_REQUEST_INT
                    for idx in range(count):
                        req_type = "MISSION_REQUEST" if idx == 0 else "MISSION_REQUEST_INT"
                        svc._handle_mavlink_message(_Msg(req_type, seq=idx))
                        time.sleep(0.01)
                    svc._handle_mavlink_message(_Msg("MISSION_ACK", type=0))
                threading.Thread(target=_drive, daemon=True).start()

            def mission_item_send(self, t_sys, t_comp, seq, frame, cmd, *rest):
                sent_log.append(("ITEM_FLOAT", seq, cmd))

            def mission_item_int_send(self, t_sys, t_comp, seq, frame, cmd, *rest):
                sent_log.append(("ITEM_INT", seq, cmd))

        stub_conn = SimpleNamespace(mav=None)
        stub_conn.mav = _StubMav(stub_conn)
        svc._conn = stub_conn
        with svc._state_lock:
            svc._state["alt_rel_m"] = 0.0

        res = svc.upload_mission([{"lat": 21.041, "lon": 105.861, "alt": 18.0}], auto_rtl=True)
        self.assertEqual(res["count"], 1)
        self.assertFalse(any(x[0] == "CLEAR" for x in sent_log))
        self.assertTrue(any(x[0] == "COUNT" and x[1] == 4 for x in sent_log))
        self.assertTrue(any(x[0] == "ITEM_FLOAT" and x[1] == 0 for x in sent_log))
        self.assertTrue(
            any(x[0] == "ITEM_INT" and x[1] == 1 and x[2] == mavutil.mavlink.MAV_CMD_NAV_TAKEOFF for x in sent_log)
        )
        svc._conn = None

        # 5. API set_home RBAC + MOCK AUTO auto-arm & movement using self.app
        async def call_asgi(method, path, body=None, token=None):
            raw_body = json.dumps(body).encode("utf-8") if body is not None else b""
            headers = [(b"host", b"127.0.0.1:8000")]
            if body is not None:
                headers.append((b"content-type", b"application/json"))
            if token:
                headers.append((b"x-session-token", token.encode("utf-8")))
            scope = {
                "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
                "scheme": "http", "method": method, "path": path, "raw_path": path.encode("ascii"),
                "query_string": b"", "headers": headers,
                "client": ("127.0.0.1", 12345), "server": ("127.0.0.1", 8000),
            }
            sent_body = False
            resp = {"status": 500, "chunks": []}

            async def receive():
                nonlocal sent_body
                if not sent_body:
                    sent_body = True
                    return {"type": "http.request", "body": raw_body, "more_body": False}
                return {"type": "http.disconnect"}

            async def send(msg):
                if msg["type"] == "http.response.start":
                    resp["status"] = msg["status"]
                elif msg["type"] == "http.response.body":
                    resp["chunks"].append(msg.get("body", b""))

            await self.app(scope, receive, send)
            raw = b"".join(resp["chunks"])
            return resp["status"], json.loads(raw.decode("utf-8")) if raw else {}

        async def run_mock_home_and_auto():
            _, v_auth = await call_asgi("POST", "/api/auth/login", {"username": "operator1", "password": "viewer123"})
            _, a_auth = await call_asgi("POST", "/api/auth/login", {"username": "admin_nitro", "password": "admin123"})
            viewer_tok = v_auth["token"]
            admin_tok = a_auth["token"]

            await call_asgi("POST", "/api/ardupilot/connect", {"port": "MOCK://SITL-DEMO", "baud": 57600}, token=admin_tok)
            v_code, _ = await call_asgi("POST", "/api/ardupilot/set_home", {"lat": 21.0500, "lon": 105.8000}, token=viewer_tok)
            self.assertEqual(v_code, 403)
            h_code, h_res = await call_asgi("POST", "/api/ardupilot/set_home", {"lat": 21.0500, "lon": 105.8000}, token=admin_tok)
            self.assertEqual(h_code, 200)
            self.assertAlmostEqual(h_res["state"]["home_lat"], 21.05, places=4)
            self.assertAlmostEqual(h_res["state"]["lat"], 21.05, places=4)

            # Upload waypoint & switch to AUTO while DISARMED -> auto-arms and climbs
            u_code, _ = await call_asgi(
                "POST",
                "/api/ardupilot/mission/upload",
                {"waypoints": [{"lat": 21.0510, "lon": 105.8010, "alt": 15.0}], "auto_rtl": True},
                token=admin_tok,
            )
            self.assertEqual(u_code, 200)
            a_code, a_res = await call_asgi("POST", "/api/ardupilot/mode", {"mode": "AUTO"}, token=admin_tok)
            self.assertEqual(a_code, 200)
            self.assertTrue(a_res["state"]["armed"])
            await asyncio.sleep(0.35)
            _, t_res = await call_asgi("GET", "/api/ardupilot/telemetry", token=admin_tok)
            self.assertGreater(t_res["ardupilot"]["alt_rel_m"], 0.1)
            await call_asgi("POST", "/api/ardupilot/disconnect", {}, token=admin_tok)

        asyncio.run(run_mock_home_and_auto())

    def test_webserial_mavlink_bridge_rbac_heartbeat_and_bidirectional_tx(self):
        from fastapi.testclient import TestClient
        from pymavlink.dialects.v20 import ardupilotmega as mav_apm

        with TestClient(self.app) as client:
            v_tok = client.post("/api/auth/login", json={"username": "operator1", "password": "viewer123"}).json()["token"]
            a_tok = client.post("/api/auth/login", json={"username": "admin_nitro", "password": "admin123"}).json()["token"]

            # 1. Invalid token (4401) and Viewer token (4403) rejected
            for bad_tok in ("invalid_tok", v_tok):
                with self.assertRaises(Exception):
                    with client.websocket_connect(f"/ws/ardupilot/webserial?token={bad_tok}&baud=57600"):
                        pass

            # 2. Admin WebSocket bridge accepts, receives MAVLink binary frames, and emits outbound commands
            mav_fc = mav_apm.MAVLink(None, srcSystem=1, srcComponent=1)
            hb_pkt = mav_fc.heartbeat_encode(
                type=mav_apm.MAV_TYPE_QUADROTOR,
                autopilot=mav_apm.MAV_AUTOPILOT_ARDUPILOTMEGA,
                base_mode=mav_apm.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED,
                custom_mode=5,  # ArduCopter LOITER
                system_status=mav_apm.MAV_STATE_STANDBY,
            ).pack(mav_fc)
            gpos_pkt = mav_fc.global_position_int_encode(
                time_boot_ms=1000,
                lat=210285110,
                lon=1058541670,
                alt=15000,
                relative_alt=4200,
                vx=0,
                vy=0,
                vz=0,
                hdg=9000,
            ).pack(mav_fc)
            sys_pkt = mav_fc.sys_status_encode(
                onboard_control_sensors_present=0,
                onboard_control_sensors_enabled=0,
                onboard_control_sensors_health=0,
                load=120,
                voltage_battery=16400,
                current_battery=85,
                battery_remaining=88,
                drop_rate_comm=0,
                errors_comm=0,
                errors_count1=0,
                errors_count2=0,
                errors_count3=0,
                errors_count4=0,
            ).pack(mav_fc)

            with client.websocket_connect(f"/ws/ardupilot/webserial?token={a_tok}&baud=57600") as ws:
                ready_msg = ws.receive_json()
                self.assertEqual(ready_msg.get("type"), "bridge_ready")
                self.assertEqual(ready_msg.get("port"), "WEBSERIAL://USB-FC")

                ws.send_bytes(hb_pkt + gpos_pkt + sys_pkt)

                conn_msg = None
                rx_binary_chunks = []
                for _ in range(12):
                    pkt = ws.receive()
                    if pkt.get("text"):
                        data = json.loads(pkt["text"])
                        if data.get("type") == "connected":
                            conn_msg = data
                            break
                        if data.get("type") == "error":
                            self.fail(f"WebSerial bridge error: {data}")
                    elif pkt.get("bytes"):
                        rx_binary_chunks.append(pkt["bytes"])
                    if conn_msg is not None and rx_binary_chunks:
                        break

                self.assertIsNotNone(conn_msg)
                ap_st = conn_msg["ardupilot"]
                self.assertTrue(ap_st["connected"])
                self.assertEqual(ap_st["port"], "WEBSERIAL://USB-FC")
                self.assertEqual(ap_st["flight_mode"], "LOITER")
                self.assertGreater(len(rx_binary_chunks), 0)

                # Send extra telemetry frames over active bridge and confirm live state updates
                ws.send_bytes(gpos_pkt + sys_pkt)
                time.sleep(0.15)
                tel_resp = client.get("/api/ardupilot/telemetry", headers={"X-Session-Token": a_tok}).json()["ardupilot"]
                self.assertAlmostEqual(tel_resp["battery_v"], 16.4, places=1)
                self.assertAlmostEqual(tel_resp["alt_rel_m"], 4.2, places=1)

    def test_uav_gcs_mission_wpl_and_verification_helpers(self):
        from uav_gcs_mission import (
            MAV_CMD_NAV_LAND,
            MAV_CMD_NAV_SPLINE_WAYPOINT,
            MAV_CMD_NAV_TAKEOFF,
            MAV_CMD_NAV_WAYPOINT,
            format_qgc_waypoints_text,
            make_home_item,
            make_waypoint_item,
            parse_qgc_waypoints_text,
            prepare_mission_upload,
            select_takeoff_item,
            verify_uploaded_mission,
        )

        home = make_home_item(20.9834973, 105.7977673, 14.5)
        items = [
            make_waypoint_item(20.9835, 105.7978, 15.0, 1, MAV_CMD_NAV_WAYPOINT),
            make_waypoint_item(20.9836, 105.7979, 18.0, 2, MAV_CMD_NAV_SPLINE_WAYPOINT),
            make_waypoint_item(20.9837, 105.7980, 0.0, 3, MAV_CMD_NAV_LAND),
        ]
        promoted = select_takeoff_item(items, 1)
        self.assertEqual(promoted[0]["cmd"], MAV_CMD_NAV_TAKEOFF)
        self.assertAlmostEqual(promoted[0]["lat"], 20.9836, places=4)
        self.assertEqual([it["seq"] for it in promoted], [1, 2, 3])

        wpl = format_qgc_waypoints_text(home, promoted)
        parsed_home, parsed_items = parse_qgc_waypoints_text(wpl)
        self.assertAlmostEqual(parsed_home["lat"], 20.9834973, places=6)
        self.assertEqual(len(parsed_items), 3)
        self.assertEqual(parsed_items[0]["cmd"], MAV_CMD_NAV_TAKEOFF)

        prepared = prepare_mission_upload(parsed_home, parsed_items, require_takeoff=True)
        self.assertEqual(len(prepared), 4)
        # Equivalent frame 3 vs 6 passes readback verification
        actual = [dict(x) for x in prepared]
        actual[1]["frame"] = 6
        verify_uploaded_mission(prepared, actual)

        # Coordinate shift > 0.5m raises ValueError
        bad = [dict(x) for x in actual]
        bad[2]["lat"] = bad[2]["lat"] + 0.001
        with self.assertRaises(ValueError):
            verify_uploaded_mission(prepared, bad)

    def test_hanoi_readonly(self):
        from fastapi.testclient import TestClient
        from unittest.mock import patch
        with TestClient(self.app) as client, patch('flood_weather.HanoiCache.get') as get:
            url = '/api/flood/hanoi'
            self.assertEqual(client.get(url).status_code,401)
            tok=client.post("/api/auth/login",json={"username":"operator1","password":"viewer123"}).json()["token"]
            client.headers.update({"X-Session-Token":tok})
            names = [x["name"] for x in client.get(url+"?catalog=true").json()]
            self.assertIn("Triều Khúc",names)
            self.assertIn("Ba Đình",names)
            get.assert_not_called()
            get.return_value=[{"name":"Ba Đình"}]
            self.assertEqual(client.get(url).json(),get.return_value)

    def test_flood_readonly(self):
        from fastapi.testclient import TestClient
        from unittest.mock import patch
        from flood_weather import WeatherCache
        url = "/api/flood/forecast?lat=21&lon=105"
        with TestClient(self.app) as client, patch.object(WeatherCache,"get") as fetch:
            self.assertEqual(client.get(url).status_code,401)
            token = client.post("/api/auth/login",json={"username":"operator1","password":"viewer123"}).json()["token"]
            client.headers.update({"X-Session-Token":token})
            self.assertEqual(client.get(url.replace("lat=21","lat=91")).status_code,422)
            fetch.assert_not_called()
            fetch.side_effect = TimeoutError()
            self.assertEqual(client.get(url).status_code,503)
            from urllib.error import HTTPError
            for error,status in ((HTTPError(url,429,"Quota",{},None),429),
                                 (HTTPError(url,500,"Server",{},None),502),
                                 (OSError("network"),503),(ValueError("missing"),502)):
                fetch.side_effect = error
                self.assertEqual(client.get(url).status_code,status)
            fetch.side_effect = None
            fetch.return_value = {"fetched":100}
            self.assertEqual(client.get(url).json()["fetched"],100)

    def test_slot_sqlite_and_readonly_fallback(self):
        from fastapi.testclient import TestClient
        from unittest.mock import patch
        import sqlite3
        import d_smart_park_web_server as server
        url = "/api/ardupilot/mission/slots"
        with TestClient(self.app) as client:
            token = client.post("/api/auth/login", json={"username":"admin_nitro","password":"admin123"}).json()["token"]
            client.headers.update({"X-Session-Token":token})
            original = client.get(url+"/1").json()
            self.assertEqual(original["source"], "file")
            second = client.get(url+"/2").json()
            data = {"home":original["home"], "waypoints":original["waypoints"][:3]}
            with patch.object(server, "MISSION_SLOT_DIR", self.root/"absent"):
                saved = client.post(url+"/1", json=data)
                self.assertEqual(saved.status_code, 200, saved.text)
                self.assertFalse((self.root/"absent").exists())
                self.assertEqual(client.get(url+"/1").json()["waypoints"], data["waypoints"])
            self.assertEqual(client.get(url).json()["slots"][0]["count"], 3)
            self.assertEqual(client.get(url+"/2").json(), second)
            self.assertEqual(client.post(url+"/1",json={"waypoints":[]}).status_code,400)
            with patch.object(server.DSmartParkDatabase, "write_mission_slot", side_effect=sqlite3.OperationalError()):
                self.assertEqual(client.post(url+"/1", json={"wpl_text":second["wpl_text"]}).status_code,503)
            wpl = server.DSmartParkDatabase(self.root/"ap_test.db").read_mission_slot(1)
            self.assertEqual(wpl, client.get(url+"/1").json()["wpl_text"])
            self.assertEqual(len(server.parse_qgc_waypoints_text(wpl)[1]),3)

    def test_uav_gcs_observer_slots_land_at_and_verified_readback(self):
        from fastapi.testclient import TestClient

        with TestClient(self.app) as client:
            v_tok = client.post("/api/auth/login", json={"username": "operator1", "password": "viewer123"}).json()["token"]
            a_tok = client.post("/api/auth/login", json={"username": "admin_nitro", "password": "admin123"}).json()["token"]
            v_hdr = {"X-Session-Token": v_tok}
            a_hdr = {"X-Session-Token": a_tok}

            # 1. Mission slots list & load bundled mission_1 / mission_2
            slots_resp = client.get("/api/ardupilot/mission/slots", headers=v_hdr)
            self.assertEqual(slots_resp.status_code, 200)
            slots = slots_resp.json()["slots"]
            self.assertEqual(len(slots), 2)
            self.assertTrue(all(s["exists"] and s["valid"] for s in slots))

            s1 = client.get("/api/ardupilot/mission/slots/1", headers=v_hdr).json()
            self.assertGreaterEqual(len(s1["waypoints"]), 20)

            # Viewer cannot overwrite slots or toggle observer-only
            self.assertEqual(
                client.post("/api/ardupilot/observer", headers=v_hdr, json={"observer_only": True}).status_code,
                403,
            )
            self.assertEqual(
                client.post("/api/ardupilot/mission/slots/2", headers=v_hdr, json={"wpl_text": s1["wpl_text"]}).status_code,
                403,
            )

            # 2. Connect MOCK, test vehicle profile, parse/export WPL
            client.post("/api/ardupilot/connect", headers=a_hdr, json={"port": "MOCK://SITL-DEMO", "baud": 57600})
            v_up = client.post(
                "/api/ardupilot/vehicle",
                headers=a_hdr,
                json={"vehicle_name": "K230-PATROL", "vehicle_type": "VTOL"},
            )
            self.assertEqual(v_up.status_code, 200)
            self.assertEqual(v_up.json()["state"]["vehicle_type"], "VTOL")

            # 3. Observer-only locks flight & mission control with 403
            obs_on = client.post("/api/ardupilot/observer", headers=a_hdr, json={"observer_only": True})
            self.assertEqual(obs_on.status_code, 200)
            self.assertTrue(obs_on.json()["observer_only"])

            for blocked_url, payload in [
                ("/api/ardupilot/mode", {"mode": "RTL"}),
                ("/api/ardupilot/arm", {"arm": True, "confirm": True}),
                ("/api/ardupilot/takeoff", {"altitude_m": 10.0, "confirm": True}),
                ("/api/ardupilot/goto", {"lat": 21.029, "lon": 105.854, "altitude_m": 15.0}),
                ("/api/ardupilot/land_at", {"lat": 21.029, "lon": 105.854}),
                ("/api/ardupilot/set_home", {"lat": 21.029, "lon": 105.854}),
                ("/api/ardupilot/mission/upload", {"waypoints": [{"lat": 21.029, "lon": 105.854, "alt": 15.0}]}),
                ("/api/ardupilot/mission/clear", {}),
            ]:
                self.assertEqual(
                    client.post(blocked_url, headers=a_hdr, json=payload).status_code,
                    403,
                    f"Observer-only should block {blocked_url}",
                )

            # Disable observer-only and verify QGC mission upload + readback + download + land_at
            client.post("/api/ardupilot/observer", headers=a_hdr, json={"observer_only": False})
            qgc_up = client.post(
                "/api/ardupilot/mission/upload",
                headers=a_hdr,
                json={
                    "home": s1["home"],
                    "waypoints": s1["waypoints"][:3],
                    "auto_rtl": True,
                    "verify_readback": True,
                },
            )
            self.assertEqual(qgc_up.status_code, 200)
            self.assertTrue(qgc_up.json()["verified"])

            dl = client.get("/api/ardupilot/mission/download", headers=a_hdr)
            self.assertEqual(dl.status_code, 200)
            self.assertIn("QGC WPL 110", dl.json()["wpl_text"])

            land_res = client.post("/api/ardupilot/land_at", headers=a_hdr, json={"lat": 20.9835, "lon": 105.7977})
            self.assertEqual(land_res.status_code, 200)
            self.assertEqual(land_res.json()["state"]["flight_mode"], "LAND")

        # 4. Stubbed real-FC QGC Upload WITH Readback Verification
        from pymavlink import mavutil
        svc = self.app.state.ardupilot
        svc.disconnect(silent=True)
        with svc._state_lock:
            svc._state["connected"] = True
            svc._state["is_mock"] = False
            svc._state["link_alive"] = True
            svc._last_hb_mono = time.monotonic()
            svc._state["gps_fix_type"] = 3
            svc._state["gps_ready"] = True

        stored_on_fc = []

        class _Msg:
            def __init__(self, mtype, **kw):
                self._t = mtype
                for k, v in kw.items():
                    setattr(self, k, v)

            def get_type(self):
                return self._t

        class _QgcVerifyMav:
            def mission_count_send(self, t_sys, t_comp, count, mtype=0):
                stored_on_fc.clear()
                def _drive_up():
                    time.sleep(0.01)
                    for idx in range(count):
                        svc._handle_mavlink_message(_Msg("MISSION_REQUEST_INT", seq=idx))
                        time.sleep(0.01)
                    svc._handle_mavlink_message(_Msg("MISSION_ACK", type=0))
                threading.Thread(target=_drive_up, daemon=True).start()

            def mission_item_int_send(self, t_sys, t_comp, seq, frame, cmd, current, auto, p1, p2, p3, p4, x, y, z, mtype=0):
                stored_on_fc.append(
                    {"seq": seq, "frame": frame, "command": cmd, "current": current, "autocontinue": auto,
                     "param1": p1, "param2": p2, "param3": p3, "param4": p4, "x": x, "y": y, "z": z}
                )

            def mission_request_list_send(self, t_sys, t_comp):
                def _drive_cnt():
                    time.sleep(0.01)
                    svc._handle_mavlink_message(_Msg("MISSION_COUNT", count=len(stored_on_fc)))
                threading.Thread(target=_drive_cnt, daemon=True).start()

            def mission_request_int_send(self, t_sys, t_comp, seq):
                def _drive_item():
                    time.sleep(0.01)
                    svc._handle_mavlink_message(_Msg("MISSION_ITEM_INT", **stored_on_fc[seq]))
                threading.Thread(target=_drive_item, daemon=True).start()

            def mission_ack_send(self, t_sys, t_comp, res):
                pass

            def mission_set_current_send(self, t_sys, t_comp, seq):
                svc._handle_mavlink_message(_Msg("MISSION_CURRENT", seq=seq))

        svc._conn = SimpleNamespace(mav=_QgcVerifyMav())
        res_v = svc.upload_mission(
            [
                {"cmd": int(mavutil.mavlink.MAV_CMD_NAV_TAKEOFF), "lat": 0.0, "lon": 0.0, "alt": 15.0},
                {"cmd": int(mavutil.mavlink.MAV_CMD_NAV_WAYPOINT), "lat": 20.9835, "lon": 105.7977, "alt": 15.0},
            ],
            auto_rtl=True,
            verify_readback=True,
        )
        self.assertTrue(res_v["verified"])
        self.assertEqual(res_v["state"]["mission_current_seq"], 1)
        svc._conn = None

    def test_k230_wireless_mavlink_ws_bridge_and_arm_prearm_diagnostics(self):
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        from pymavlink.dialects.v20 import ardupilotmega as mav_apm
        import k230_mini_cam_streamer as ks

        svc = self.app.state.ardupilot
        svc.disconnect(silent=True)

        # 1. Backend /ws/k230/mavlink rejects invalid device key and bridges 2-way MAVLink2 when valid
        with TestClient(self.app) as client:
            with self.assertRaises(Exception):
                with client.websocket_connect("/ws/k230/mavlink?key=WRONG-KEY&baud=57600"):
                    pass

            a_tok = client.post(
                "/api/auth/login",
                json={"username": "admin_nitro", "password": "admin123"},
            ).json()["token"]

            mav_fc = mav_apm.MAVLink(None, srcSystem=1, srcComponent=1)
            hb_pkt = mav_fc.heartbeat_encode(
                type=mav_apm.MAV_TYPE_QUADROTOR,
                autopilot=mav_apm.MAV_AUTOPILOT_ARDUPILOTMEGA,
                base_mode=mav_apm.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED,
                custom_mode=0,  # STABILIZE
                system_status=mav_apm.MAV_STATE_STANDBY,
            ).pack(mav_fc)
            ack_pkt = mav_fc.command_ack_encode(
                command=mav_apm.MAV_CMD_COMPONENT_ARM_DISARM,
                result=mav_apm.MAV_RESULT_ACCEPTED,
            ).pack(mav_fc)

            with client.websocket_connect("/ws/k230/mavlink?baud=57600&board_id=canmv-k230-mini-01", headers={"X-K230-Device-Key": "test-device-key-no-hardware"}) as ws:
                ready_msg = ws.receive_json()
                self.assertEqual(ready_msg.get("type"), "bridge_ready")
                self.assertEqual(ready_msg.get("port"), "K230-WIFI://canmv-k230-mini-01")

                ws.send_bytes(hb_pkt)
                conn_msg = None
                for _ in range(30):
                    pkt = ws.receive()
                    if pkt.get("text"):
                        data = json.loads(pkt["text"])
                        if data.get("type") == "connected":
                            conn_msg = data
                            break
                        if data.get("type") == "error":
                            self.fail(f"K230 MAVLink WS bridge error: {data}")
                self.assertIsNotNone(conn_msg)
                self.assertEqual(conn_msg["ardupilot"]["port"], "K230-WIFI://canmv-k230-mini-01")
                self.assertEqual(conn_msg["ardupilot"]["flight_mode"], "STABILIZE")

                # Trigger POST /api/ardupilot/arm in worker thread and verify binary MAVLink command reaches K230 WS
                arm_result = {}

                def _call_arm():
                    arm_result["resp"] = client.post(
                        "/api/ardupilot/arm",
                        headers={"X-Session-Token": a_tok},
                        json={"arm": True, "force": False, "confirm": True, "link_id": conn_msg["ardupilot"]["link_id"]},
                    )

                t_arm = threading.Thread(target=_call_arm, daemon=True)
                t_arm.start()
                got_arm_bytes = False
                rx_parser = mav_apm.MAVLink(None)
                for _ in range(40):
                    pkt_out = ws.receive()
                    if pkt_out.get("bytes"):
                        for b in pkt_out["bytes"]:
                            m_out = rx_parser.parse_char(bytes([b]))
                            if m_out is not None and m_out.get_type() == "COMMAND_LONG" and int(m_out.command) == int(mav_apm.MAV_CMD_COMPONENT_ARM_DISARM):
                                self.assertEqual(float(m_out.param1), 1.0)
                                self.assertEqual(float(m_out.param2), 0.0)
                                got_arm_bytes = True
                                ws.send_bytes(ack_pkt)
                                ws.send_bytes(mav_fc.heartbeat_encode(2, 3, 129, 0, 4).pack(mav_fc))
                        if got_arm_bytes:
                            break
                t_arm.join(timeout=5.0)
                self.assertTrue(got_arm_bytes)
                self.assertIn("resp", arm_result)
                self.assertEqual(arm_result["resp"].status_code, 200)
                self.assertEqual(arm_result["resp"].json()["ack"], "ACCEPTED")

        # 2. Direct ArduPilotMavlinkService PreArm STATUSTEXT diagnostic and protection against bypass
        svc.disconnect(silent=True)
        with svc._state_lock:
            svc._state["connected"] = True
            svc._state["is_mock"] = False
            svc._state["link_alive"] = True
            svc._last_hb_mono = time.monotonic()

        recorded_cmds = []

        class _ArmStubMav:
            def command_long_send(self, t_sys, t_comp, cmd_id, conf, p1, p2, p3, p4, p5, p6, p7):
                recorded_cmds.append((cmd_id, p1, p2))
                def _reply():
                    time.sleep(0.02)
                    if p2 == 0.0:
                        svc._handle_mavlink_message(SimpleNamespace(get_type=lambda: "STATUSTEXT", text=b"PreArm: Need 3D Fix\x00", severity=4))
                        svc._handle_mavlink_message(SimpleNamespace(get_type=lambda: "COMMAND_ACK", command=cmd_id, result=4))
                    else:
                        svc._handle_mavlink_message(SimpleNamespace(get_type=lambda: "COMMAND_ACK", command=cmd_id, result=0))
                threading.Thread(target=_reply, daemon=True).start()

        svc._conn = SimpleNamespace(mav=_ArmStubMav())
        with self.assertRaises(RuntimeError) as ctx_err:
            svc.arm_disarm(arm=True, force=False, confirm=True)
        self.assertIn("PreArm: Need 3D Fix", str(ctx_err.exception))
        with self.assertRaises(ValueError):
            svc.arm_disarm(arm=True, force=True, confirm=True)
        self.assertEqual(len(recorded_cmds), 1)
        self.assertEqual(recorded_cmds[-1][2], 0.0)
        svc._conn = None

        # 3. K230 Firmware _K230MavlinkWsBridge UART <-> WS binary forwarding
        class _FakeUart:
            def __init__(self):
                self._rx = bytearray()
                self.tx = bytearray()

            def feed_from_fc(self, data: bytes):
                self._rx.extend(data)

            def any(self):
                return len(self._rx)

            def read(self, n=-1):
                if n is None or n < 0:
                    out = bytes(self._rx)
                    self._rx.clear()
                    return out
                out = bytes(self._rx[:n])
                del self._rx[:n]
                return out

            def write(self, data):
                self.tx.extend(data)
                return len(data)

        cmd_from_web = b"\xfd\x09\x00\x00\x01\xff\xbe\x4c\x00\x00\x00\x00"
        srv_ws_bin = bytes([0x82, len(cmd_from_web)]) + cmd_from_web

        class _FakeMpWsSock:
            def __init__(self, rx_bytes: bytes):
                self._rx = bytearray(rx_bytes)
                self.tx = bytearray()

            def write(self, data):
                self.tx.extend(data)
                return len(data)

            def read(self, n=-1):
                if n is None or n < 0:
                    out = bytes(self._rx)
                    self._rx.clear()
                    return out
                out = bytes(self._rx[:n])
                del self._rx[:n]
                return out

            def readline(self):
                idx = self._rx.find(b"\n")
                if idx < 0:
                    out = bytes(self._rx)
                    self._rx.clear()
                    return out
                out = bytes(self._rx[: idx + 1])
                del self._rx[: idx + 1]
                return out

            def close(self):
                pass

        fake_uart = _FakeUart()
        fake_sock = _FakeMpWsSock(
            b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n" + srv_ws_bin
        )
        bridge = ks._K230MavlinkWsBridge("https://d-smart-1.onrender.com", device_key="K230-EDGE-KEY-2026", uart_obj=fake_uart)
        # Boot noise without MAVLink start byte must NOT connect prematurely
        fake_uart.feed_from_fc(b"BOOT_NOISE")
        self.assertFalse(bridge.step())
        self.assertFalse(bridge.seen_mavlink)

        # Feed real MAVLink v2 packet starting with 0xFD
        fc_mav = b"\xfd\x09\x00\x00\x00\x01\x01\x00\x00\x00HEARTBEAT_XY"
        fake_uart.feed_from_fc(fc_mav)

        class _PollAll:
            def register(self, *_a):
                pass
            def poll(self, _t=0):
                return [(fake_sock, 1)] if len(fake_sock._rx) > 0 else []

        with patch.object(ks, "_open_k230_tcp_socket", return_value=fake_sock), \
             patch.dict(sys.modules, {"select": SimpleNamespace(poll=lambda: _PollAll(), POLLIN=1)}):
            self.assertTrue(bridge.step())
        self.assertTrue(bridge.seen_mavlink)
        self.assertNotIn(b"?key=", bytes(fake_sock.tx))
        wire = bytes(fake_sock.tx).split(b"\r\n\r\n", 1)[1]
        self.assertTrue(wire[1] & 128)
        self.assertEqual(fc_mav, bytes(byte ^ wire[2+i%4] for i, byte in enumerate(wire[6:])))
        self.assertEqual(bytes(fake_uart.tx), cmd_from_web)
        self.assertGreaterEqual(bridge.tx_packets, 1)
        self.assertEqual(bridge.rx_packets, 1)

    def test_k230_auto_requires_current_fc_mission_navigation_and_arm(self):
        from unittest.mock import Mock
        svc = ArduPilotMavlinkService()
        svc._conn = SimpleNamespace(mav=Mock())
        svc._state.update(connected=True, link_alive=True, mav_type=2, gps_fix_type=3,
                          flight_mode="LOITER", mission_verified=True, mission_id="current",
                          mission_current_seq=1)
        svc._last_hb_mono = svc._last_fix_mono = svc._last_global_pos_ts = time.monotonic()
        with self.assertRaisesRegex(RuntimeError, "chưa ARM"):
            svc.set_mode("AUTO", True, "current")
        svc._state["armed"] = True
        with self.assertRaisesRegex(RuntimeError, "xác nhận"):
            svc.set_mode("AUTO", False, "current")
        with self.assertRaisesRegex(RuntimeError, "Mission"):
            svc.set_mode("AUTO", True, "previous")
        svc._last_fix_mono -= 10
        with self.assertRaisesRegex(RuntimeError, "GPS"):
            svc.set_mode("AUTO", True, "current")
        svc._last_hb_mono -= 10
        with self.assertRaisesRegex(RuntimeError, "HEARTBEAT"):
            svc.set_mode("RTL")
        svc._conn.mav.command_long_send.assert_not_called()
        self.assertFalse(svc.get_state()["mission_active"])

    def test_rejected_auto_wrong_source_and_no_ack_never_report_success(self):
        from pymavlink.dialects.v20 import ardupilotmega as mav
        from unittest.mock import Mock
        svc = ArduPilotMavlinkService()
        svc._conn = SimpleNamespace(mav=Mock())
        svc._state.update(connected=True, link_alive=True, armed=True, mav_type=2, gps_fix_type=3,
                          flight_mode="LOITER", mission_verified=True, mission_id="current",
                          mission_current_seq=1)
        svc._last_hb_mono = svc._last_fix_mono = svc._last_global_pos_ts = time.monotonic()
        starts = []
        svc.set_patrol_callbacks(starts.append, None)
        def feed(system, component, message):
            fc = mav.MAVLink(None, srcSystem=system, srcComponent=component)
            svc._handle_mavlink_message(fc.parse_char(message(fc).pack(fc)))
        def reply(*args):
            feed(9, 1, lambda fc: fc.heartbeat_encode(2, 3, 129, 3, 4))
            feed(1, 1, lambda fc: fc.heartbeat_encode(2, 12, 129, 3, 4))
            feed(1, 42, lambda fc: fc.command_ack_encode(176, 0))
            self.assertFalse(svc._pending_cmd_event.is_set())
            feed(1, 1, lambda fc: fc.command_ack_encode(176, 2))
        svc._conn.mav.command_long_send.side_effect = reply
        with self.assertRaisesRegex(RuntimeError, "DENIED"):
            svc.set_mode("AUTO", True, "current")
        self.assertEqual(svc.get_state()["flight_mode"], "LOITER")
        svc._conn.mav.command_long_send.side_effect = None
        with self.assertRaisesRegex(RuntimeError, "COMMAND_ACK"):
            svc._send_command_long_with_ack(176, timeout_sec=0.01)
        self.assertIsNone(svc._pending_cmd_id)
        with self.assertRaisesRegex(RuntimeError, "chưa xác nhận"):
            svc._wait_fc("flight_mode", "LOITER", time.monotonic(), timeout=0.01)
        self.assertFalse(svc.get_state()["mission_active"])
        self.assertFalse(starts)
        def accepted(*args):
            feed(1, 1, lambda fc: fc.command_ack_encode(176, 0))
            for _ in range(2):
                feed(1, 1, lambda fc: fc.heartbeat_encode(2, 3, 129, 3, 4))
        svc._conn.mav.command_long_send.side_effect = accepted
        self.assertTrue(svc.set_mode("AUTO", True, "current")["state"]["mission_active"])
        self.assertEqual(starts, ["ARDUPILOT_AUTO_START"])

    def test_k230_coalesced_upgrade_partial_frames_and_short_uart_write(self):
        from unittest.mock import patch
        import k230_mini_cam_streamer as ks
        tx = bytearray()
        def write(chunk):
            tx.extend(chunk[:3])
            return min(len(chunk), 3)
        uart = SimpleNamespace(any=lambda: 0, write=write)
        payload = bytes(range(160))
        raw = bytes([130, 126, 0, len(payload)]) + payload
        parts = [b"HTTP/1.1 101 Switching Protocols\r\n\r\n" + raw[:1], raw[1:3], raw[3:8], raw[8:]]
        def recv(n):
            if parts:
                return parts.pop(0)
            raise BlockingIOError(11, "would block")
        sock = SimpleNamespace(recv=recv, send=len, settimeout=lambda _: None, close=lambda: None)
        bridge = ks._K230MavlinkWsBridge("http://127.0.0.1:8000", "unit-test-key", uart_obj=uart)
        bridge.seen_mavlink = True
        with patch.object(ks, "_open_k230_tcp_socket", return_value=sock):
            for _ in range(3):
                self.assertTrue(bridge.step())
        self.assertEqual(bytes(tx), payload)
        self.assertEqual(bridge.rx_packets, 1)
        bridge.close()
        self.assertFalse(bridge.seen_mavlink)
        self.assertEqual(bridge.rx_buf, b"")


    def test_usb_altitude_without_home(self):
        svc = ArduPilotMavlinkService()
        svc._state.update(connected=True, link_alive=True, is_mock=False)
        svc._last_hb_mono = time.monotonic()
        svc._handle_mavlink_message(SimpleNamespace(get_type=lambda: "GLOBAL_POSITION_INT",
            lat=0, lon=0, alt=3100, relative_alt=41200))
        st = svc.get_state()
        self.assertEqual(st["alt_rel_m"], 41.2)
        self.assertTrue(st["altitude_fresh"])
        self.assertFalse(st["home_reported"])
        self.assertFalse(st["navigation_ready"])
        svc._last_alt_ts -= 4
        self.assertFalse(svc.get_state()["altitude_fresh"])

    def test_gcs_readonly_diagnostics(self):
        svc = ArduPilotMavlinkService()
        svc._state.update(connected=True, is_mock=False, link_alive=True)
        svc._last_hb_mono = time.monotonic()
        def receive(kind, **fields):
            svc._handle_mavlink_message(SimpleNamespace(get_type=lambda: kind, **fields))
        receive("GPS_RAW_INT", fix_type=3, satellites_visible=12, eph=81)
        receive("GPS2_RAW", fix_type=6, satellites_visible=18)
        self.assertEqual(svc.get_state()["gps1_report"], dict(fix="3D Fix", sat=12, hdop=0.81))
        receive("GPS_RAW_INT", fix_type=1, satellites_visible=255, eph=65535)
        self.assertEqual(svc.get_state()["gps1_report"], dict(fix="No Fix", sat=None, hdop=None))
        receive("GPS_GLOBAL_ORIGIN", latitude=210000000, longitude=1050000000)
        self.assertFalse(svc.get_state()["home_reported"])
        receive("HOME_POSITION", latitude=210000000, longitude=1050000000)
        self.assertTrue(svc.get_state()["home_reported"])
        receive("SYS_STATUS", voltage_battery=15640, onboard_control_sensors_present=65540,
                onboard_control_sensors_enabled=65540, onboard_control_sensors_health=65536)
        self.assertEqual(svc.get_state()["sensor_report"],
                         dict(compass=False, rc=True, battery=None, volts=15.64))
        receive("SYS_STATUS", voltage_battery=65535)
        self.assertTrue(all(v is None for v in svc.get_state()["sensor_report"].values()))
        svc._last_prearm_sys -= 5
        svc._last_gps_raw_ts -= 5
        self.assertIsNone(svc.get_state()["sensor_report"])
        self.assertIsNone(svc.get_state()["gps1_report"])
        svc._reset_state_disconnected()
        self.assertFalse(svc.get_state()["home_reported"])

    def test_lora_prearm_status_and_stale_link(self):
        from unittest.mock import Mock
        from pymavlink import mavutil
        svc = ArduPilotMavlinkService()
        svc._state.update(connected=True, is_mock=False, link_alive=True, link_id="radio-1",
                          radio_low_rate=True, flight_mode="LOITER")
        svc._last_hb_mono = time.monotonic()
        mav = Mock()
        svc._conn = SimpleNamespace(mav=mav)
        svc._request_telemetry_streams(svc._conn)
        self.assertFalse(mav.mock_calls)
        def ack(*args):
            svc._handle_mavlink_message(SimpleNamespace(get_type=lambda: "COMMAND_ACK", command=args[2], result=0))
        mav.command_long_send.side_effect = ack
        with self.assertRaises(RuntimeError):
            svc.check_prearm("old")
        with self.assertRaises(RuntimeError):
            svc.arm_disarm(True, confirm=True, link_id="old")
        mav.command_long_send.assert_not_called()
        res = svc.check_prearm("radio-1")
        self.assertEqual(res["ack"], "ACCEPTED")
        self.assertIsNone(res["state"]["prearm_health"])
        self.assertFalse(res["state"]["armed"])
        self.assertEqual(mav.command_long_send.call_args.args[2], mavutil.mavlink.MAV_CMD_RUN_PREARM_CHECKS)
        bit = mavutil.mavlink.MAV_SYS_STATUS_PREARM_CHECK
        for health in (0, bit):
            svc._handle_mavlink_message(SimpleNamespace(get_type=lambda: "SYS_STATUS",
                onboard_control_sensors_present=bit, onboard_control_sensors_enabled=bit,
                onboard_control_sensors_health=health))
            self.assertEqual(svc.get_state()["prearm_health"], bool(health))
        svc._last_hb_mono -= 5
        state = svc.get_state()
        self.assertGreaterEqual(state["heartbeat_age_ms"], 5000)
        self.assertIsNone(state["prearm_health"])
        self.assertFalse(state["link_alive"])
        with self.assertRaisesRegex(RuntimeError, "HEARTBEAT"):
            svc.check_prearm("radio-1")
        with self.assertRaisesRegex(RuntimeError, "HEARTBEAT"):
            svc.arm_disarm(True, confirm=True, link_id="radio-1")
        self.assertEqual(mav.command_long_send.call_count, 1)

    def test_lora_prearm_diagnostics_without_motor_command(self):
        from fastapi.testclient import TestClient
        from pymavlink.dialects.v20 import ardupilotmega as m
        with TestClient(self.app) as client:
            token = client.post("/api/auth/login", json={"username":"admin_nitro", "password":"admin123"}).json()["token"]
            headers = {"X-Session-Token":token}
            path = "/api/ardupilot/prearm"
            with client.websocket_connect(f"/ws/ardupilot/webserial?token={token}&label=WEBSERIAL://LORA&baud=115200") as ws:
                self.assertEqual(ws.receive_json()["type"], "bridge_ready")
                fc = m.MAVLink(None, srcSystem=42, srcComponent=1)
                ws.send_bytes(fc.heartbeat_encode(2, 3, 1, 5, 3).pack(fc))
                seen = []
                for _ in range(10):
                    pkt = ws.receive()
                    if pkt.get("bytes"):
                        seen.extend(fc.parse_buffer(pkt["bytes"]) or [])
                    else:
                        st = json.loads(pkt["text"])["ardupilot"]
                        break
                self.assertTrue(st["radio_low_rate"])
                body = {"link_id": st["link_id"]}
                self.assertEqual(client.post(path, headers=headers, json={"link_id": "old"}).status_code, 400)
                result = []
                t = threading.Thread(target=lambda: result.append(client.post(path, headers=headers, json=body)), daemon=True)
                t.start()
                for _ in range(10):
                    pkt = ws.receive()
                    seen.extend(fc.parse_buffer(pkt.get("bytes") or b"") or [])
                    if any(x.get_type()=="COMMAND_LONG" for x in seen):
                        break
                tx = [x for x in seen if x.get_type()!="HEARTBEAT"]
                self.assertEqual(len(tx), 1)
                self.assertEqual((tx[0].command,tx[0].target_system),(401,42))
                ws.send_bytes(fc.statustext_encode(4, b"PreArm: Need 3D Fix").pack(fc)
                              + fc.command_ack_encode(401,0,0,0,255,190).pack(fc))
                t.join(4)
                self.assertEqual(result[0].status_code,200)
                data = result[0].json()
                self.assertEqual(data["ack"],"ACCEPTED")
                self.assertFalse(data["state"]["armed"])
                self.assertIn("[FC] PreArm: Need 3D Fix",data["state"]["prearm_warnings"])


if __name__ == "__main__":
    unittest.main()
