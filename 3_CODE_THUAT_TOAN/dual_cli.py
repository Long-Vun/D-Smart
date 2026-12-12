"""Offline image/video review and model checks. No OpenCV GUI dependency."""
from __future__ import annotations
import argparse
import json
import math
from pathlib import Path
from datetime import datetime
import cv2
import numpy as np
from vehicle_detector import VehicleDetector,CAR_SHA256
from slot_adapter import PreservedSlotDetector
from dual_pipeline import DualParkingPipeline,render_overlay
ROOT=Path(__file__).resolve().parent

def read_config(path):
    path=Path(path).resolve();cfg=json.loads(path.read_text(encoding='utf-8-sig'))
    def resolve(value):
        if not value:return None
        p=Path(value).expanduser()
        if p.is_absolute():return str(p.resolve())
        primary=(path.parent/p).resolve()
        if primary.is_file():return str(primary)
        for fb in (path.parent.parent/p, path.parent.parent/'2_MODELS'/p, path.parent.parent/'2_MODELS'/'weights'/p.name):
            if fb.is_file():return str(fb.resolve())
        return str(primary)
    cfg['car_weights']=resolve(cfg['car_weights']);cfg['slot_weights']=resolve(cfg.get('slot_weights'))
    return cfg

def create_pipeline(cfg):
    return DualParkingPipeline(
        PreservedSlotDetector(cfg.get('slot_weights'),mode=cfg.get('slot_mode','yolo'),conf=float(cfg.get('slot_conf',.30)),device=str(cfg.get('device','0'))),
        VehicleDetector(cfg['car_weights'],conf=float(cfg.get('car_conf',.35)),imgsz=int(cfg.get('car_imgsz',640)),device=str(cfg.get('device','0')),expected_sha256=CAR_SHA256))

def readiness(pipeline):
    report={}
    for name,detector in [('slots',pipeline.slot_detector),('vehicles',pipeline.car_detector)]:
        try:
            detector.load();report[name]=dict(status='ready',sha256=detector.sha256,mode=getattr(detector,'mode','yolo'))
        except Exception as e:report[name]=dict(status='error',error=str(e))
    return report

def write_json(path,obj):path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')

