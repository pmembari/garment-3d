"""Experimental single-person segmentation with SAM2 video propagation."""
import argparse
import json
from pathlib import Path
import tempfile
import shutil
import numpy as np
from PIL import Image, ImageDraw
import torch
from sam2.build_sam import build_sam2_video_predictor

def main():
    p = argparse.ArgumentParser()
    p.add_argument("frames", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--box", nargs=4, type=float, default=[0.15,0.05,0.85,0.98], help="Normalized first-frame person box x1 y1 x2 y2")
    a = p.parse_args()
    names = sorted(a.frames.glob("*.jpg"))
    a.output.mkdir(parents=True, exist_ok=False)
    masks = a.output / "masks"
    masks.mkdir()
    previews = a.output / "previews"
    previews.mkdir()
    records = []
    with tempfile.TemporaryDirectory() as tmp, torch.inference_mode():
        for i, path in enumerate(names):
            shutil.copyfile(path, Path(tmp) / f"{i:06d}.jpg")
        model = build_sam2_video_predictor("configs/sam2.1/sam2.1_hiera_s.yaml", "/content/mouher-sam2-weights/sam2.1_hiera_small.pt", device="cuda")
        state = model.init_state(video_path=tmp, offload_video_to_cpu=True, offload_state_to_cpu=True)
        w,h = Image.open(names[0]).size
        x1,y1,x2,y2 = a.box
        if not (0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1):
            p.error("invalid normalized box")
        model.add_new_points_or_box(inference_state=state, frame_idx=0, obj_id=1, box=np.array([x1*w,y1*h,x2*w,y2*h],dtype=np.float32))
        for idx, ids, logits in model.propagate_in_video(state):
            mask = (logits[0,0].cpu().numpy() > 0)
            image = Image.open(names[idx]).convert("RGB")
            if mask.shape != (image.height,image.width):
                raise RuntimeError("Mask shape mismatch")
            fraction = float(mask.mean())
            records.append(dict(name=names[idx].name, coverage=fraction))
            Image.fromarray(mask.astype(np.uint8)*255).save(masks / (names[idx].stem+".png"))
            if idx % 10 == 0 or idx == len(names)-1:
                overlay = np.asarray(image).copy()
                overlay[~mask] = (overlay[~mask]*0.25).astype(np.uint8)
                Image.fromarray(overlay).save(previews / names[idx].name)
            print(f"SAM2 MASK {idx+1}/{len(names)} coverage={fraction:.3f}", flush=True)
    (a.output/"report.json").write_text(json.dumps(records,indent=2))
    if len(records)!=len(names) or any(not 0.02 <= r["coverage"] <= 0.85 for r in records):
        raise RuntimeError("Mask coverage gate failed; inspect subject box and previews")
    print("MASK COVERAGE GATE PASSED (not semantic approval)",flush=True)

if __name__ == "__main__":
    main()
