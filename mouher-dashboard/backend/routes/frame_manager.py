"""Persistent non-destructive timeline, separate from source chronology."""
import json
import math
import os
import re
import tempfile
import threading
import cv2
from flask import request, jsonify

LOCK=threading.RLock()


def timeline_ids(manifest):
    ids=[f["step"] for f in manifest["frames"]]
    return manifest.get("timelineOrder",ids)


def register_manager(app, eco_path):
    @app.post("/api/capture/video/timeline")
    def video_timeline():
        try:
            d=request.get_json() or {}
            root=eco_path(d.get("session"))
            path=root/"video/manifest.json"
            with LOCK:
                m=json.loads(path.read_text())
                frames=m["frames"]
                ids={f["step"] for f in frames}
                order=d.get("order",timeline_ids(m))
                if not isinstance(order,list) or any(not isinstance(s,str) or s not in ids for s in order) or len(set(order))!=len(order):
                    raise ValueError("Invalid timeline order")
                if "addTime" in d:
                    time=float(d["addTime"])
                    if not math.isfinite(time) or time<0:
                        raise ValueError("Invalid source time")
                    fps=m["sourceFps"]
                    index=round(time*fps)
                    if index>=m["decodedFrames"]:
                        raise ValueError("Time outside video")
                    existing=next((f for f in frames if f["sourceIndex"]==index),None)
                    if existing:
                        step=existing["step"]
                    else:
                        step=next((f"middle_photo_{i:03d}" for i in range(999) if f"middle_photo_{i:03d}" not in ids),None)
                        if step is None:
                            raise ValueError("999 frame limit")
                        original=m["original"]
                        if not re.fullmatch(r"original\.(mp4|webm|mov|avi|m4v)",original):
                            raise ValueError("Invalid video source")
                        cap=cv2.VideoCapture(str(root/"video"/original))
                        try:
                            # Sequential decoding avoids unreliable keyframe seeks.
                            for _ in range(index):
                                if not cap.grab(): raise ValueError("Cannot reach source time")
                            ok,image=cap.read()
                            if not ok or image.shape[:2]!=(m["height"],m["width"]):
                                raise ValueError("Invalid source frame")
                            if not cv2.imwrite(str(root/"video/frames"/(step+".jpg")),image,[cv2.IMWRITE_JPEG_QUALITY,95]):
                                raise OSError("Cannot save frame")
                        finally:
                            cap.release()
                        frames.append(dict(step=step,sourceIndex=index,timestamp=index/fps))
                        frames.sort(key=lambda f:f["sourceIndex"])
                    if step not in order:
                        order.insert(max(0,min(len(order),int(d.get("position",len(order))))),step)
                if not order:
                    raise ValueError("Keep at least one active frame")
                m["timelineOrder"]=order
                with tempfile.NamedTemporaryFile(mode="w",dir=path.parent,delete=False) as tmp:
                    json.dump(m,tmp,indent=2)
                os.replace(tmp.name,path)
                return jsonify(m)
        except (ValueError,OSError,KeyError,TypeError) as e:
            return jsonify(error=str(e)),400