def review(pipeline,source,out,max_frames=0,stride=1):
    source=Path(source).resolve()
    if not source.is_file():raise FileNotFoundError('Review source must be an existing image/video file')
    if stride<1 or max_frames<0:raise ValueError('stride >= 1 and max_frames >= 0 required')
    # Never overwrite a past review or its source.
    out=Path(out).resolve();out.mkdir(parents=True,exist_ok=False)
    if source.suffix.lower() in ('.jpg','.jpeg','.png','.bmp','.webp','.tif','.tiff'):
        image=cv2.imdecode(np.fromfile(str(source),dtype=np.uint8),cv2.IMREAD_COLOR)
        if image is None:raise ValueError('Cannot decode image')
        result=pipeline.process_frame(image,0,0,stream_id=out.name)
        write_json(out/'result.json',result)
        ok,encoded=cv2.imencode('.jpg',render_overlay(image,result))
        if not ok:raise RuntimeError('Cannot encode preview')
        encoded.tofile(str(out/'review.jpg'))
        return dict(frames=1,status=result['status'],output=str(out))
    from web_integration_service import open_video_capture_optimized
    cap=open_video_capture_optimized(source);writer=None;processed=0;read_count=0;errors=0;degraded=0;finished=False
    try:
        if not cap.isOpened():raise RuntimeError('Cannot open video')
        fps=float(cap.get(cv2.CAP_PROP_FPS))
        if (not math.isfinite(fps) or fps<=0 or fps>240.0) and source.suffix.lower() in ('.apv','.264','.h264','.hevc','.ts'):fps=30.0
        if not math.isfinite(fps) or fps<=0:raise ValueError('Video FPS unavailable; cannot assign reliable frame timestamps')
        with (out/'results.jsonl').open('w',encoding='utf-8') as log:
            while True:
                ok,frame=cap.read()
                if not ok:finished=True;break
                fid=read_count;read_count+=1
                if fid%stride:continue
                timestamp=float(cap.get(cv2.CAP_PROP_POS_MSEC))
                if not math.isfinite(timestamp) or timestamp<0 or (fid>0 and timestamp==0):timestamp=fid/fps*1000
                result=pipeline.process_frame(frame,fid,timestamp,stream_id=out.name)
                if writer is None:
                    writer=cv2.VideoWriter(str(out/'review.mp4'),cv2.VideoWriter_fourcc(*'mp4v'),fps/stride,(frame.shape[1],frame.shape[0]))
                    if not writer.isOpened():raise RuntimeError('MP4 encoder unavailable; no successful video export')
                writer.write(render_overlay(frame,result));log.write(json.dumps(result,ensure_ascii=False,allow_nan=False)+'\n');log.flush()
                processed+=1;errors+=result['status']=='error';degraded+=result['status']=='degraded'
                if processed==1 or processed%10==0:print(f"frame {fid} | cars {result['counts']['vehicles']} | slots {result['counts']['visible_slots']} | {result['status']}",flush=True)
                if max_frames and processed>=max_frames:break
        if not processed:raise ValueError('No video frames decoded')
        report=dict(frames_processed=processed,source_frames_read=read_count,stride=stride,source_fps=fps,
            error_frames=errors,degraded_frames=degraded,read_to_end=finished,occupancy_confirmed=False,
            alerts_enabled=False,output=str(out),timing_note='CAP_PROP_POS_MSEC when available; frame/fps fallback. MP4 export uses constant FPS.')
        write_json(out/'report.json',report);return report
    finally:
        cap.release()
        if writer is not None:writer.release()

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--config',type=Path,default=ROOT/'dual_config.json')
    parser.add_argument('--check',action='store_true');parser.add_argument('--source',type=Path);parser.add_argument('--pick',action='store_true')
    parser.add_argument('--output',type=Path);parser.add_argument('--slot-weights',type=Path);parser.add_argument('--device')
    parser.add_argument('--max-frames',type=int,default=0);parser.add_argument('--stride',type=int,default=1)
    args=parser.parse_args()
    try:
        cfg=read_config(args.config)
        if args.slot_weights:cfg['slot_weights']=str(args.slot_weights.resolve());cfg['slot_mode']='yolo'
        if args.device:cfg['device']=args.device
        pipeline=create_pipeline(cfg);health=readiness(pipeline);print(json.dumps(health,ensure_ascii=False,indent=2))
        if args.check:return 0 if all(x['status']=='ready' for x in health.values()) else 2
        if all(x['status']=='error' for x in health.values()):raise RuntimeError('Both branches unavailable. Fix the errors above.')
        if args.pick:
            import tkinter as tk
            from tkinter import filedialog
            root=tk.Tk();root.withdraw()
            try:chosen=filedialog.askopenfilename(title='Chon anh/video de review',filetypes=[('Images/videos','*.jpg *.jpeg *.png *.apv *.mp4 *.avi *.mov *.mkv *.webm *.ts *.m4v'),('All files','*.*')])
            finally:root.destroy()
            if not chosen:print('Cancelled');return 0
            args.source=Path(chosen)
        if args.source is None:raise ValueError('Provide --source or --pick')
        out=args.output or ROOT/'dual_runs'/datetime.now().strftime('review-%Y%m%d-%H%M%S-%f')
        print(json.dumps(review(pipeline,args.source,out,args.max_frames,args.stride),ensure_ascii=False,indent=2));return 0
    except KeyboardInterrupt:print('Stopped. Partial review retained.');return 130
    except Exception as e:print('FAILED:',e);return 1
if __name__=='__main__':raise SystemExit(main())
