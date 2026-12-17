"""Web export schema, alignment and readiness regression checks."""
import os
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "1_MO_WEB"))
os.environ.setdefault("DSMART_NO_PRELOAD", "1")
import d_smart_park_web_server as server
from parking_inference import decode_yolo, OnnxParking


class WebModelTests(unittest.TestCase):
    def test_padding_class_nms_and_empty_result(self):
        # Box center at y=72 in model space is y=60 in the uploaded image.
        output = np.array([[100, 72, 40, 80, .9, .1, .1],
                           [100, 72, 40, 80, .8, .1, .1],
                           [100, 72, 40, 80, .1, .9, .1],
                           [100, 6, 20, 6, .1, .2, .9]], np.float32).T[None]
        result = decode_yolo(output, .30, .45)
        np.testing.assert_allclose(result[:, :4], [[80, 20, 120, 100]] * 2)
        np.testing.assert_equal(result[:, 5], [0, 1])
        self.assertEqual(decode_yolo(output, .99, .45).shape, (0, 6))

    def test_runtime_model_contract(self):
        model = OnnxParking(ROOT / "2_MODELS" / "web")
        for session, channels in ((model.car, 5), (model.slot, 7)):
            self.assertEqual(session.get_inputs()[0].shape, [1, 3, 384, 640])
            self.assertEqual(session.get_outputs()[0].shape, [1, channels, 5040])
        frame = np.full((360, 640, 3), 150, dtype=np.uint8)
        self.assertIsNone(model.predict(frame, lambda: True))
        slots, vehicles, _ = model.predict(frame, lambda: False)
        self.assertEqual(slots.shape[1], 6)
        self.assertEqual(vehicles.shape[1], 6)

    def test_warmup_shared_by_requests(self):
        with tempfile.TemporaryDirectory() as tmp:
            with TestClient(server.create_web_app(db_path=Path(tmp) / "web.db")) as client:
                client.get("/api/warmup")
                first = server._INFER_EXEC.submit(server._get_model).result(timeout=60)
                self.assertEqual(client.get("/readyz").status_code, 200)
                self.assertTrue(client.get("/api/warmup").json()["ready"])
                self.assertIs(server._INFER_EXEC.submit(server._get_model).result(timeout=5), first)

    def test_angled_single_bay_is_not_split(self):
        bays = [{"polygon_xy": [[x, 0], [x+80, 0], [x+80, 160], [x, 160]]}
                for x in (0, 90, 180, 270)]
        bays.append({"polygon_xy": [[500, 0], [564, 48], [468, 176], [404, 128]]})
        self.assertEqual(len(server._split_oversized_wide_slots(bays)), 5)
