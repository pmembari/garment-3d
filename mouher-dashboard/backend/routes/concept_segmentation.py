"""Optional local SAM concept inference. No automatic downloads or silent fallback."""
import base64
import json
import os
import time
from backend.routes.local_ai_runtime import sam_path, mark_verified
from functools import lru_cache
from threading import Lock
import cv2
import numpy as np
from flask import request, jsonify

LOCK = Lock()

@lru_cache(maxsize=1)
def model():
    import torch
    from transformers import Sam3Model, Sam3Processor
    path = str(sam_path())
    if not path or not os.path.isdir(path):
        raise ValueError("Install compatible SAM 3 weights locally and set MOUHER_SAM3_DIR")
    device = "cuda" if torch.cuda.is_available() else "cpu"
    if device == "cuda":
        from transformers import BitsAndBytesConfig
        net = Sam3Model.from_pretrained(path, local_files_only=True,
            quantization_config=BitsAndBytesConfig(load_in_8bit=True),
            device_map={"": 0}).eval()
    else:
        raise ValueError("This local SAM profile requires CUDA; no silent CPU fallback")
    return net, Sam3Processor.from_pretrained(path, local_files_only=True), device

def detect(image, classes, threshold):
    import torch
    from PIL import Image
    net, processor, device = model()
    rgb = Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
    labels = np.zeros(image.shape[:2], np.uint8)
    scores = np.zeros(image.shape[:2], np.float32)
    found = []
    for cls in classes:
        inputs = processor(images=rgb, text=cls["name"], return_tensors="pt").to(device)
        with torch.inference_mode():
            result = net(**inputs)
        output = processor.post_process_instance_segmentation(
            result, threshold=threshold, mask_threshold=0.5,
            target_sizes=[image.shape[:2]])[0]
        for mask, score in zip(output["masks"], output["scores"]):
            region = mask.detach().cpu().numpy().astype(bool)
            confidence = float(score)
            use = region & (confidence > scores)
            labels[use] = cls["id"]
            scores[use] = confidence
        if len(output["scores"]):
            found.append(cls["name"])
    return labels, found

def register_concepts(app, eco_path):
    @app.post("/api/capture/video/concepts")
    def concepts():
        try:
            d = request.get_json() or {}
            root = eco_path(d.get("session"))
            manifest = json.loads((root / "video/manifest.json").read_text())
            step = d.get("step")
            if step not in {f["step"] for f in manifest["frames"]}:
                raise ValueError("Unknown frame")
            classes = d.get("classes", [])
            if not isinstance(classes, list) or not 1 <= len(classes) <= 32:
                raise ValueError("Choose 1 to 32 target classes")
            if any(type(c.get("id")) is not int or not 1 <= c["id"] <= 254 or not isinstance(c.get("name"), str) or not 1 <= len(c["name"].strip()) <= 100 for c in classes):
                raise ValueError("Invalid class")
            if len({c["id"] for c in classes}) != len(classes):
                raise ValueError("Duplicate class ID")
            threshold = float(d.get("threshold", .5))
            if not .1 <= threshold <= .95:
                raise ValueError("Invalid confidence threshold")
            image = cv2.imread(str(root / "video/frames" / (step + ".jpg")))
            if image is None:
                raise ValueError("Frame unavailable")
            with LOCK:
                started = time.monotonic()
                labels, found = detect(image, classes, threshold)
                seconds = time.monotonic() - started
                mark_verified("sam3", seconds, model()[2], len(found))
            ok, png = cv2.imencode(".png", labels)
            if not ok:
                raise ValueError("Mask encoding failed")
            return jsonify(mask=base64.b64encode(png.tobytes()).decode("ascii"), found=found, seconds=seconds, device=model()[2], pixels=int(np.count_nonzero(labels)))
        except Exception as exc:
            return jsonify(error="SAM 3: " + str(exc)), 400
