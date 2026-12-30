"""Optional local YOLO segmentation; no implicit weight downloads."""
import base64
import os
import threading
import time
from backend.routes.local_ai_runtime import mark_verified
from pathlib import Path
import cv2
import numpy as np
from flask import request,jsonify

MODELS={}
LOCK=threading.Lock()



def register_yolo(app,eco_path):
    @app.post("/api/capture/video/yolo")
    def yolo():
        try:
            d=request.get_json() or {}
            import json
            root=eco_path(d.get("session"))
            step=d.get("step")
            m=json.loads((root/"video/manifest.json").read_text())
            if step not in {f["step"] for f in m["frames"]}:
                raise ValueError("Unknown frame")
            size=d.get("size","n")
            if size not in ("n","s","m"): raise ValueError("Invalid YOLO size")
            directory=Path(os.environ.get("MOUHER_YOLO_DIR",str(Path.home()/".cache/mouher/yolo")))
            weights=directory/("yolo11"+size+"-seg.pt")
            if not weights.is_file():
                raise ValueError("Place licensed YOLO weights at "+str(weights))
            confidence=float(d.get("confidence",.35))
            if not .05<=confidence<=.95: raise ValueError("Invalid confidence")
            device=d.get("device","auto")
            if device not in ("auto","cpu","0"): raise ValueError("Invalid device")
            image=cv2.imread(str(root/"video/frames"/(step+".jpg")))
            if image is None: raise ValueError("Missing frame")
            with LOCK:
                from ultralytics import YOLO
                if size not in MODELS:
                    MODELS.clear()
                    MODELS[size]=YOLO(str(weights))
                kwargs=dict(conf=confidence,retina_masks=True,verbose=False,imgsz=640)
                if device!="auto": kwargs["device"]=device
                started=time.monotonic()
                result=MODELS[size].predict(image,**kwargs)[0]
                seconds=time.monotonic()-started
                masks=[]
                if result.masks is not None:
                    for mask,cls,score in zip(result.masks.data.cpu().numpy(),result.boxes.cls.cpu().tolist(),result.boxes.conf.cpu().tolist()):
                        binary=cv2.resize(mask.astype(np.uint8),(image.shape[1],image.shape[0]),interpolation=cv2.INTER_NEAREST)
                        ok,png=cv2.imencode(".png",binary*255)
                        if ok: masks.append(dict(name=str(result.names[int(cls)]),score=score,mask=base64.b64encode(png.tobytes()).decode("ascii")))
                actual_device=str(MODELS[size].device)
                mark_verified('yolo',seconds,actual_device,len(masks))
            return jsonify(objects=masks,seconds=seconds,device=actual_device)
        except Exception as e:
            return jsonify(error=str(e)),400
