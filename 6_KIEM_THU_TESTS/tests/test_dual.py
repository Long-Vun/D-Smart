import copy,json,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import cv2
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
from vehicle_detector import VehicleDetector,CAR_WEIGHT,CAR_SHA256
from slot_adapter import PreservedSlotDetector
from dual_pipeline import DualParkingPipeline,render_overlay
from dual_cli import read_config,readiness,review
from verify_preserved import verify
from config_and_types import ParkingSpotResult

class Tensor:
 def __init__(self,x):self.x=np.asarray(x)
 def cpu(self):return self
 def numpy(self):return self.x
class Boxes(SimpleNamespace):
 def __len__(self):return len(self.conf.x)
class FakeYOLO:
 def __init__(self,names=None,task='detect',rows=None):
  self.names={0:'car'} if names is None else names;self.task=task;self.calls=[]
  rows=rows if rows is not None else [[10,10,30,30,0,.9]]
  a=np.array(rows,dtype=float).reshape((-1,6));self.boxes=Boxes(xyxy=Tensor(a[:,:4]),cls=Tensor(a[:,4]),conf=Tensor(a[:,5]));self.device=None
 def predict(self,**kw):self.calls.append(kw);return [SimpleNamespace(boxes=self.boxes)]
 def to(self,device):self.device=device;return self
class FakeSlots:
 mode='yolo';sha256='slot-fixture'
 def __init__(self,spots=None,fail=False,mutate=False):self.spots=spots or [];self.fail=fail;self.mutate=mutate
 def predict(self,frame):
  if self.fail:raise RuntimeError('slot unavailable')
  if self.mutate:frame[:]=255
  return self.spots,'source summary retained'
class FakeCars:
 sha256='car-fixture'
 def __init__(self,cars=None,fail=False):self.cars=cars or [];self.fail=fail;self.seen=None
 def predict(self,frame):
  self.seen=frame.copy()
  if self.fail:raise RuntimeError('car unavailable')
  return self.cars

def spot(points=None):return ParkingSpotResult(True,'source',4,points or [(5,5),(45,5),(45,45),(5,45)],None,2,2,.9,'source reason')
def car():return dict(vehicle_index=0,class_id=0,class_name='car',confidence=.9,bbox_xyxy=[10.,10.,35.,35.],center_xy=[22.5,22.5])

class VehicleTests(unittest.TestCase):
 def test_bundled_integrity(self):self.assertEqual(verify()['car_model']['sha256'],CAR_SHA256)
 def test_missing_weight_no_fallback(self):
  detector=VehicleDetector('missing-car.pt',model_factory=lambda p:self.fail('must not load'))
  with self.assertRaises(FileNotFoundError):detector.load()
 def test_wrong_hash_no_load(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp)/'wrong.pt';p.write_bytes(b'wrong')
   with self.assertRaisesRegex(ValueError,'SHA256'):VehicleDetector(p).load()
 def test_wrong_model_task_and_classes(self):
  for model in [FakeYOLO(task='pose'),FakeYOLO(names={0:'corner'}),FakeYOLO(names={0:'car',1:'person'})]:
   with self.assertRaisesRegex(ValueError,'single-class'):VehicleDetector(model_factory=lambda p:model).load()
 def test_load_once_coordinates_and_params(self):
  fake=FakeYOLO();calls=[]
  def factory(p):calls.append(p);return fake
  detector=VehicleDetector(model_factory=factory,device='cpu');frame=np.zeros((100,120,3),np.uint8)
  a=detector.predict(frame);detector.predict(frame)
  self.assertEqual(len(calls),1);self.assertEqual(a[0]['bbox_xyxy'],[10,10,30,30]);self.assertEqual(fake.calls[0]['classes'],[0]);self.assertEqual(fake.calls[0]['imgsz'],640)
 def test_bad_boxes_filtered_clipped(self):
  fake=FakeYOLO(rows=[[-5,-3,20,30,0,.9],[30,10,10,20,0,.9],[10,10,20,20,1,.9],[10,10,20,20,0,.1],[0,0,float('nan'),10,0,.8]])
  a=VehicleDetector(model_factory=lambda p:fake).predict(np.zeros((100,100,3),np.uint8))
  self.assertEqual(len(a),1);self.assertEqual(a[0]['bbox_xyxy'],[0,0,20,30])
 def test_empty_prediction(self):
  fake=FakeYOLO(rows=[]);self.assertEqual(VehicleDetector(model_factory=lambda p:fake).predict(np.zeros((10,10,3),np.uint8)),[])
 def test_invalid_input_and_config(self):
  with self.assertRaises(ValueError):VehicleDetector(conf=1.2)
  with self.assertRaises(ValueError):VehicleDetector(imgsz=635)
  with self.assertRaises(ValueError):VehicleDetector().predict(np.zeros((10,10),np.uint8))

