"""Read-only inference check against the actual raw frame."""
import json
import time
import cv2
import numpy as np
from backend.routes.local_ai_runtime import LOCK, JOB, VERIFIED, mark_verified, yolo_path

def verify(data, eco_path):
    engine = data.get("engine")
    if engine not in ("sam3", "hybrid", "yolo"):
        raise ValueError("Unsupported verification engine")
    with LOCK:
        if JOB.get("state") in ("installing", "restart-required"):
            raise ValueError("Finish installation and restart first")
        for key in (("sam3", "dino") if engine == "hybrid" else (engine,)):
            VERIFIED.pop(key, None)
    root = eco_path(data.get("session"))
    step = data.get("step")
    manifest = json.loads((root / "video/manifest.json").read_text())
    if step not in {f["step"] for f in manifest["frames"]}:
        raise ValueError("Unknown frame")
    image = cv2.imread(str(root / "video/frames" / (step + ".jpg")))
    if image is None:
        raise ValueError("Raw frame unavailable")
    started = time.monotonic()
    if engine == "yolo":
        from backend.routes.yolo_segmentation import LOCK as model_lock, MODELS
        from ultralytics import YOLO
        if not yolo_path().is_file():
            raise ValueError("YOLO weights missing")
        with model_lock:
            if "s" not in MODELS:
                MODELS.clear()
                MODELS["s"] = YOLO(str(yolo_path()))
            net = MODELS["s"]
            result = net.predict(image, imgsz=640, retina_masks=True, verbose=False)[0]
            detected = 0 if result.masks is None else len(result.masks.data)
            device = str(net.device)
        mark_verified("yolo", time.monotonic()-started, device, detected)
    else:
        from backend.routes.concept_segmentation import LOCK as model_lock, detect, model
        classes = data.get("classes", [])
        if not isinstance(classes, list) or not 1 <= len(classes) <= 32 or any(type(c.get("id")) is not int or not 1 <= c["id"] <= 254 or not isinstance(c.get("name"), str) or not c["name"].strip() for c in classes):
            raise ValueError("Define 1 to 32 valid classes in Labels")
        with model_lock:
            labels, found = detect(image, classes, .5)
            if labels.shape != image.shape[:2]:
                raise ValueError("Invalid output dimensions")
            detected, device = len(found), model()[2]
        mark_verified("sam3", time.monotonic()-started, device, detected)
        if engine == "hybrid":
            from backend.capture.fewshot import features
            t = time.monotonic()
            feat = features(image, deep=True)
            if not np.isfinite(feat).all() or feat.shape[-1] <= 9:
                raise ValueError("Invalid DINO features")
            mark_verified("dino", time.monotonic()-t, "cpu", int(feat.shape[-1]))
    return dict(seconds=time.monotonic()-started, device=device, detected=detected)
