"""Independent car detector. Does not modify or train the parking-slot model."""
from __future__ import annotations
import hashlib
import math
from pathlib import Path
import numpy as np

CAR_SHA256 = '85cc33d3868ce31f87d1d3f532d0fc46015bcfa4e6f5d3fde54e0eb7367a8965'
_this_dir = Path(__file__).resolve().parent
_weight_cands = [
    _this_dir / 'weights/car-baseline-85cc33d3868c.pt',
    _this_dir.parent / 'weights/car-baseline-85cc33d3868c.pt',
    _this_dir.parent / '2_MODELS/weights/car-baseline-85cc33d3868c.pt',
    _this_dir / '2_MODELS/weights/car-baseline-85cc33d3868c.pt',
]
CAR_WEIGHT = next((c.resolve() for c in _weight_cands if c.is_file()), (_this_dir / 'weights/car-baseline-85cc33d3868c.pt').resolve())

def file_sha256(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()

def validate_frame(frame):
    if not isinstance(frame,np.ndarray) or frame.dtype!=np.uint8 or frame.ndim!=3 or frame.shape[2]!=3 or min(frame.shape[:2])<2:
        raise ValueError('Expected a nonempty uint8 BGR image H x W x 3')

def model_names(model):
    names=model.names
    return {int(k):str(v).strip().lower() for k,v in (names.items() if isinstance(names,dict) else enumerate(names))}

class VehicleDetector:
    def __init__(self, weights=CAR_WEIGHT, conf=.35, imgsz=640, device='0', max_det=1000,
                 expected_sha256=CAR_SHA256, model_factory=None):
        self.weights=Path(weights).resolve()
        if not math.isfinite(conf) or not 0<conf<1:raise ValueError('car conf must be between 0 and 1')
        if not isinstance(imgsz,int) or imgsz<32 or imgsz%32:raise ValueError('car imgsz must be a positive multiple of 32')
        if not isinstance(max_det,int) or max_det<1:raise ValueError('max_det must be positive')
        self.conf,self.imgsz,self.device,self.max_det=conf,imgsz,str(device),max_det
        self.expected_sha256=expected_sha256;self.model_factory=model_factory;self._model=None;self.sha256=None

    def load(self):
        if self._model is not None:return self._model
        if not self.weights.is_file() and self.weights.name == 'car-baseline-85cc33d3868c.pt':
            _cands = [
                Path(__file__).resolve().parent / 'weights/car-baseline-85cc33d3868c.pt',
                Path(__file__).resolve().parent.parent / '2_MODELS/weights/car-baseline-85cc33d3868c.pt',
                Path(__file__).resolve().parent.parent / 'weights/car-baseline-85cc33d3868c.pt',
                Path(__file__).resolve().parent / '2_MODELS/weights/car-baseline-85cc33d3868c.pt',
            ]
            for _c in _cands:
                if _c.is_file():
                    self.weights = _c.resolve()
                    break
        if not self.weights.is_file():raise FileNotFoundError('Car weights missing: '+str(self.weights))
        digest=file_sha256(self.weights)
        if self.expected_sha256 and digest!=self.expected_sha256:raise ValueError('Car weight SHA256 mismatch; refusing a different model')
        factory=self.model_factory
        if factory is None:
            from ultralytics import YOLO
            factory=YOLO
        model=factory(str(self.weights))
        if model.task!='detect' or model_names(model)!={0:'car'}:
            raise ValueError('Expected the existing single-class detect model {0: car}')
        self._model=model;self.sha256=digest
        return model

    def predict(self, frame):
        validate_frame(frame);h,w=frame.shape[:2];model=self.load()
        runs_dir=str(Path(__file__).resolve().parent/'runs')
        results=model.predict(source=frame,conf=self.conf,imgsz=self.imgsz,device=self.device,
                              classes=[0],max_det=self.max_det,verbose=False,save=False,project=runs_dir)
        vehicles=[]
        if not results or results[0].boxes is None:return vehicles
        boxes=results[0].boxes
        for xyxy,cls,score in zip(boxes.xyxy.cpu().numpy(),boxes.cls.cpu().numpy(),boxes.conf.cpu().numpy()):
            values=[*map(float,xyxy),float(cls),float(score)]
            if len(xyxy)!=4 or not all(math.isfinite(x) for x in values):continue
            if float(cls)!=0 or not self.conf<=float(score)<=1:continue
            x1,y1,x2,y2=map(float,xyxy)
            x1,x2=max(0.,min(float(w),x1)),max(0.,min(float(w),x2))
            y1,y2=max(0.,min(float(h),y1)),max(0.,min(float(h),y2))
            if x2<=x1 or y2<=y1:continue
            # Pedestrian discrimination filter: reject boxes dominated by human skin tone / pedestrian morphology
            ix1, iy1, ix2, iy2 = int(round(x1)), int(round(y1)), int(round(x2)), int(round(y2))
            crop_rgb = frame[iy1:iy2, ix1:ix2, ::-1].astype(int)
            if crop_rgb.size >= 12:
                cr, cg, cb = crop_rgb[:,:,0], crop_rgb[:,:,1], crop_rgb[:,:,2]
                cmax, cmin = np.maximum(np.maximum(cr, cg), cb), np.minimum(np.minimum(cr, cg), cb)
                csat = np.where(cmax > 0, (cmax - cmin) / np.maximum(1, cmax), 0.0)
                skin_in = float(((cr > 95) & (cg > 40) & (cb > 20) & (cr > cg + 16) & (cr > cb + 28) & (cg > cb) & (csat >= 0.20) & (csat <= 0.70)).mean())
                ex1, ey1 = max(0, ix1 - 12), max(0, iy1 - 12)
                ex2, ey2 = min(w, ix2 + 12), min(h, iy2 + 12)
                crop_exp = frame[ey1:ey2, ex1:ex2, ::-1].astype(int)
                er, eg, eb = crop_exp[:,:,0], crop_exp[:,:,1], crop_exp[:,:,2]
                emax, emin = np.maximum(np.maximum(er, eg), eb), np.minimum(np.minimum(er, eg), eb)
                esat = np.where(emax > 0, (emax - emin) / np.maximum(1, emax), 0.0)
                skin_exp = float(((er > 95) & (eg > 40) & (eb > 20) & (er > eg + 16) & (er > eb + 28) & (eg > eb) & (esat >= 0.20) & (esat <= 0.70)).mean())
                area_box = (x2 - x1) * (y2 - y1)
                if (skin_in >= 0.020) or (skin_exp >= 0.030) or (area_box <= 3500 and skin_in >= 0.008):
                    continue
                is_foliage = ((cg > cr + 8) & (cg > cb + 8) & (cg > 35)) | ((cg >= cr - 4) & (cg > cb + 16) & (cg > 35))
                if float(is_foliage.mean()) >= 0.28:
                    continue
            area_box = (x2 - x1) * (y2 - y1)
            if area_box < 2500 and float(score) < 0.45:
                continue
            vehicles.append(dict(vehicle_index=len(vehicles),class_id=0,class_name='car',confidence=float(score),
                bbox_xyxy=[x1,y1,x2,y2],center_xy=[(x1+x2)/2,(y1+y2)/2]))
        return vehicles
