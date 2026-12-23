"""V9 preprocessing: detect person, propagate large SAM2 masks, save crops and QA."""
import argparse
import json
import shutil
import tempfile
import time
from pathlib import Path
import numpy as np
from PIL import Image, ImageFilter
import torch
from torchvision.models.detection import retinanet_resnet50_fpn_v2, RetinaNet_ResNet50_FPN_V2_Weights
from sam2.build_sam import build_sam2_video_predictor

def main():
    p=argparse.ArgumentParser()
    p.add_argument("source",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--references",type=int,default=8)
    a=p.parse_args()
    names=sorted(a.source.glob("*.jpg"))
    if not 1<=a.references<=min(8,len(names)):p.error("Need 1..8 references and sufficient frames")
    if len(names)<3 or any(len(f.stem)!=6 or not f.stem.isdigit() for f in names):p.error("Expected numbered JPEG frames")
    for folder in ("masks","rgba","crops","previews","01_frames"):
        (a.output/folder).mkdir(parents=True,exist_ok=False)
    weights=RetinaNet_ResNet50_FPN_V2_Weights.DEFAULT
    detector=retinanet_resnet50_fpn_v2(weights=weights).eval().cuda()
    first=Image.open(names[0]).convert("RGB")
    with torch.inference_mode():
        pred=detector([weights.transforms()(first).cuda()])[0]
    ids=torch.where((pred["labels"]==1)&(pred["scores"]>=.5))[0]
    if not len(ids):raise RuntimeError("No confident person in first frame")
    best=ids[pred["scores"][ids].argmax()]
    box=pred["boxes"][best].cpu().numpy()
    confidence=float(pred["scores"][best])
    del detector,pred,ids,best
    torch.cuda.empty_cache()
    print("V9 PERSON DETECTED",box.tolist(),confidence,flush=True)
    records=[]
    last=0
    torch.cuda.reset_peak_memory_stats()
    with tempfile.TemporaryDirectory() as tmp,torch.inference_mode(),torch.autocast("cuda",dtype=torch.float16):
        for i,path in enumerate(names):shutil.copyfile(path,Path(tmp)/f"{i:06d}.jpg")
        model=build_sam2_video_predictor("configs/sam2.1/sam2.1_hiera_l.yaml","/content/mouher-v9-weights/sam2.1_hiera_large.pt",device="cuda")
        state=model.init_state(video_path=tmp,offload_video_to_cpu=True,offload_state_to_cpu=True)
        model.add_new_points_or_box(inference_state=state,frame_idx=0,obj_id=1,box=box)
        for idx,ids,logits in model.propagate_in_video(state):
            im=Image.open(names[idx]).convert("RGB")
            mask=(logits[0,0].float().cpu().numpy()>0)
            if mask.shape!=(im.height,im.width):raise RuntimeError("Mask shape mismatch")
            coverage=float(mask.mean())
            if not .02<=coverage<=.85:raise RuntimeError(f"Implausible mask {names[idx].name}: {coverage}")
            alpha=Image.fromarray(mask.astype(np.uint8)*255)
            alpha.save(a.output/"masks"/(names[idx].stem+".png"))
            x0,y0,x1,y1=alpha.getbbox()
            pad=max(4,round(.08*max(x1-x0,y1-y0)))
            crop=(max(0,x0-pad),max(0,y0-pad),min(im.width,x1+pad),min(im.height,y1+pad))
            # Soft boundary is feathering, not a learned alpha matting model.
            soft=alpha.filter(ImageFilter.GaussianBlur(.7))
            rgba=im.copy();rgba.putalpha(soft)
            rgba.crop(crop).save(a.output/"rgba"/(names[idx].stem+".png"))
            rgb=Image.composite(im,Image.new("RGB",im.size,"white"),soft).crop(crop)
            rgb.save(a.output/"crops"/names[idx].name,quality=97,subsampling=0)
            gray=np.asarray(rgb.convert("L"),dtype=np.float32)
            sharp=float(np.mean(np.diff(gray,axis=0)**2)+np.mean(np.diff(gray,axis=1)**2))
            records.append(dict(name=names[idx].name,coverage=coverage,crop=list(crop),sharpness=sharp))
            if idx%10==0 or idx==len(names)-1:rgb.thumbnail((480,720));rgb.save(a.output/"previews"/names[idx].name)
            if time.monotonic()-last>=10 or idx==len(names)-1:
                last=time.monotonic()
                print("V9 MASK",idx+1,"/",len(names),"peak allocated MiB",torch.cuda.max_memory_allocated()//2**20,flush=True)
    records.sort(key=lambda r:r["name"])
    if len(records)!=len(names) or len({r["name"] for r in records})!=len(names):raise RuntimeError("Missing or repeated masks")
    # Temporal bins maintain coverage; sharpest image per bin. Not pose-aware.
    selected=[]
    for group in np.array_split(np.arange(len(records)),a.references):
        best=max((records[i] for i in group),key=lambda r:r["sharpness"])
        selected.append(best["name"])
        shutil.copyfile(a.output/"crops"/best["name"],a.output/"01_frames"/best["name"])
    report=dict(frames=len(names),selected=selected,records=records,detector="RetinaNet ResNet50 FPN V2",segmentation="SAM2.1 Large",matting="mask feathering only",selection="temporal bins + sharpness",peak_allocated_mib=torch.cuda.max_memory_allocated()//2**20)
    (a.output/"preprocess.json").write_text(json.dumps(report,indent=2))
    print("V9 PREPROCESS COMPLETE",selected,flush=True)

if __name__=="__main__":main()
