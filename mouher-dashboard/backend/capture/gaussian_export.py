"""Prepare a shared, native-resolution crop for masked Gaussian reconstruction."""
import json
import shutil
from pathlib import Path
import cv2
import numpy as np
from capture_export import extract_session, _safe_path


def prepare_gaussian(root, options):
    root = Path(root)
    result = extract_session(root, {
        **options, "exportForeground": True, "exportCrops": False,
        "includeMasks": True, "includeOriginalImages": False,
        "exportBackground": False, "backgroundTreatment": "black",
    })
    out = Path(result["path"])
    target = out / "gaussian"
    try:
        frames = result["frames"]
        if len(frames) < 3:
            raise ValueError("Gaussian preparation requires at least three usable saved frames")
        dimensions = {(f["originalWidth"], f["originalHeight"]) for f in frames}
        if len(dimensions) != 1:
            raise ValueError("All frames must share the same source dimensions")
        rects = [f["cropRect"] for f in frames]
        x = min(r["x"] for r in rects)
        y = min(r["y"] for r in rects)
        right = max(r["x"] + r["width"] for r in rects)
        bottom = max(r["y"] + r["height"] for r in rects)
        (target / "images").mkdir(parents=True)
        (target / "masks").mkdir()
        mapping = []
        for i, frame in enumerate(frames):
            image = cv2.imread(str(_safe_path(out, frame["foreground"], "foreground")))
            mask = cv2.imread(str(_safe_path(out, frame["fullMask"], "mask")), cv2.IMREAD_GRAYSCALE)
            if image is None or mask is None or image.shape[:2] != mask.shape:
                raise ValueError("Missing or incompatible frame/mask")
            name = f"{i:06d}"
            crop = image[y:bottom, x:right]
            binary = np.where(mask[y:bottom, x:right] > 0, 255, 0).astype(np.uint8)
            if not cv2.imwrite(str(target / "images" / (name + ".jpg")), crop, [cv2.IMWRITE_JPEG_QUALITY, 98]):
                raise OSError("Cannot write training image")
            if not cv2.imwrite(str(target / "masks" / (name + ".png")), binary):
                raise OSError("Cannot write training mask")
            mapping.append({"image": name + ".jpg", "mask": name + ".png", "step": frame["step"], "quality": frame["quality"], "reviewState": frame["reviewState"]})
        width, height = next(iter(dimensions))
        manifest = {"schema": "mouher-gaussian-crop-v1", "sourceWidth": width,
                    "sourceHeight": height, "cropRect": {"x": x, "y": y,
                    "width": right-x, "height": bottom-y}, "frames": mapping,
                    "cameraPolicy": "Estimate shared intrinsics on cropped images with COLMAP"}
        (target / "manifest.json").write_text(json.dumps(manifest, indent=2))
    except Exception:
        shutil.rmtree(out, ignore_errors=True)
        raise
    result["trainingPath"] = str(target)
    return result
