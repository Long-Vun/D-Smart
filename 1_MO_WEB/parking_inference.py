"""CPU ONNX and optional PyTorch backends. Both return Nx6 xyxy, score, class."""
import os
import shutil
from pathlib import Path

import cv2
import numpy as np


def _nms(boxes, scores, labels, iou):
    # Clip to the 640x360 image after removing the vertical letterbox padding.
    boxes[:, 0::2] = boxes[:, 0::2].clip(0, 640)
    boxes[:, 1::2] = (boxes[:, 1::2] - 12).clip(0, 360)
    rects = boxes.copy()
    rects[:, 2:] -= boxes[:, :2]
    keep = []
    for cls in np.unique(labels):
        ids = np.flatnonzero((labels == cls) & (rects[:, 2:] > 0).all(axis=1))
        if ids.size:
            selected = cv2.dnn.NMSBoxes(rects[ids].tolist(), scores[ids].tolist(), 0., iou)
            keep.extend(ids[np.asarray(selected, dtype=int).ravel()])
    return np.column_stack((boxes, scores, labels))[keep]


def decode_yolo(output, threshold, iou):
    # Ultralytics export: xywh in input pixels, then one or more class probabilities.
    predictions = output[0].T
    scores = predictions[:, 4:].max(axis=1)
    mask = scores >= threshold
    hits = predictions[mask]
    center, half = hits[:, :2], hits[:, 2:4] * .5
    return _nms(np.hstack((center - half, center + half)), scores[mask],
                hits[:, 4:].argmax(axis=1), iou)


class OnnxParking:
    device = 'cpu'
    engine = 'onnx_dual'

    def __init__(self, weights):
        import onnxruntime as ort
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = max(1, min(8, int(os.getenv('DSMART_ORT_THREADS', '2'))))
        opts.inter_op_num_threads = 1
        opts.add_session_config_entry('session.intra_op.allow_spinning', '0')
        opts.enable_cpu_mem_arena = False
        def session(name):
            return ort.InferenceSession(str(weights / name), opts, providers=['CPUExecutionProvider'])
        self.car = session('car_fpv_multialt_yolo26n.onnx')
        self.slot = session('parking_slot_yolo26n_best.onnx')

    def predict(self, img, stale):
        if img.shape != (360, 640, 3):
            raise ValueError('Expected 640x360 BGR input')
        padded = cv2.copyMakeBorder(img, 12, 12, 0, 0, cv2.BORDER_CONSTANT, value=(114, 114, 114))
        inputs = {'images': cv2.dnn.blobFromImage(padded, 1 / 255., swapRB=True)}
        cars = decode_yolo(self.car.run(['output0'], inputs)[0], .22, .48)
        if stale():
            return None
        marks = decode_yolo(self.slot.run(['output0'], inputs)[0], .30, .45)
        return marks, cars, ()


class TorchParking:
    engine = 'pytorch_dual_yolo26n_v3'

    def __init__(self, weights):
        import torch
        from ultralytics import YOLO
        self.device = 'cuda:0' if torch.cuda.is_available() else 'cpu'
        self._is_cloud_cpu = self.device == 'cpu' and os.getenv('DSMART_CLOUD_MODE') == '1'
        if self.device == 'cpu':
            torch.set_num_threads(2)
        else:
            torch.backends.cudnn.benchmark = False
        self.slot = YOLO(str(weights / 'parking_slot_yolo26n_best.pt'))
        self.car = YOLO(str(weights / 'car_fpv_multialt_yolo26n.pt'))
        self.base = YOLO(str(weights / 'car-baseline-85cc33d3868c.pt'))

    def predict(self, img, stale):
        def run(model, conf, iou, size):
            result = model.predict(img, device=self.device, imgsz=size if self._is_cloud_cpu else 640,
                                   conf=conf, iou=iou, save=False, verbose=False)[0]
            return result.boxes.data.detach().cpu().numpy()
        marks = run(self.slot, .30, .45, 512)
        if stale():
            return None
        cars = run(self.car, .22, .48, 576)
        if stale():
            return None
        base = () if self._is_cloud_cpu and len(cars) >= 6 else run(self.base, .22, .48, 512)
        return marks, cars, base


def load_parking_model(root: Path):
    weights = root / '2_MODELS' / 'weights'
    if not weights.is_dir():
        weights = root / 'weights'
    web = root / '2_MODELS' / 'web'
    mode = os.getenv('DSMART_INFER_BACKEND', 'auto').strip().lower()
    if mode == 'auto':
        if shutil.which('nvidia-smi') and os.getenv('DSMART_CLOUD_MODE') != '1':
            try:
                import torch
                if torch.cuda.is_available():
                    return TorchParking(weights)
            except ImportError:
                pass
        if not all((web / f).is_file() for f in ('car_fpv_multialt_yolo26n.onnx', 'parking_slot_yolo26n_best.onnx')):
            return TorchParking(weights)
        try:
            return OnnxParking(web)
        except (ImportError, FileNotFoundError):
            return TorchParking(weights)
    if mode == 'onnx':
        return OnnxParking(web)
    if mode == 'torch':
        return TorchParking(weights)
    raise ValueError('DSMART_INFER_BACKEND must be auto, onnx or torch')


class VehicleEdges:
    """Local orientation from long car edges and painted dividers in the source image."""

    def __init__(self, luma, xmin, xmax):
        gray = np.ascontiguousarray(luma, dtype=np.uint8)
        lines = cv2.createLineSegmentDetector(cv2.LSD_REFINE_NONE).detect(gray)[0]
        if lines is None:
            lines = np.empty((0, 1, 4), np.float32)
        segments = lines.reshape(-1, 2, 2)
        centers = segments.mean(axis=1)
        vec = segments[:, 1] - segments[:, 0]
        lengths = np.linalg.norm(vec, axis=1)
        good = (lengths >= 18) & (lengths <= 180) & (centers[:, 0] > xmin + 6) & (centers[:, 0] < xmax - 6)
        self.centers = centers[good]
        self.length = lengths[good]
        self.axes = vec[good] / self.length[:, None]

    def axis(self, x, y, width, height, vx, vy):
        size = max(width, height)
        if not 35 <= size <= 190 or min(width, height) < 20:
            return None
        offset = self.centers - (x, y)
        distance = np.linalg.norm(offset, axis=1)
        prior = (0, 1) if height > width * 1.2 else (1, 0) if width > height * 1.2 else (vx, vy)
        support = ((distance < .62 * size) & (self.length >= .24 * size)
                   & (np.abs(self.axes @ prior) > .72))
        if support.sum() < 2:
            return None
        axes = self.axes[support]
        weights = self.length[support] * (1 - distance[support] / size)
        # Cluster parallel segments regardless of which end the detector returned first.
        parallel = np.abs(axes @ axes.T) > .973
        cluster = parallel[(parallel @ weights).argmax()]
        if cluster.sum() < 2 or weights[cluster].sum() < weights.sum() * .55:
            return None
        aligned = axes[cluster].copy()
        aligned[aligned @ prior < 0] *= -1
        axis = weights[cluster] @ aligned
        axis /= np.linalg.norm(axis)
        if axis[1] < 0:
            axis = -axis
        return tuple(map(float, axis))
