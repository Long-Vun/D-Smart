"""Automated deployment & application security tests for D-SMART-PARK-WEB."""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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
    if _p.exists() and str(_p) not in str(__import__("sys").path):
        __import__("sys").path.insert(0, str(_p))

from ardupilot_mavlink_service import ArduPilotMavlinkService
from config_and_types import ParkingSpotResult
from d_smart_park_web_server import DSmartParkDatabase, _hash_password, _verify_password, create_web_app
from dual_pipeline import DualParkingPipeline
from vehicle_detector import CAR_SHA256
from web_integration_service import WebDualStreamManager


class _StubSlot:
    mode = "yolo"
    sha256 = "slot-sha-sec"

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


class TestDeploymentSecurity(unittest.TestCase):
    def _build_app(self, env_overrides=None):
        tmpdir = tempfile.TemporaryDirectory()
        root = Path(tmpdir.name)
        cfg = root / "dual_config.json"
        cfg.write_text(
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
        pipeline = DualParkingPipeline(_StubSlot(), _StubCar())
        mgr = WebDualStreamManager(config_path=cfg, pipeline=pipeline)
        ctx = patch.dict(os.environ, env_overrides or {}, clear=False)
        ctx.start()
        try:
            app = create_web_app(db_path=root / "sec.db", config_path=cfg, stream_manager=mgr)
        finally:
            ctx.stop()
        return tmpdir, app

    @staticmethod
    async def _call(app, method: str, path: str, body: dict | bytes | None = None, headers_extra=None):
        headers = []
        if isinstance(body, (bytes, bytearray)):
            raw_body = bytes(body)
        elif body is not None:
            raw_body = json.dumps(body).encode("utf-8")
            headers.append((b"content-type", b"application/json"))
        else:
            raw_body = b""
        for k, v in (headers_extra or {}).items():
            headers.append((k.lower().encode("utf-8"), str(v).encode("utf-8")))
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": path,
            "query_string": b"",
            "headers": headers,
            "client": ("203.0.113.10", 44444),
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

        async def send(msg):
            responses.append(msg)

        await app(scope, receive, send)
        start = next(r for r in responses if r["type"] == "http.response.start")
        resp_headers = {k.decode("latin1").lower(): v.decode("latin1") for k, v in start.get("headers", [])}
        body_bytes = b"".join(r.get("body", b"") for r in responses if r["type"] == "http.response.body")
        return start["status"], resp_headers, body_bytes

    def test_pbkdf2_260k_and_legacy_100k_compatibility(self):
        import hashlib

        salt = "abcdef0123456789"
        h_new = _hash_password("StrongPass!2026", salt)
        self.assertTrue(h_new.startswith("pbkdf2_sha256$260000$"))
        self.assertTrue(_verify_password("StrongPass!2026", salt, h_new))
        self.assertFalse(_verify_password("Wrong", salt, h_new))

        legacy_hash = hashlib.pbkdf2_hmac("sha256", b"oldpass", salt.encode("utf-8"), 100_000).hex()
        self.assertTrue(_verify_password("oldpass", salt, legacy_hash))

    def test_cloud_security_headers_cors_rate_limit_change_pw_and_asset_guards(self):
        env_cfg = {
            "DSMART_CLOUD_MODE": "1",
            "DSMART_ADMIN_PASSWORD": "SuperStrongAdmin!99",
            "DSMART_VIEWER_PASSWORD": "ViewerStrong!88",
            "K230_DEVICE_KEY": "CustomK230Key!777",
            "DSMART_CORS_ORIGINS": "https://park.example.com",
        }
        td, app = self._build_app(env_cfg)
        try:
            async def run():
                with patch.dict(os.environ, env_cfg, clear=False):
                    # 1. Static JS asset allowed; disallowed files / traversal rejected
                    code, hdrs, js_body = await self._call(app, "GET", "/assets/dsmart_app.js")
                    self.assertEqual(code, 200)
                    self.assertGreater(len(js_body), 100_000)
                    self.assertIn("content-security-policy", hdrs)
                    self.assertIn("media-src 'self' blob: data:", hdrs["content-security-policy"])
                    self.assertIn("connect-src 'self' blob: data:", hdrs["content-security-policy"])
                    self.assertIn("strict-transport-security", hdrs)
                    self.assertIn("permissions-policy", hdrs)

                    for bad_asset in ["/assets/dsmart_park_web.db", "/assets/..%2Fd_smart_park_web_server.py"]:
                        bcode, _, _ = await self._call(app, "GET", bad_asset)
                        self.assertIn(bcode, (400, 404))

                    # 2. Cloud public_info hides LAN IPs & locks public register
                    code, hdrs, pub_bytes = await self._call(
                        app, "GET", "/api/system/public_info", headers_extra={"Origin": "https://evil.site"}
                    )
                    self.assertEqual(code, 200)
                    self.assertNotIn("access-control-allow-origin", hdrs)
                    pub = json.loads(pub_bytes.decode("utf-8"))
                    self.assertTrue(pub["cloud_mode"])
                    self.assertFalse(pub["allow_public_register"])
                    self.assertEqual(pub["lan_urls"], [])

                    code, hdrs, _ = await self._call(
                        app, "GET", "/api/system/public_info", headers_extra={"Origin": "https://park.example.com"}
                    )
                    self.assertEqual(hdrs.get("access-control-allow-origin"), "https://park.example.com")

                    # 3. Public register blocked in cloud mode (403)
                    code, _, _ = await self._call(
                        app, "POST", "/api/auth/register", {"username": "intruder", "password": "password123", "role": "viewer"}
                    )
                    self.assertEqual(code, 403)

                    # 4. Login brute-force rate limit triggers 429
                    for _ in range(5):
                        lcode, _, _ = await self._call(
                            app, "POST", "/api/auth/login", {"username": "admin_nitro", "password": "wrong"}
                        )
                        self.assertEqual(lcode, 401)
                    lcode, _, _ = await self._call(
                        app, "POST", "/api/auth/login", {"username": "admin_nitro", "password": "SuperStrongAdmin!99"}
                    )
                    self.assertEqual(lcode, 429)

                    # 5. Viewer login + security/status 403
                    vcode, _, vraw = await self._call(
                        app, "POST", "/api/auth/login", {"username": "operator1", "password": "ViewerStrong!88"}
                    )
                    self.assertEqual(vcode, 200)
                    vtok = json.loads(vraw.decode("utf-8"))["token"]

                    scode, _, _ = await self._call(
                        app, "GET", "/api/security/status", headers_extra={"X-Session-Token": vtok}
                    )
                    self.assertEqual(scode, 403)

                    # 6. Viewer change_password invalidates old token and issues working new token
                    ccode, _, craw = await self._call(
                        app,
                        "POST",
                        "/api/auth/change_password",
                        {"old_password": "ViewerStrong!88", "new_password": "ViewerNewPass!99"},
                        headers_extra={"X-Session-Token": vtok},
                    )
                    self.assertEqual(ccode, 200)
                    new_vtok = json.loads(craw.decode("utf-8"))["token"]
                    old_check, _, _ = await self._call(
                        app, "GET", "/api/models/status", headers_extra={"X-Session-Token": vtok}
                    )
                    self.assertEqual(old_check, 401)
                    new_check, _, _ = await self._call(
                        app, "GET", "/api/models/status", headers_extra={"X-Session-Token": new_vtok}
                    )
                    self.assertEqual(new_check, 200)

                    # 7. Admin login via custom password (register admin with custom account since admin_nitro rate-limited above)
                    # Wait: test security/status via custom admin registered by temporarily testing a clean username or fresh app
            asyncio.run(run())
        finally:
            td.cleanup()

    def test_security_status_admin_and_payload_cap_and_ardupilot_port_whitelist(self):
        env_cfg = {
            "DSMART_CLOUD_MODE": "1",
            "DSMART_ADMIN_PASSWORD": "AdminDeployStrong!2026",
            "K230_DEVICE_KEY": "CustomEdgeKey!2026",
            "DSMART_CORS_ORIGINS": "https://park.example.com",
        }
        td, app = self._build_app(env_cfg)
        try:
            async def run():
                with patch.dict(os.environ, env_cfg, clear=False):
                    code, _, raw = await self._call(
                        app, "POST", "/api/auth/login", {"username": "admin_nitro", "password": "AdminDeployStrong!2026"}
                    )
                    self.assertEqual(code, 200)
                    atok = json.loads(raw.decode("utf-8"))["token"]

                    code, _, sraw = await self._call(
                        app, "GET", "/api/security/status", headers_extra={"X-Session-Token": atok}
                    )
                    self.assertEqual(code, 200)
                    sec = json.loads(sraw.decode("utf-8"))
                    self.assertTrue(sec["deploy_ready"])
                    self.assertEqual(sec["pbkdf2_iterations"], 260000)

                    # Oversized push_h264 rejected with 413
                    big_buf = b"A" * (2 * 1024 * 1024 + 64)
                    pcode, _, _ = await self._call(
                        app,
                        "POST",
                        "/api/k230/push_h264",
                        body=big_buf,
                        headers_extra={"X-K230-Device-Key": "CustomEdgeKey!2026"},
                    )
                    self.assertEqual(pcode, 413)

            asyncio.run(run())

            svc = ArduPilotMavlinkService()
            for bad_port in ("../etc/passwd", "COM5; rm -rf", "file:///tmp/x", "http://127.0.0.1:8000"):
                with self.assertRaises(ValueError):
                    svc.connect(bad_port, 57600)
            svc.disconnect(silent=True)
        finally:
            td.cleanup()

    def test_websocket_endpoints_not_blocked_by_security_headers(self):
        from fastapi.testclient import TestClient

        env_cfg = {
            "DSMART_CLOUD_MODE": "1",
            "DSMART_ADMIN_PASSWORD": "AdminDeployStrong!2026",
            "DSMART_VIEWER_PASSWORD": "ViewerDeployStrong!2026",
            "K230_DEVICE_KEY": "CustomEdgeKey!2026",
            "DSMART_CORS_ORIGINS": "https://park.example.com",
        }
        td, app = self._build_app(env_cfg)
        try:
            with patch.dict(os.environ, env_cfg, clear=False):
                with TestClient(app) as client:
                    r_login = client.post(
                        "/api/auth/login",
                        json={"username": "admin_nitro", "password": "AdminDeployStrong!2026"},
                    )
                    self.assertEqual(r_login.status_code, 200)
                    atok = r_login.json()["token"]

                    # 1. Invalid key must be cleanly rejected (close 4401), never 500
                    with self.assertRaises(Exception):
                        with client.websocket_connect("/ws/k230/ingest_h264?key=wrong"):
                            pass

                    # 2. Valid K230 ingest WebSocket accepts and ingests H.264 SPS + PPS + IDR
                    with client.websocket_connect("/ws/k230/ingest_h264?key=CustomEdgeKey!2026") as ws_in:
                        hello = ws_in.receive_json()
                        self.assertEqual(hello.get("status"), "ok")
                        annexb_idr = (
                            b"\x00\x00\x00\x01\x67\x4d\x40\x1e"
                            b"\x00\x00\x00\x01\x68\xee\x3c\x80"
                            b"\x00\x00\x00\x01\x65\x88\x84\x00\x11\x22"
                        )
                        ws_in.send_bytes(annexb_idr)
                        ctrl_ack = ws_in.receive_json()
                        self.assertIn("control", ctrl_ack)

                    # 3. Browser H.264 stream WebSocket receives config + keyframe binary packet
                    with client.websocket_connect(f"/ws/k230/h264?token={atok}") as ws_out:
                        cfg_msg = ws_out.receive_json()
                        self.assertEqual(cfg_msg.get("type"), "config")
                        self.assertEqual(cfg_msg.get("codec"), "avc1.4d401e")
                        pkt = ws_out.receive_bytes()
                        self.assertGreater(len(pkt), 9)
                        self.assertEqual(pkt[0], 1)

                    # 4. ArduPilot telemetry WebSocket accepts and yields initial snapshot
                    with client.websocket_connect(f"/ws/ardupilot/telemetry?token={atok}") as ws_ap:
                        ap_msg = ws_ap.receive_json()
                        self.assertEqual(ap_msg.get("type"), "ardupilot_telemetry")
                        self.assertIn("ardupilot", ap_msg)
        finally:
            td.cleanup()

    def test_frontend_no_admin_credential_storage_or_autofill(self):
        html_path = ROOT / "1_MO_WEB" / "d_smart_park_web.html"
        app_js_path = ROOT / "1_MO_WEB" / "assets" / "dsmart_app.js"
        html_txt = html_path.read_text(encoding="utf-8")
        app_txt = app_js_path.read_text(encoding="utf-8")

        for secret_tok in ("admin123", "admin_nitro"):
            self.assertNotIn(secret_tok, html_txt)
            self.assertNotIn(secret_tok, app_txt)

        self.assertNotIn("btnModalQuickAdmin", html_txt)
        self.assertNotIn("backdrop-blur-", html_txt)
        self.assertNotIn("Be Vietnam Pro", html_txt)
        self.assertNotIn("Be Vietnam Pro", app_txt)
        self.assertIn("appState.user.role === 'admin'", app_txt)
        self.assertIn("localStorage.removeItem('dsmart_auth_session')", app_txt)
        self.assertIn("sess.role === 'admin'", app_txt)


if __name__ == "__main__":
    unittest.main()