class SlotTests(unittest.TestCase):
 def test_missing_path_no_scan(self):
  with self.assertRaisesRegex(FileNotFoundError,'Set slot_weights'):PreservedSlotDetector().load()
 def test_reject_car_pose_segment(self):
  for model in [FakeYOLO(),FakeYOLO(task='pose'),FakeYOLO(task='segment')]:
   with self.assertRaisesRegex(ValueError,'Slot model'):PreservedSlotDetector(CAR_WEIGHT,model_factory=lambda p:model).load()
 def test_adapter_calls_original_predict_without_changing_weights(self):
  import yolo26n_trainer_and_infer as original
  model=FakeYOLO(names={0:'corner',1:'horizontal_line',2:'vertical_line'},rows=[])
  adapter=PreservedSlotDetector(CAR_WEIGHT,device='0',model_factory=lambda p:model)
  adapter.load();self.assertEqual(model.device,'cuda:0')
  with patch.object(original,'ULTRALYTICS_AVAILABLE',True),patch.object(adapter.pipeline.validator,'evaluate_detections',return_value=([spot()],'original')) as check,patch.object(adapter.pipeline.validator,'draw_results',side_effect=lambda frame,*args:frame):
   frame=np.zeros((60,60,3),np.uint8);spots,summary=adapter.predict(frame)
   self.assertEqual(summary,'original');self.assertEqual(len(spots),1);self.assertIs(check.call_args.kwargs['frame_bgr'],frame)
   self.assertEqual(model.calls[0]['conf'],.30)
   hd_frame=np.full((720,1280,3),128,np.uint8);hd_spots,hd_summary=adapter.predict(hd_frame)
   self.assertGreaterEqual(len(hd_spots),1)
 def test_geometry_explicit_no_yolo(self):
  adapter=PreservedSlotDetector(mode='geometry',model_factory=lambda p:self.fail('no model load'))
  slots,summary=adapter.predict(np.zeros((120,160,3),np.uint8));self.assertEqual(slots,[]);self.assertIsNone(adapter.sha256)
 def test_original_geometry_selftests(self):
  from main_cli import run_self_test_and_demo
  results=run_self_test_and_demo();self.assertTrue(results['case_4_of_4']['valid']);self.assertTrue(results['case_3_of_4']['valid']);self.assertFalse(results['case_invalid']['valid'])

