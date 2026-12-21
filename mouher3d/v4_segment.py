"""Incremental SAM2 mask generation for V4 dense candidates only.

The old 5fps source images and SAM2 masks are immutable. New frames are
segmented independently with short SAM2 sequences, using only requested
unmasked frames and nearest valid cached mask for a tight seed bounding box.
"""
from __future__ import annotations

import argparse
import json
import math
import shutil
import tempfile
from pathlib import Path

from .core import atomic_image, atomic_json, read_json, valid_image


def missing_plan(dst):
    plan = read_json(dst / "07_training/v4_plan.json", {})
    if plan.get("schema") != "v4-reuse-1":
        raise RuntimeError("Run V4 CPU sampling before GPU segmentation")
    missing = [n for n in plan["new_selected"]
               if not valid_image(dst / "03_masks" / (Path(n).stem + ".png"))]
    return plan, missing


def _find_seed_box(dst, filename, padding=0.1):
    import cv2
    from .v3 import padded_box

    stem = int(Path(filename).stem)
    existing = sorted(dst.glob("03_masks/*.png"))
    if not existing:
        return None
    nearest = min(existing, key=lambda x: abs(int(x.stem)-stem))
    alpha = cv2.imread(str(nearest), cv2.IMREAD_GRAYSCALE)
    frame = cv2.imread(str(dst / "01_frames" / filename))
    if alpha is None or frame is None:
        return None
    if alpha.shape[:2] != frame.shape[:2]:
        return None
    ys, xs = (alpha > 127).nonzero()
    if len(xs) < 500:
        return None
    return padded_box([int(xs.min()), int(ys.min()), int(xs.max()+1), int(ys.max()+1)],
                      frame.shape[1], frame.shape[0], padding)


def segment_new(root, product, source, chunk=8):
    import cv2
    import numpy as np
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError("V4 SAM2 requires Colab GPU")
    root = Path(root)
    dst, src = root / product, root / source
    plan, missing = missing_plan(dst)
    if not missing:
        print("V4 SAM2 CACHE HIT: no new masks needed", flush=True)
        return 0
    if chunk < 1:
        raise ValueError("chunk must be positive")
    weights = src / "checkpoints/sam2.1_hiera_small.pt"
    if not weights.is_file():
        raise FileNotFoundError(f"SAM2 weight missing: {weights}")
    from .preprocess import _get_models
    from .core import Settings, Workspace
    model, predictor = _get_models(Workspace(Settings(root=root, product=product)), weights)
    completed = 0

    # Short chunks limit GPU RAM. Cached frame masks need not be run through
    # SAM2 again, and do not enter the model's training supervision.
    for offset in range(0, len(missing), chunk):
        batch = missing[offset:offset+chunk]
        frames = [dst / "01_frames" / n for n in batch]
        for file in frames:
            if not valid_image(file):
                raise RuntimeError(f"V4 frame missing: {file}")
        with tempfile.TemporaryDirectory(prefix="mouher-v4-sam-") as tmp:
            local = Path(tmp)
            for i, file in enumerate(frames):
                shutil.copyfile(file, local / f"{i:06d}.jpg")
            anchor = len(frames)//2
            img = cv2.imread(str(frames[anchor]))
            seed = _find_seed_box(dst, batch[anchor])
            if seed is None:
                result = model(img, classes=[0], verbose=False)[0]
                boxes = result.boxes.xyxy.cpu().numpy()
                if not len(boxes):
                    raise RuntimeError(f"Unable to detect person in {batch[anchor]}")
                seed = max(boxes, key=lambda x: (x[2]-x[0])*(x[3]-x[1])).tolist()
            state = predictor.init_state(video_path=str(local),
                                         offload_video_to_cpu=True,
                                         offload_state_to_cpu=True)
            out = {}
            try:
                predictor.add_new_points_or_box(
                    inference_state=state, frame_idx=anchor, obj_id=1,
                    box=np.asarray(seed, dtype=np.float32))
                for reverse in (False, True):
                    for idx, ids, logits in predictor.propagate_in_video(
                            state, start_frame_idx=anchor, reverse=reverse):
                        ids_list = ids.tolist() if hasattr(ids, "tolist") else list(ids)
                        if 1 in ids_list:
                            mask = (logits[ids_list.index(1), 0] > 0).cpu().numpy()
                            out[idx] = (mask.astype("uint8")*255)
            finally:
                predictor.reset_state(state)
            if set(out) != set(range(len(batch))):
                raise RuntimeError("V4 SAM2 returned incomplete mask batch")
            from PIL import Image
            for i, n in enumerate(batch):
                dest = dst / "03_masks" / (Path(n).stem+".png")
                atomic_image(dest, Image.fromarray(out[i]))
                if not valid_image(dest):
                    raise RuntimeError(f"Invalid newly segmented image {n}")
                completed += 1
        print(f"V4 SAM2 NEW-ONLY {completed}/{len(missing)}; reused={len(plan['reused'])}", flush=True)

    del model, predictor
    torch.cuda.empty_cache()
    final = [n for n in plan["new_selected"]
             if not valid_image(dst / "03_masks" / (Path(n).stem+".png"))]
    if final:
        raise RuntimeError(f"Segmentation remains incomplete: {len(final)}")
    atomic_json(dst / "07_training/v4_segmentation.json",
                {"schema": "v4-segment-1", "config_key": plan["config_key"],
                 "selected_new": plan["new_selected"], "status": "completed"})
    return completed


def main():
    parser = argparse.ArgumentParser(description="Segment only new V4 frames with cached V2 masks")
    parser.add_argument("--root", type=Path, default=Path("/content/drive/MyDrive/3Ds"))
    parser.add_argument("--source", default="mouher-shirt-001-test-v2")
    parser.add_argument("--product", default="mouher-shirt-001-test-v4-dense")
    parser.add_argument("--chunk", type=int, default=8)
    args = parser.parse_args()
    segment_new(args.root, args.product, args.source, args.chunk)


if __name__ == "__main__":
    main()
