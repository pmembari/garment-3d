"""Foreground-first V3 dataset preparation for approved V2 camera poses.

No synthetic viewpoints. Masks, eye/face quality, and camera geometry share
exact original pixel coordinates. V2 files are read-only.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .core import atomic_json, fingerprint, read_json


def padded_box(box, width, height, margin=0.08):
    """Expand YOLO xyxy without distorting camera coordinates."""
    if not 0 <= margin <= 0.3:
        raise ValueError("padding must be between 0 and 0.3")
    x1, y1, x2, y2 = (float(x) for x in box)
    dx, dy = (x2-x1)*margin, (y2-y1)*margin
    return (max(0, int(x1-dx)), max(0, int(y1-dy)),
            min(width, math.ceil(x2+dx)), min(height, math.ceil(y2+dy)))


def refine_alpha(mask, edge_px=2):
    """Small morphological close + anti-aliased edge; preserve clothing details."""
    import cv2
    import numpy as np
    if mask.ndim != 2:
        raise ValueError("expected grayscale mask")
    if edge_px < 0 or edge_px > 8:
        raise ValueError("edge_px must be 0..8")
    binary = (mask > 127).astype("uint8") * 255
    if edge_px:
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)
        # Feather at the segmentation boundary, not a wide gray halo.
        k = edge_px * 2 + 1
        binary = cv2.GaussianBlur(binary, (k, k), max(0.5, edge_px/2))
    return binary


def face_quality(image, detector=None):
    """Detect eye closure and face blur; optional MediaPipe on CPU.

    Returns fail-open quality 1.0 when no face is visible (side/back views
    still carry useful garment geometry). No face identity inference.
    """
    import cv2
    import numpy as np
    if detector is None:
        return {"face_visible": False, "face_quality": 1.0,
                "eye_open": None, "face_sharpness": None}
    result = detector.process(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
    if not result.multi_face_landmarks:
        return {"face_visible": False, "face_quality": 1.0,
                "eye_open": None, "face_sharpness": None}
    marks = result.multi_face_landmarks[0].landmark
    h, w = image.shape[:2]
    def distance(a, b):
        p, q = marks[a], marks[b]
        return math.hypot((p.x-q.x)*w, (p.y-q.y)*h)
    # Face Mesh eyelid / eye-corner indexes.
    left = (distance(159, 145)+distance(158, 153)) / max(2*distance(33, 133), 1e-6)
    right = (distance(386, 374)+distance(385, 380)) / max(2*distance(362, 263), 1e-6)
    openness = (left+right)/2
    xlo = max(0, int(min(p.x for p in marks)*w))
    xhi = min(w, int(max(p.x for p in marks)*w)+1)
    ylo = max(0, int(min(p.y for p in marks)*h))
    yhi = min(h, int(max(p.y for p in marks)*h)+1)
    region = cv2.cvtColor(image[ylo:yhi, xlo:xhi], cv2.COLOR_BGR2GRAY) if xhi>xlo and yhi>ylo else None
    sharp = float(cv2.Laplacian(region, cv2.CV_32F).var()) if region is not None else 0.0
    # Tolerant thresholds; only downweight suspect frames, never hallucinate eyes.
    eye_factor = max(0.05, min(1.0, (openness-0.09)/0.10))
    sharp_factor = max(0.05, min(1.0, sharp/90.0))
    # Eye ROIs are only used to suppress unreliable blink/blur evidence.
    # We never synthesize or retouch a person's eyes.
    eye_boxes = []
    for eye_ids in ((33, 133, 159, 145, 158, 153), (362, 263, 386, 374, 385, 380)):
        pts = [marks[j] for j in eye_ids]
        min_x, max_x = min(p.x for p in pts)*w, max(p.x for p in pts)*w
        min_y, max_y = min(p.y for p in pts)*h, max(p.y for p in pts)*h
        extra_x = max(3, (max_x-min_x)*0.25)
        extra_y = max(3, (max_y-min_y)*0.6)
        eye_boxes.append((max(0, int(min_x-extra_x)), max(0, int(min_y-extra_y)),
                          min(w, math.ceil(max_x+extra_x)), min(h, math.ceil(max_y+extra_y))))
    return {"face_visible": True, "face_quality": round(eye_factor*sharp_factor, 4),
            "eye_open": round(openness, 4), "face_sharpness": round(sharp, 1),
            "_eye_boxes": eye_boxes}


def select_temporal(rows, target):
    """Keep ordered temporal coverage; prefer clear masks/eyes when comparable."""
    if target < 1:
        raise ValueError("target must be positive")
    count = min(target, len(rows))
    out = []
    for i in range(count):
        lo = i*len(rows)//count
        hi = max(lo+1, (i+1)*len(rows)//count)
        candidates = rows[lo:hi]
        out.append(max(candidates, key=lambda x: (x["score"], -x["index"])))
    return sorted(out, key=lambda x: x["index"])


def prepare(src, dst, target=96, edge_px=2, use_face=True, reuse_v2_pose=True):
    """Create isolated V3 masked dataset. V2 source and sparse model are immutable.

    The currently validated V2 pose set is reused exactly: extra frames require
    a *new* COLMAP reconstruction and manual geometry approval.
    """
    import cv2
    import numpy as np
    src, dst = Path(src), Path(dst)
    if src.resolve() == dst.resolve():
        raise ValueError("V3 output must differ from V2 source")
    selected = read_json(src / "04_selection/selected.json", {}).get("selected", [])
    validation = read_json(src / "06_geometry/validation.json", {})
    approval = read_json(src / "06_geometry/approval.json", {})
    if not selected or not validation.get("passes_numeric_gate"):
        raise RuntimeError("V2 selected frames or approved COLMAP validation missing")
    if approval.get("approved") is not True or approval.get("geometry_key") != validation.get("key"):
        raise RuntimeError("V2 geometry not approved")
    if not reuse_v2_pose:
        raise NotImplementedError("More camera views require a separate reapproved COLMAP run")
    if target > len(selected):
        print(f"V3: requested {target} views, but only {len(selected)} have approved poses; "
              "reusing those poses. Use dense reconstruction for more views.", flush=True)
    # Selected image identifiers cannot change when reusing the existing poses.
    names = selected[:]
    model = src / "06_geometry/sparse/0"
    for filename in ("cameras.bin", "images.bin", "points3D.bin"):
        if not (model / filename).is_file():
            raise FileNotFoundError(model / filename)
    face_mesh = None
    if use_face:
        try:
            import mediapipe as mp
            face_mesh = mp.solutions.face_mesh.FaceMesh(
                static_image_mode=True, max_num_faces=1, refine_landmarks=True,
                min_detection_confidence=0.5)
            print("FACE: MediaPipe enabled (CPU)", flush=True)
        except (ImportError, AttributeError) as err:
            print(f"FACE: MediaPipe unavailable, using masks only: {err}", flush=True)
    records = []
    dst.mkdir(parents=True, exist_ok=True)
    data = dst / "07_training/dataset"
    data_images = data / "images"
    data_masks = data / "masks"
    data_sparse = data / "sparse/0"
    for folder in (data_images, data_masks, data_sparse, dst / "previews", dst / "08_evaluation"):
        folder.mkdir(parents=True, exist_ok=True)
    # Read source once to estimate a conservative global luma reference.
    brightness = []
    for name in names:
        source_img = cv2.imread(str(src / "05_export/input" / name))
        source_mask = cv2.imread(str(src / "05_export/masks" / (name + ".png")), 0)
        if source_img is None or source_mask is None:
            raise RuntimeError(f"Missing foreground source {name}")
        hsv = cv2.cvtColor(source_img, cv2.COLOR_BGR2HSV)
        valid = source_mask > 200
        if valid.any():
            brightness.append(float(np.median(hsv[:, :, 2][valid])))
    if not brightness:
        raise RuntimeError("No valid foreground brightness samples")
    reference_luma = float(np.median(brightness))
    try:
        for i, name in enumerate(names, 1):
            raw = src / "05_export/input" / name
            mask_path = src / "05_export/masks" / (name + ".png")
            image = cv2.imread(str(raw), cv2.IMREAD_COLOR)
            mask = cv2.imread(str(mask_path), cv2.IMREAD_GRAYSCALE)
            if image is None or mask is None or image.shape[:2] != mask.shape[:2]:
                raise RuntimeError(f"Image/mask missing or wrong dimensions: {name}")
            alpha = refine_alpha(mask, edge_px=edge_px)
            face = face_quality(image, face_mesh)
            eye_boxes = face.pop("_eye_boxes", [])
            # Reject unreliable eye observations only, retaining the garment.
            skip_eyes = bool(face["face_visible"] and (
                (face["eye_open"] is not None and face["eye_open"] < 0.13)
                or (face["face_sharpness"] is not None and face["face_sharpness"] < 30)))
            # Binary masks are required by the Nerfstudio full-frame loader.
            valid = (alpha >= 128).astype("uint8") * 255
            if skip_eyes:
                for x1, y1, x2, y2 in eye_boxes:
                    cv2.ellipse(valid,
                                ((x1+x2)//2, (y1+y2)//2),
                                (max(1,(x2-x1)//2), max(1,(y2-y1)//2)),
                                0, 0, 360, 0, -1)
            sharp = float(cv2.Laplacian(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), cv2.CV_32F).var())
            covered = float(np.mean(valid >= 128))
            if covered < 0.02 or covered > 0.97:
                raise RuntimeError(f"Implausible subject mask for {name}: {covered:.3f}")
            # Never crop or rescale: COLMAP cameras remain mathematically valid.
            # Black RGB outside the mask, and provide mask separately for zero loss.
            foreground = image.copy()
            # Small exposure-only correction keeps garment hues/logos intact;
            # never amplify by more than 6%.
            hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
            inside = alpha >= 200
            current_luma = float(np.median(hsv[:, :, 2][inside])) if inside.any() else reference_luma
            gain = float(np.clip(reference_luma/max(current_luma, 1), 0.94, 1.06))
            foreground = np.clip(image.astype(np.float32)*gain, 0, 255).astype("uint8")
            foreground[valid == 0] = 0
            ok, jpg = cv2.imencode(".jpg", foreground, [cv2.IMWRITE_JPEG_QUALITY, 96])
            if not ok:
                raise RuntimeError(f"Failed encoding {name}")
            (data_images / name).write_bytes(jpg.tobytes())
            # Nerfstudio looks up masks with the *same* image filename, and
            # cv2 RGB-aware loaders can read grayscale encoded PNG with .png.
            mask_name = Path(name).with_suffix(".png").name
            if not cv2.imwrite(str(data_masks / mask_name), valid):
                raise RuntimeError(f"Failed writing mask {name}")
            records.append({"index": i-1, "file": name, "sharpness": round(sharp, 2),
                            "coverage": round(covered, 4), "exposure_gain": round(gain, 4),
                            "eyes_suppressed": skip_eyes, **face})
            if i % 10 == 0 or i == len(names):
                print(f"V3 foreground {i}/{len(names)} | face visible={sum(r['face_visible'] for r in records)}",
                      flush=True)
    finally:
        if face_mesh is not None:
            face_mesh.close()
    for filename in ("cameras.bin", "images.bin", "points3D.bin"):
        shutil.copy2(model / filename, data_sparse / filename)
    with (dst / "08_evaluation/face_quality.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)
    meta = {"source_product": src.name, "selected": names, "image_count": len(names),
            "eyes_suppressed_frames": sum(r["eyes_suppressed"] for r in records),
            "reference_luma": round(reference_luma, 2),
            "mask_count": len(names), "face_visible": sum(r["face_visible"] for r in records),
            "geometry_key": validation["key"], "reuse_v2_poses": True,
            "data_format": "full-frame foreground RGB + grayscale masks, no crop",
            "notes": [
                "No virtual camera angles were generated.",
                "Additional real frames require a fresh COLMAP model and approval.",
                "Blink/blur eye pixels are omitted from ordinary masked loss; no custom weighted loss.",
                "Exposure correction is capped to plus or minus six percent."
            ]}
    atomic_json(dst / "07_training/v3_manifest.json", meta)
    atomic_json(dst / "04_selection/selected.json",
                {"selected": names, "key": fingerprint(validation["key"], "foreground-v3"), "method": "v2_camera_pose_reuse"})
    # Preserve the reviewed gate under a new product root; bind to original geometry.
    (dst / "06_geometry").mkdir(exist_ok=True, parents=True)
    shutil.copy2(src / "06_geometry/validation.json", dst / "06_geometry/validation.json")
    shutil.copy2(src / "06_geometry/approval.json", dst / "06_geometry/approval.json")
    print(f"V3 DATASET READY: {len(names)} images, {len(names)} masks, {data}", flush=True)
    return meta


def main(argv=None):
    p = argparse.ArgumentParser(description="Prepare V3 foreground with approved V2 poses")
    p.add_argument("--root", type=Path, default=Path("/content/drive/MyDrive/3Ds"))
    p.add_argument("--source", default="mouher-shirt-001-test-v2")
    p.add_argument("--product", default="mouher-shirt-001-test-v3")
    p.add_argument("--target", type=int, default=96)
    p.add_argument("--edge-px", type=int, default=2)
    p.add_argument("--no-face", action="store_true")
    args = p.parse_args(argv)
    prepare(args.root / args.source, args.root / args.product,
            target=args.target, edge_px=args.edge_px, use_face=not args.no_face)


if __name__ == "__main__":
    main()