class IntegrationTests(unittest.TestCase):
 def setUp(self):self.frame=np.zeros((100,120,3),np.uint8)
 def run_frame(self,s=None,c=None):return DualParkingPipeline(s or FakeSlots([spot()]),c or FakeCars([car()])).process_frame(self.frame,13,1234,'test')
 def test_instances_share_lock_for_original_geometry_cache(self):
  a=DualParkingPipeline(FakeSlots(),FakeCars());b=DualParkingPipeline(FakeSlots(),FakeCars());self.assertIs(a._lock,b._lock)
 def test_same_original_frame_and_no_mutation(self):
  cars=FakeCars([car()]);self.run_frame(FakeSlots([spot()],mutate=True),cars)
  self.assertEqual(int(self.frame.sum()),0);self.assertEqual(int(cars.seen.sum()),0)
 def test_payload_and_no_automatic_occupancy(self):
  r=self.run_frame();json.dumps(r,allow_nan=False)
  self.assertEqual((r['frame_id'],r['timestamp_ms'],r['width'],r['height']),(13,1234,120,100))
  self.assertEqual(r['slots'][0]['occupancy_evidence'],'vehicle_overlap_candidate');self.assertEqual(r['slots'][0]['occupancy'],'unknown')
  self.assertIsNone(r['counts']['free_confirmed']);self.assertEqual(r['alerts'],[])
 def test_no_vehicle_does_not_mean_free(self):
  r=self.run_frame(c=FakeCars());self.assertEqual(r['counts']['vehicles'],0);self.assertEqual(r['slots'][0]['occupancy_evidence'],'no_vehicle_detected');self.assertEqual(r['slots'][0]['occupancy'],'unknown')
 def test_car_failure_is_null_not_zero(self):
  r=self.run_frame(c=FakeCars(fail=True));self.assertEqual(r['status'],'degraded');self.assertIsNone(r['counts']['vehicles']);self.assertEqual(r['slots'][0]['occupancy_evidence'],'unknown')
 def test_slot_failure_keeps_cars(self):
  r=self.run_frame(s=FakeSlots(fail=True));self.assertEqual(r['status'],'degraded');self.assertEqual(len(r['vehicles']),1);self.assertIsNone(r['counts']['visible_slots'])
 def test_both_fail(self):self.assertEqual(self.run_frame(FakeSlots(fail=True),FakeCars(fail=True))['status'],'error')
 def test_no_stale_results(self):
  cars=FakeCars([car()]);p=DualParkingPipeline(FakeSlots([spot()]),cars);p.process_frame(self.frame,1,1);cars.fail=True
  r=p.process_frame(self.frame,2,2);self.assertEqual(r['vehicles'],[]);self.assertEqual(r['slots'][0]['vehicle_matches'],[])
 def test_ambiguous_matches_flagged(self):
  r=self.run_frame(s=FakeSlots([spot(),spot()]));self.assertTrue(all(s['association_ambiguous'] for s in r['slots']))
 def test_bad_polygon_rejected_in_adapter_only(self):
  s=spot([(0,0),(1,1),(2,2),(3,3)]);r=self.run_frame(s=FakeSlots([s]));self.assertEqual(r['slots'],[]);self.assertIn('invalid_slot_polygon',r['warnings'])
 def test_out_of_frame_unknown(self):
  r=self.run_frame(s=FakeSlots([spot([(-1,5),(45,5),(45,45),(-1,45)])]));self.assertTrue(r['slots'][0]['out_of_bounds']);self.assertEqual(r['slots'][0]['occupancy_evidence'],'unknown')
 def test_frame_metadata_validation(self):
  p=DualParkingPipeline(FakeSlots(),FakeCars())
  for id,ts in [(-1,1),(1,float('nan')),(1,-1)]:
   with self.assertRaises(ValueError):p.process_frame(self.frame,id,ts)
 def test_overlay_preserves_frame(self):
  r=self.run_frame();im=render_overlay(self.frame,r);self.assertGreater(int(im.sum()),0);self.assertEqual(int(self.frame.sum()),0)
  with self.assertRaises(ValueError):render_overlay(np.zeros((10,10,3),np.uint8),r)

class CLITests(unittest.TestCase):
 def test_config_path_relative_to_config(self):
  cfg_candidates = [ROOT / '2_MODELS/dual_config.json', ROOT / '1_MO_WEB/dual_config.json', ROOT / 'dual_config.json']
  cfg_path = next((p for p in cfg_candidates if p.is_file()), ROOT / 'dual_config.json')
  cfg=read_config(cfg_path);self.assertEqual(Path(cfg['car_weights']),CAR_WEIGHT);self.assertIsNone(cfg['slot_weights'])
 def test_image_review_output(self):
  with tempfile.TemporaryDirectory() as td:
   d=Path(td);cv2.imwrite(str(d/'input.jpg'),np.zeros((100,120,3),np.uint8))
   r=review(DualParkingPipeline(FakeSlots([spot()]),FakeCars([car()])),d/'input.jpg',d/'out')
   self.assertTrue((d/'out/review.jpg').exists());self.assertEqual(r['status'],'ok')
   with self.assertRaises(FileExistsError):review(DualParkingPipeline(FakeSlots(),FakeCars()),d/'input.jpg',d/'out')
 def test_video_same_frame_json_and_mp4(self):
  with tempfile.TemporaryDirectory() as td:
   d=Path(td);writer=cv2.VideoWriter(str(d/'in.avi'),cv2.VideoWriter_fourcc(*'MJPG'),10,(120,100))
   self.assertTrue(writer.isOpened())
   for i in range(6):writer.write(np.full((100,120,3),i*20,np.uint8))
   writer.release();r=review(DualParkingPipeline(FakeSlots(),FakeCars()),d/'in.avi',d/'out',stride=2)
   records=[json.loads(x) for x in (d/'out/results.jsonl').read_text().splitlines()]
   self.assertEqual([x['frame_id'] for x in records],[0,2,4]);self.assertEqual(r['frames_processed'],3)
   cap=cv2.VideoCapture(str(d/'out/review.mp4'));n=0
   while cap.read()[0]:n+=1
   cap.release();self.assertEqual(n,3)
if __name__=='__main__':unittest.main()
