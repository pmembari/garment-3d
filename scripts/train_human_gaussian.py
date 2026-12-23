"""Experimental masked static reconstruction; preserves all prior jobs."""
import argparse
import os
from pathlib import Path
import shutil
import sys
import subprocess
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from mouher3d import raw_gaussian as raw
from mouher3d.core import atomic_json, file_sha256, fingerprint

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--iterations",type=int,default=10000)
    p.add_argument("--box",nargs=4,type=float,default=[0.15,0.05,0.85,0.98])
    p.add_argument("--masks-only",action="store_true")
    a=p.parse_args()
    if not 1<=a.iterations<=100000:
        p.error("iterations must be 1..100000")
    source=Path(os.environ["MOUHER_DATA"])
    if (source/"01_frames").is_dir():
        source=source/"01_frames"
    images=sorted(f for f in source.glob("*.jpg") if f.is_file() and f.stat().st_size>100)
    if len(images)<3:
        raise RuntimeError("At least three JPEG frames required")
    root=Path(os.environ["MOUHER_OUTPUT"])
    product="human_gaussian"
    dst=root/product
    frames=dst/"01_frames"
    frames.mkdir(parents=True,exist_ok=False)
    names=[f.name for f in images]
    hashes={f.name:file_sha256(f) for f in images}
    for f in images:
        shutil.copy2(f,frames/f.name)
    atomic_json(dst/"checkpoints/mouher3d/raw_frames.json",dict(schema=raw.SCHEMA,key=fingerprint(hashes,raw.SCHEMA),names=names,source="selected JPEGs",sha256=hashes))
    subprocess.run(["/content/mouher-sam2/bin/python","-u","scripts/segment_human.py",str(frames),str(dst/"segmentation"),"--box",*map(str,a.box)],check=True)
    if a.masks_only:
        print("MASK PREVIEW COMPLETE",flush=True)
        return
    report=raw.geometry(root,product,names)
    registered=raw.dataset(root,product,report)
    dataset=dst/"07_training/dataset"
    masks=dataset/"masks"
    masks.mkdir()
    for name in registered:
        shutil.copy2(dst/"segmentation/masks"/(Path(name).stem+".png"),masks/(Path(name).stem+".png"))
    atomic_json(dst/"07_training/v3_manifest.json",dict(selected=registered,reuse_v2_poses=True,experimental=True))
    env=os.environ.copy()
    env["PATH"]=str(raw.ENV/"bin")+os.pathsep+env.get("PATH","")
    env["MPLBACKEND"]="Agg"
    subprocess.run([str(raw.ENV/"bin/python"),"-u","-m","mouher3d.training","--root",str(root),"--product",product,"--iterations",str(a.iterations),"--max-jobs","2","--heartbeat","10","--export","--raw-all-frames","--foreground-v3"],env=env,check=True)
    if not any(f.stat().st_size>0 for f in (dst/"09_web_export").rglob("*.ply")):
        raise RuntimeError("No Gaussian PLY")
    print("HUMAN GAUSSIAN COMPLETE (static, masked loss)",flush=True)

if __name__=="__main__":
    main()
