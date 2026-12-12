"""Automated HTTP & Database tests for d_smart_park_web_server.py."""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path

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
from d_smart_park_web_server import DSmartParkDatabase, create_web_app
from dual_pipeline import DualParkingPipeline
from vehicle_detector import CAR_SHA256, CAR_WEIGHT
from web_integration_service import TransactionalConfigManager, WebDualStreamManager


class StubSlotDetector:
    mode = "yolo"
    sha256 = "slot-sha-123"

    def load(self):
        return self

    def predict(self, frame):
        return [
            ParkingSpotResult(True, "source", 4, [(10, 10), (70, 10), (70, 70), (10, 70)], None, 2, 2, 0.9, "ok")
        ], "ok"


class StubCarDetector:
    sha256 = CAR_SHA256

    def load(self):
        return self

    def predict(self, frame):
        return [
            {
                "vehicle_index": 0,
                "class_id": 0,
                "class_name": "car",
                "confidence": 0.91,
                "bbox_xyxy": [15.0, 15.0, 55.0, 55.0],
                "center_xy": [35.0, 35.0],
            }
        ]


class WebServerDatabaseAndHandlerTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp_dir.name)
        self.db_path = self.tmp_path / "test_web.db"
        self.cfg_path = self.tmp_path / "dual_config.json"
        self.cfg_path.write_text(
            json.dumps(
                {
                    "car_weights": str(CAR_WEIGHT),
                    "car_conf": 0.35,
                    "car_imgsz": 640,
                    "slot_mode": "geometry",
                    "slot_weights": None,
                    "slot_conf": 0.30,
                    "device": "cpu",
                }
            ),
            encoding="utf-8",
        )
        self.pipeline = DualParkingPipeline(StubSlotDetector(), StubCarDetector())
        self.stream_mgr = WebDualStreamManager(config_path=self.cfg_path, pipeline=self.pipeline)
        self.cfg_mgr = TransactionalConfigManager(
            config_path=self.cfg_path,
            pipeline_Builder=lambda c: self.pipeline,
        )
        self.app = create_web_app(
            db_path=self.db_path,
            config_path=self.cfg_path,
            stream_manager=self.stream_mgr,
            config_manager=self.cfg_mgr,
            allowed_media_roots=[self.tmp_path],
        )

    def tearDown(self):
        self.stream_mgr.stop()
        self.tmp_dir.cleanup()

    def test_database_accounts_registration_cameras_and_history_persistence(self):
        db = DSmartParkDatabase(self.db_path)
        admin = db.authenticate("admin_nitro", "admin123")
        viewer = db.authenticate("operator1", "viewer123")
        bad = db.authenticate("admin_nitro", "wrong_pass")
        self.assertIsNotNone(admin)
        self.assertEqual(admin["role"], "admin")
        self.assertIsNotNone(viewer)
        self.assertEqual(viewer["role"], "viewer")
        self.assertIsNone(bad)

        # Register new user and verify login
        new_user = db.register_user("inspector_02", "securepass99", "viewer")
        self.assertEqual(new_user["username"], "inspector_02")
        self.assertEqual(new_user["role"], "viewer")
        auth_new = db.authenticate("inspector_02", "securepass99")
        self.assertIsNotNone(auth_new)
        with self.assertRaises(ValueError):
            db.register_user("inspector_02", "securepass99", "viewer")

        # Add RTSP camera and verify secret masking in SQLite
        cam = db.add_camera("cam_02", "Cổng B", "rtsp://admin:MySecretPass@10.0.0.8:554/stream?token=xyz")
        self.assertNotIn("MySecretPass", cam["source_sanitized"])
        self.assertNotIn("xyz", cam["source_sanitized"])

        # Save review packet to history and verify occupancy remains None/unknown
        frame = np.zeros((100, 120, 3), dtype=np.uint8)
        pkt = self.pipeline.process_frame(frame, 7, 350.0, stream_id="web-test-1")
        rec = db.save_history_record("admin_nitro", "rtsp://u:p@10.0.0.8/live", pkt)
        self.assertIsNone(rec["occupied_confirmed"])
        self.assertIsNone(rec["free_confirmed"])
        self.assertNotIn("u:p@", rec["source_sanitized"])
        self.assertEqual(len(db.list_history()), 1)

    def test_asgi_endpoints_auth_register_rbac_rollback_and_logout_cleanup(self):
        # Call ASGI app directly using a lightweight ASGI helper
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
            # 1. Unauthenticated access to /api/models/status is rejected (401)
            code, _ = await call_asgi("GET", "/api/models/status")
            self.assertEqual(code, 401)

            # 2. Register a new account via /api/auth/register
            code, reg_res = await call_asgi(
                "POST",
                "/api/auth/register",
                {"username": "new_guard", "password": "guard_password", "role": "viewer"},
            )
            self.assertEqual(code, 200)
            self.assertEqual(reg_res["user"]["username"], "new_guard")

            # 3. Login as viewer
            code, viewer_login = await call_asgi("POST", "/api/auth/login", {"username": "operator1", "password": "viewer123"})
            self.assertEqual(code, 200)
            v_token = viewer_login["token"]

            # 4. Viewer cannot update config (403)
            code, _ = await call_asgi("POST", "/api/config/update", {"slot_conf": 0.4}, token=v_token)
            self.assertEqual(code, 403)

            # 5. Login as admin
            code, admin_login = await call_asgi("POST", "/api/auth/login", {"username": "admin_nitro", "password": "admin123"})
            self.assertEqual(code, 200)
            a_token = admin_login["token"]

            # 6. Admin tries to set car-baseline as slot_weights -> rejected (400) & rolled back
            code, err_res = await call_asgi(
                "POST",
                "/api/config/update",
                {"slot_mode": "yolo", "slot_weights": str(CAR_WEIGHT)},
                token=a_token,
            )
            self.assertEqual(code, 400)
            self.assertIn("car-baseline-85cc33d3868c.pt", err_res["detail"])

            # 7. Path traversal in camera source -> blocked (403)
            code, _ = await call_asgi(
                "POST",
                "/api/cameras/add",
                {"camera_id": "bad", "name": "Bad", "source": "../../../etc/passwd"},
                token=a_token,
            )
            self.assertEqual(code, 403)

                        # 7b. Public info endpoint works and reports admin_only_control
            code_pub, res_pub = await call_asgi("GET", "/api/system/public_info")
            self.assertEqual(code_pub, 200)
            self.assertEqual(res_pub["access_mode"], "PUBLIC_MULTI_DEVICE")
            self.assertEqual(res_pub["rbac_policy"], "admin_only_control")
            self.assertTrue(len(res_pub["lan_urls"]) >= 1)

            # 7c. Viewer is strictly blocked (403) from all control endpoints
            for ctrl_path, ctrl_body in [
                ("/api/stream/start", {"source": "rtsp://10.0.0.1/live"}),
                ("/api/stream/stop", {}),
                ("/api/stream/ai_mode", {"ai_enabled": False}),
                ("/api/stream/fps", {"target_fps": 60}),
                ("/api/cameras/add", {"camera_id": "c9", "name": "Cam9", "source": "rtsp://10.0.0.9/live"}),
                ("/api/uav/connect", {"source": "rtsp://10.0.0.9/live"}),
                ("/api/stream/seek", {"target_frame_id": 5}),
            ]:
                c_ctrl, _ = await call_asgi("POST", ctrl_path, ctrl_body, token=v_token)
                self.assertEqual(c_ctrl, 403, f"Expected 403 for viewer on {ctrl_path}")

            # 7d. Admin can call /api/video/apv_normalize and control endpoints (200)
            import base64, cv2, numpy as np
            img_apv = np.full((96, 128, 3), 120, dtype=np.uint8)
            _, jpg_apv = cv2.imencode(".jpg", img_apv)
            apv_bytes = b"APV\x00FPS=30\x00" + jpg_apv.tobytes() + jpg_apv.tobytes()
            apv_b64 = base64.b64encode(apv_bytes).decode("ascii")
            code_apv_v, _ = await call_asgi(
                "POST",
                "/api/video/apv_normalize",
                {"file_name": "drone_dvr.apv", "data_base64": apv_b64, "max_frames": 10},
                token=v_token,
            )
            self.assertEqual(code_apv_v, 403)
            code_apv, res_apv = await call_asgi(
                "POST",
                "/api/video/apv_normalize",
                {"file_name": "drone_dvr.apv", "data_base64": apv_b64, "max_frames": 10},
                token=a_token,
            )
            self.assertEqual(code_apv, 200)
            self.assertEqual(res_apv["status"], "ok")
            self.assertEqual(res_apv["frames_count"], 2)
            self.assertEqual(len(res_apv["frames_jpeg_base64"]), 2)

                        # 7e. Test CanMV K230 Mini frame push (/api/k230/push_frame) — viewer blocked (403), admin allowed (200)
            c_k230_v, _ = await call_asgi(
                "POST",
                "/api/k230/push_frame",
                {"jpeg_base64": base64.b64encode(jpg_apv.tobytes()).decode("ascii"), "width": 640, "height": 360},
                token=v_token,
            )
            self.assertEqual(c_k230_v, 403)
            c_k230_a, res_k230 = await call_asgi(
                "POST",
                "/api/k230/push_frame",
                {"jpeg_base64": base64.b64encode(jpg_apv.tobytes()).decode("ascii"), "width": 640, "height": 360},
                token=a_token,
            )
            self.assertEqual(c_k230_a, 200)
            self.assertEqual(res_k230["status"], "ok")
            self.assertGreater(res_k230["bytes_received"], 50)

            # 7f. Test CanMV K230 Mini Edge AI Telemetry-Only (/api/k230/telemetry & /api/k230/telemetry/latest)
            from k230_mini_cam_streamer import K230InterleavedEdgeEngine
            edge_eng = K230InterleavedEdgeEngine(width=1280, height=720, slot_interval_sec=3.0)
            self.assertTrue(edge_eng.should_run_slot_model(1.0))
            edge_eng.update_slot_layout(
                [[170, 210, 186, 226, 0.92], [290, 210, 306, 226, 0.91], [410, 210, 426, 226, 0.90]],
                [[160, 210, 440, 224, 0.89]],
                [[170, 215, 186, 390, 0.88], [290, 215, 306, 390, 0.87], [410, 215, 426, 390, 0.86]],
                now_sec=1.0,
            )
            self.assertFalse(edge_eng.should_run_slot_model(2.5))
            self.assertTrue(edge_eng.should_run_slot_model(4.1))
            edge_pkt = edge_eng.step_car_and_occupancy(
                vehicles=[{"vehicle_id": 1, "class_name": "car", "confidence": 0.93, "bbox": [130.0, 205.0, 220.0, 345.0]}],
                frame_id=12,
                timestamp_ms=1200.0,
                kpu_exec_ms=7.8,
                mode="telemetry_only",
            )
            self.assertEqual(edge_pkt["counts"]["visible_slots"], 2)
            self.assertEqual(edge_pkt["counts"]["occupied_confirmed"], 1)
            self.assertEqual(edge_pkt["counts"]["free_confirmed"], 1)
            self.assertTrue(edge_pkt["state_changed"])

            # Viewer cannot push telemetry (403)
            c_tel_v, _ = await call_asgi("POST", "/api/k230/telemetry", edge_pkt, token=v_token)
            self.assertEqual(c_tel_v, 403)
            # Admin can push telemetry_only with 0 image bytes (200)
            c_tel_a, res_tel_a = await call_asgi("POST", "/api/k230/telemetry", edge_pkt, token=a_token)
            self.assertEqual(c_tel_a, 200)
            self.assertEqual(res_tel_a["mode"], "telemetry_only")
            self.assertEqual(res_tel_a["image_bytes_received"], 0)
            self.assertEqual(res_tel_a["counts"]["occupied_confirmed"], 1)
            # Viewer can read latest telemetry (200)
            c_tel_get, res_tel_get = await call_asgi("GET", "/api/k230/telemetry/latest", token=v_token)
            self.assertEqual(c_tel_get, 200)
            self.assertEqual(res_tel_get["status"], "ok")
            self.assertEqual(res_tel_get["telemetry_packet"]["frame_id"], 12)

            # 8. Start live stream & then logout -> stream automatically stopped
            code, start_res = await call_asgi("POST", "/api/stream/start", {"source": "rtsp://u:secret@10.0.0.1/live"}, token=a_token)
            self.assertEqual(code, 200)
            self.assertEqual(start_res["status"], "started")
            self.assertNotIn("secret", start_res["source"])

            code, logout_res = await call_asgi("POST", "/api/auth/logout", {}, token=a_token)
            self.assertEqual(code, 200)
            self.assertTrue(logout_res["cleanup"]["session_cleared"])
            self.assertEqual(self.stream_mgr.get_stream_telemetry()["state"], "stopped")

            # 9. Security Regression: Unauthenticated privilege escalation via /api/auth/register role="admin" -> blocked (403)
            code, esc_res = await call_asgi(
                "POST",
                "/api/auth/register",
                {"username": "rogue_admin", "password": "password123", "role": "admin"},
            )
            self.assertEqual(code, 403)

            # 10. Security Regression: SSRF to cloud metadata IP 169.254.169.254 -> blocked (403)
            code, admin_login2 = await call_asgi("POST", "/api/auth/login", {"username": "admin_nitro", "password": "admin123"})
            a_token2 = admin_login2["token"]
            code, ssrf_res = await call_asgi(
                "POST",
                "/api/cameras/add",
                {"camera_id": "ssrf_cam", "name": "SSRF", "source": "http://169.254.169.254/latest/meta-data/"},
                token=a_token2,
            )
            self.assertEqual(code, 403)

            # 11. Security Regression: Brute-force rate limiting on /api/auth/login -> 429 after 5 failed attempts
            for _ in range(5):
                c_fail, _ = await call_asgi("POST", "/api/auth/login", {"username": "operator1", "password": "wrong_password"})
                self.assertEqual(c_fail, 401)
            c_locked, _ = await call_asgi("POST", "/api/auth/login", {"username": "operator1", "password": "viewer123"})
            self.assertEqual(c_locked, 429)

        asyncio.run(run_flow())


if __name__ == "__main__":
    unittest.main()
