"""Same-frame integration; review evidence only, no automatic free-space alerts."""
from __future__ import annotations
import dataclasses
import math
import threading
import time
import cv2
import numpy as np
from vehicle_detector import validate_frame

# The preserved geometry module uses a process-global OpenCV cache.
# Serialize all adapter instances in this process, not only each camera.
_INFERENCE_LOCK=threading.Lock()

class DualParkingPipeline:
    def __init__(self,slot_detector,car_detector):
        self.slot_detector=slot_detector;self.car_detector=car_detector;self._lock=_INFERENCE_LOCK

    def process_frame(self,frame,frame_id,timestamp_ms,stream_id='review'):
        validate_frame(frame)
        if type(frame_id) is not int or frame_id<0:raise ValueError('frame_id must be a non-negative integer')
        if not isinstance(timestamp_ms,(int,float)) or not math.isfinite(timestamp_ms) or timestamp_ms<0:raise ValueError('timestamp_ms must be finite and non-negative')
        if not isinstance(stream_id,str) or not 1<=len(stream_id)<=128:raise ValueError('Invalid stream_id')
        with self._lock:
            return self._process(frame.copy(),frame_id,float(timestamp_ms),stream_id)

    def _process(self,frame,frame_id,timestamp_ms,stream_id):
        start=time.perf_counter();h,w=frame.shape[:2];health={};warnings=[]
        # Each branch gets the original image, never the other branch's overlay.
        ts=time.perf_counter();spots=[];slot_summary=None
        try:
            spots,slot_summary=self.slot_detector.predict(frame.copy())
            health['slots']={'status':'ok','mode':getattr(self.slot_detector,'mode','yolo'),'sha256':getattr(self.slot_detector,'sha256',None)}
        except Exception as e:
            health['slots']={'status':'error','error':str(e),'mode':getattr(self.slot_detector,'mode','yolo')}
        health['slots']['latency_ms']=round((time.perf_counter()-ts)*1000,3)
        ts=time.perf_counter();vehicles=[]
        try:
            vehicles=self.car_detector.predict(frame.copy())
            health['vehicles']={'status':'ok','sha256':getattr(self.car_detector,'sha256',None)}
        except Exception as e:
            health['vehicles']={'status':'error','error':str(e)}
        health['vehicles']['latency_ms']=round((time.perf_counter()-ts)*1000,3)
        slots=[]
        for spot in spots:
            row=dataclasses.asdict(spot) if dataclasses.is_dataclass(spot) else dict(spot)
            poly=np.asarray(row.get('corners_xy',[]),dtype=np.float32)
            # Preserve the source result; only reject unusable coordinates for integration.
            usable=poly.shape==(4,2) and np.isfinite(poly).all()
            if usable:
                usable=bool(cv2.isContourConvex(poly) and abs(cv2.contourArea(poly))>=1)
            if not usable:
                warnings.append('invalid_slot_polygon');continue
            slot_area=abs(float(cv2.contourArea(poly)));out_of_bounds=bool((poly[:,0]<0).any() or (poly[:,0]>w).any() or (poly[:,1]<0).any() or (poly[:,1]>h).any())
            matches=[]
            if row.get('is_parking_spot') and not out_of_bounds and health['vehicles']['status']=='ok':
                for vehicle in vehicles:
                    x1,y1,x2,y2=vehicle['bbox_xyxy'];box=np.array([[x1,y1],[x2,y1],[x2,y2],[x1,y2]],np.float32)
                    intersection,_=cv2.intersectConvexConvex(poly,box)
                    if intersection<=0:continue
                    car_fraction=min(1.,float(intersection)/((x2-x1)*(y2-y1)))
                    slot_fraction=min(1.,float(intersection)/slot_area)
                    center_inside=cv2.pointPolygonTest(poly,tuple(vehicle['center_xy']),False)>=0
                    matches.append(dict(vehicle_index=vehicle['vehicle_index'],car_overlap=car_fraction,slot_overlap=slot_fraction,
                        center_inside=bool(center_inside),candidate=bool(center_inside and car_fraction>=.35 and slot_fraction>=.15)))
            candidates=[m for m in matches if m['candidate']]
            if not row.get('is_parking_spot') or out_of_bounds or health['vehicles']['status']!='ok':evidence='unknown'
            elif candidates:evidence='vehicle_overlap_candidate'
            else:evidence='no_vehicle_detected'
            slots.append(dict(slot_index=len(slots),source_result=row,polygon_xy=poly.astype(float).tolist(),
                occupancy='unknown',occupancy_evidence=evidence,vehicle_matches=matches,out_of_bounds=out_of_bounds))
        # Candidate links are frame-local and may be ambiguous. They never generate a violation.
        by_car={}
        for slot in slots:
            for match in slot['vehicle_matches']:
                if match['candidate']:by_car.setdefault(match['vehicle_index'],[]).append(slot['slot_index'])
        for slot in slots:
            slot['association_ambiguous']=len([m for m in slot['vehicle_matches'] if m['candidate']])>1 or any(len(by_car.get(m['vehicle_index'],[]))>1 for m in slot['vehicle_matches'] if m['candidate'])
        statuses=[health[k]['status'] for k in ('slots','vehicles')]
        status='ok' if statuses==['ok','ok'] else 'error' if statuses==['error','error'] else 'degraded'
        result=dict(schema='dsmart.dual.review.v1',stream_id=stream_id,frame_id=frame_id,timestamp_ms=timestamp_ms,
            width=w,height=h,coordinate_system='original_frame_pixels',status=status,health=health,vehicles=vehicles,slots=slots,
            slot_summary_raw=slot_summary,warnings=sorted(set(warnings)),alerts=[],alerting_enabled=False,
            counts=dict(vehicles=len(vehicles) if health['vehicles']['status']=='ok' else None,
                        visible_slots=sum(bool(s['source_result'].get('is_parking_spot')) for s in slots) if health['slots']['status']=='ok' else None,
                        occupied_confirmed=None,free_confirmed=None),
            total_latency_ms=round((time.perf_counter()-start)*1000,3))
        return result

def render_overlay(frame,result):
    """Only draw onto the exact frame belonging to this result."""
    validate_frame(frame)
    if frame.shape[:2]!=(result['height'],result['width']):raise ValueError('Overlay dimensions do not match result')
    out=frame.copy()
    for slot in result['slots']:
        pts=np.rint(slot['polygon_xy']).astype(np.int32)
        color=(0,165,255) if slot['occupancy_evidence']=='vehicle_overlap_candidate' else (255,190,0)
        cv2.polylines(out,[pts],True,color,2)
        x,y=map(int,pts[0]);cv2.putText(out,'slot '+str(slot['slot_index'])+' / REVIEW',(max(0,x),max(16,y)),cv2.FONT_HERSHEY_SIMPLEX,.45,color,1)
    for car in result['vehicles']:
        x1,y1,x2,y2=map(lambda n:int(round(n)),car['bbox_xyxy']);cv2.rectangle(out,(x1,y1),(x2,y2),(60,220,60),2)
        cv2.putText(out,f"car {car['confidence']:.2f}",(x1,max(15,y1-4)),cv2.FONT_HERSHEY_SIMPLEX,.5,(60,220,60),1)
    text=f"{result['status']} | frame {result['frame_id']} | cars {result['counts']['vehicles']} | slots {result['counts']['visible_slots']} | REVIEW"
    cv2.rectangle(out,(0,0),(out.shape[1],30),(22,22,22),-1);cv2.putText(out,text,(8,21),cv2.FONT_HERSHEY_SIMPLEX,.48,(240,240,240),1)
    return out
