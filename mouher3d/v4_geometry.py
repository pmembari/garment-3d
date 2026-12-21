"""V4 economical image selection and COLMAP with masked, sequential matching.

Geometry ALWAYS needs a new, explicit approval; no training is started here.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import shutil
import subprocess
import tempfile
from pathlib import Path

from .core import atomic_json, fingerprint, read_json, valid_image


def choose_frames(plan, sharpness, target):
    """Select temporal bins among real cached+new frames, preferring clear masks.

    Real image timestamps are the only ordering signal; angle claims are
    deliberately avoided. All bins are represented if there are enough frames.
    """
    eligible = plan["eligible"]
    if not eligible:
        raise ValueError("No eligible frames")
    k = min(target, len(eligible))
    selected = []
    for i in range(k):
        start = i * len(eligible)//k
        end = max(start+1,(i+1)*len(eligible)//k)
        choices = eligible[start:end]
        selected.append(max(choices, key=lambda x: (sharpness[x], -int(Path(x).stem))))
    return sorted(selected)


def _quality(root, filename):
    import cv2
    import numpy as np
    frame = cv2.imread(str(root / "01_frames" / filename), cv2.IMREAD_GRAYSCALE)
    alpha = cv2.imread(str(root / "03_masks" / (Path(filename).stem+".png")),
                       cv2.IMREAD_GRAYSCALE)
    if frame is None or alpha is None or frame.shape != alpha.shape:
        raise RuntimeError(f"Bad V4 frame/mask {filename}")
    inside = alpha > 127
    covered = float(inside.mean())
    border = float((inside[0].mean()+inside[-1].mean()+inside[:,0].mean()+inside[:,-1].mean())/4)
    if covered < 0.02 or covered > 0.97:
        return 0.0, covered, border
    interior = cv2.erode(inside.astype("uint8"), np.ones((5,5),np.uint8),iterations=2).astype(bool)
    sharp = float(cv2.Laplacian(frame,cv2.CV_32F)[interior].var()) if interior.sum()>100 else 0
    score = math.log1p(max(sharp,0.0)) * max(0.25,1.0-2*border) * min(1.0,covered/0.1)
    return score, covered, border


def export_selected(root, product):
    from PIL import Image
    dst = Path(root) / product
    plan = read_json(dst / "07_training/v4_plan.json", {})
    if plan.get("schema") != "v4-reuse-1":
        raise RuntimeError("Run V4 sampling first")
    rows = []
    scores = {}
    for i, name in enumerate(plan["eligible"],1):
        if not valid_image(dst / "01_frames" / name):
            raise FileNotFoundError(name)
        mask = dst / "03_masks" / (Path(name).stem+".png")
        if not valid_image(mask):
            raise RuntimeError(f"V4 mask missing: {mask}; run GPU SAM2 new-only first")
        with Image.open(dst / "01_frames" / name) as img, Image.open(mask) as alpha:
            if img.size != alpha.size:
                raise RuntimeError(f"Mask size mismatch: {name}")
        score, coverage, border = _quality(dst, name)
        scores[name] = score
        rows.append({"frame":name,"score":score,"coverage":coverage,"border":border})
        if i%20 == 0 or i == len(plan["eligible"]):
            print(f"V4 QUALITY {i}/{len(plan['eligible'])}",flush=True)
    names = choose_frames(plan, scores, plan["target"])
    output = dst / "05_export"
    for folder in ("input","masks"):
        (output / folder).mkdir(parents=True,exist_ok=True)
    for i,name in enumerate(names,1):
        frame = dst/"01_frames"/name
        mask = dst/"03_masks"/(Path(name).stem+".png")
        copy_targets = ((frame,output/"input"/name), (mask,output/"masks"/(name+".png")))
        for source,target in copy_targets:
            if not valid_image(target):
                shutil.copy2(source,target)
        if i%20 == 0 or i == len(names):
            print(f"V4 EXPORT {i}/{len(names)}",flush=True)
    (dst / "04_selection").mkdir(parents=True,exist_ok=True)
    with (dst/"04_selection/scores.csv").open("w",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=("frame","score","coverage","border"))
        writer.writeheader()
        writer.writerows(rows)
    key=fingerprint(plan["config_key"],names,"v4-selection-1")
    existing=read_json(dst/"04_selection/selected.json",{})
    if existing.get("key") and existing.get("key") != key:
        raise RuntimeError("New selection conflicts with prior geometry: choose new product ID")
    atomic_json(dst/"04_selection/selected.json",{
        "selected":names,"key":key,"method":"real_video_temporal_quality_v4",
        "warning":"Temporal coverage does NOT prove angular diversity."})
    print(f"V4 SELECTED {len(names)}/{len(plan['eligible'])} | reused and new masks",
          flush=True)
    return names


def _stats(model,expected):
    images=model/"images.txt"
    points=model/"points3D.txt"
    rows=[line.strip() for line in images.read_text().splitlines()
          if line.strip() and not line.startswith("#")]
    if len(rows)%2:
        raise RuntimeError("Bad COLMAP images.txt")
    names=[rows[i].split()[9] for i in range(0,len(rows),2)]
    errors=[]
    for line in points.read_text().splitlines():
        if line.startswith("#") or not line.strip():
            continue
        chunks=line.split()
        if len(chunks)>=8:
            errors.append(float(chunks[7]))
    return {"registered":len(names),"expected":expected,
            "registered_fraction":len(names)/expected,
            "registered_images":names,"point_count":len(errors),
            "mean_point_reprojection_error_px":sum(errors)/len(errors) if errors else None}


def _run(args):
    print("$ "+" ".join(map(str,args)),flush=True)
    subprocess.run([str(x) for x in args],check=True)


def reconstruct(root,product,neighbors=10,min_fraction=.9,max_px=2.0):
    """Sequential matcher reduces pairs; explicit end-to-start pairs close 360 timeline."""
    dst=Path(root)/product
    selection=read_json(dst/"04_selection/selected.json",{})
    names=selection.get("selected",[])
    if not names or not selection.get("key"):
        raise RuntimeError("Run V4 selection first")
    if neighbors < 2 or neighbors > 100:
        raise ValueError("neighbors must be between 2 and 100")
    key=fingerprint(selection["key"],neighbors,min_fraction,max_px,"v4-colmap-sequential-1")
    validation=dst/"06_geometry/validation.json"
    old=read_json(validation,{})
    sparse=dst/"06_geometry/sparse/0"
    if old.get("key")==key and all(valid_image(dst/"05_export/input"/n) for n in names) and all(
            (sparse/n).is_file() for n in ("images.bin","cameras.bin","points3D.bin")):
        print("V4 GEOMETRY CACHE HIT; preserving existing reconstruction",flush=True)
        return old
    if validation.exists() or (dst/"06_geometry/approval.json").exists():
        raise RuntimeError("Existing geometry or approval differs: use a new product ID, never silently overwrite")
    if not shutil.which("colmap"):
        raise RuntimeError("Install COLMAP in CPU runtime")
    with tempfile.TemporaryDirectory(prefix="mouher-v4-colmap-") as temp:
        tmp=Path(temp)
        images=tmp/"images"
        masks=tmp/"masks"
        images.mkdir()
        masks.mkdir()
        for i,name in enumerate(names,1):
            shutil.copyfile(dst/"05_export/input"/name,images/name)
            shutil.copyfile(dst/"05_export/masks"/(name+".png"),masks/(name+".png"))
            if i%20==0 or i==len(names):
                print(f"V4 COLMAP STAGING {i}/{len(names)}",flush=True)
        db=tmp/"database.db"
        output=tmp/"sparse"
        output.mkdir()
        _run(["colmap","feature_extractor","--database_path",db,
              "--image_path",images,"--ImageReader.mask_path",masks,
              "--ImageReader.single_camera","1","--SiftExtraction.use_gpu","0"])
        _run(["colmap","sequential_matcher","--database_path",db,
              "--SiftMatching.use_gpu","0",
              "--SequentialMatching.overlap",str(neighbors),
              "--SequentialMatching.loop_detection","0"])
        # Explicit ring-closing image pairs do not need a large vocabulary tree.
        # They are not geometric evidence until actual COLMAP matching succeeds.
        first, last = names[:min(neighbors,len(names))], names[-min(neighbors,len(names)):]
        closure = sorted({tuple(sorted((a,b))) for a in first for b in last if a != b})
        if closure:
            pair_file = tmp/"loop_pairs.txt"
            pair_file.write_text("".join(f"{a} {b}\\n" for a,b in closure))
            _run(["colmap","matches_importer","--database_path",db,
                  "--match_list_path",pair_file,"--match_type","pairs",
                  "--SiftMatching.use_gpu","0"])
        _run(["colmap","mapper","--database_path",db,
              "--image_path",images,"--output_path",output])
        candidates=[p for p in output.iterdir() if p.is_dir()]
        if not candidates:
            raise RuntimeError("COLMAP mapper produced no sparse model")
        models=[]
        for candidate in candidates:
            converted=tmp/"txt"/candidate.name
            converted.mkdir(parents=True,exist_ok=True)
            _run(["colmap","model_converter","--input_path",candidate,
                  "--output_path",converted,"--output_type","TXT"])
            models.append((_stats(converted,len(names)),candidate,converted))
        result, model, model_text=max(models,key=lambda v:v[0]["registered"])
        if not all((model/n).is_file() for n in ("cameras.bin","images.bin","points3D.bin")):
            raise RuntimeError("COLMAP output incomplete")
        sparse.mkdir(parents=True,exist_ok=True)
        for n in ("cameras.bin","images.bin","points3D.bin"):
            shutil.copy2(model/n,sparse/n)
        for n in ("cameras.txt","images.txt","points3D.txt"):
            shutil.copy2(model_text/n,sparse/n)
    mean=result["mean_point_reprojection_error_px"]
    result.update({
        "key":key,"passes_numeric_gate":bool(result["registered_fraction"]>=min_fraction
            and result["point_count"]>0 and mean is not None and mean<=max_px),
        "matcher":"sequential_with_explicit_end_start_matches",
        "matching_neighbors":neighbors,
        "warning":"Camera/garment/face quality requires visual review; never auto-approve."})
    atomic_json(validation,result)
    print(f"V4 GEOMETRY {result['registered']}/{result['expected']} "
          f"points={result['point_count']} reprojection_px={mean} gate={result['passes_numeric_gate']}",
          flush=True)
    return result


def main():
    parser=argparse.ArgumentParser(description="V4 select real segmented frames and cheaper sequential COLMAP")
    parser.add_argument("stage",choices=("select","geometry"))
    parser.add_argument("--root",type=Path,default=Path("/content/drive/MyDrive/3Ds"))
    parser.add_argument("--product",default="mouher-shirt-001-test-v4-dense")
    parser.add_argument("--neighbors",type=int,default=10)
    args=parser.parse_args()
    if args.stage=="select":
        export_selected(args.root,args.product)
    else:
        reconstruct(args.root,args.product,args.neighbors)


if __name__=="__main__":
    main()
