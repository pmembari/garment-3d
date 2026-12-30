"""Session-local example matching, without updating network weights.

Uses local Lab color and texture features. Optional DINOv2 embeddings from a
local Hugging Face model directory augment these features. No network downloads.
"""
import os
from functools import lru_cache
import cv2
import numpy as np


@lru_cache(maxsize=1)
def _encoder(path):
    import torch
    from transformers import AutoModel, AutoImageProcessor
    processor=AutoImageProcessor.from_pretrained(path,local_files_only=True)
    model=AutoModel.from_pretrained(path,local_files_only=True,use_safetensors=True).eval()
    device="cuda" if torch.cuda.is_available() else "cpu"
    return processor,model.to(device),device


def features(image, deep=False):
    h,w=image.shape[:2]
    scale=min(1.,384/max(h,w))
    size=(max(2,round(w*scale)),max(2,round(h*scale)))
    bgr=cv2.resize(image,size,interpolation=cv2.INTER_AREA)
    lab=cv2.cvtColor(bgr,cv2.COLOR_BGR2LAB).astype(np.float32)/255
    gray=cv2.cvtColor(bgr,cv2.COLOR_BGR2GRAY).astype(np.float32)/255
    mean=cv2.GaussianBlur(gray,(0,0),2)
    variance=np.sqrt(np.maximum(0,cv2.GaussianBlur(gray*gray,(0,0),2)-mean*mean))
    local=np.concatenate([lab,cv2.GaussianBlur(lab,(0,0),2),mean[...,None],variance[...,None]*4],axis=2)
    local=np.concatenate([local,np.full((*local.shape[:2],1),.5,np.float32)],axis=2)
    local/=np.maximum(np.linalg.norm(local,axis=2,keepdims=True),1e-6)
    if deep:
        import torch
        path=os.environ.get("MOUHER_DINO3_DIR") or os.environ.get("MOUHER_DINO_DIR",os.path.expanduser("~/.cache/mouher/dinov2"))
        if not path or not os.path.isdir(path):
            raise ValueError("Set MOUHER_DINO_DIR to a local DINOv2 model directory")
        processor,model,device=_encoder(path)
        # Explicit rectangular patch grid, no center crop.
        patch=int(model.config.patch_size)
        dw=max(patch,round(size[0]/patch)*patch)
        dh=max(patch,round(size[1]/patch)*patch)
        rgb=cv2.cvtColor(cv2.resize(bgr,(dw,dh)),cv2.COLOR_BGR2RGB)
        inputs=processor(images=rgb,do_resize=False,do_center_crop=False,return_tensors="pt")
        with torch.inference_mode():
            tokens=model(pixel_values=inputs["pixel_values"].to(device)).last_hidden_state[0]
        grid=tokens[-(dh//patch)*(dw//patch):].cpu().float().numpy().reshape(dh//patch,dw//patch,-1)
        # Keep dense feature tensors bounded in memory.
        grid=cv2.resize(grid,size,interpolation=cv2.INTER_LINEAR) if grid.shape[-1]<=512 else np.stack([cv2.resize(grid[:,:,i],size) for i in range(grid.shape[-1])],axis=2)
        grid/=np.maximum(np.linalg.norm(grid,axis=2,keepdims=True),1e-6)
        local=np.concatenate([local*.5,grid*np.sqrt(.75)],axis=2)
    return local


def match(image, fresh, references, similarity=.8, edge=8, deep=False):
    """Multiple examples per class, background as a competing negative class."""
    target=features(image,deep)
    h,w=target.shape[:2]
    bank={}
    for source,labels in references:
        if source.shape[:2]!=labels.shape: raise ValueError("Reference dimensions differ")
        feat=features(source,deep)
        mask=cv2.resize(labels,(feat.shape[1],feat.shape[0]),interpolation=cv2.INTER_NEAREST)
        for label in np.unique(mask):
            interior=cv2.erode((mask==label).astype(np.uint8),np.ones((3,3),np.uint8)).astype(bool)
            vectors=feat[interior]
            if not len(vectors): continue
            # Deterministic diverse samples, bounded per reference/class.
            vectors=vectors[np.linspace(0,len(vectors)-1,min(48,len(vectors)),dtype=int)]
            bank.setdefault(int(label),[]).append(vectors)
    if len(bank)<2: return fresh.copy(),0.
    flat=target.reshape(-1,target.shape[-1])
    best=np.full(len(flat),-2,np.float32); second=best.copy()
    predicted=np.zeros(len(flat),np.uint8)
    for label,parts in bank.items():
        prototypes=np.concatenate(parts,axis=0)
        scores=np.empty(len(flat),np.float32)
        for i in range(0,len(flat),2048):
            scores[i:i+2048]=(flat[i:i+2048]@prototypes.T).max(axis=1)
        better=scores>best
        second=np.where(better,best,np.maximum(second,scores))
        best=np.maximum(best,scores);predicted[better]=label
    confident=(best>=similarity)&((best-second)>=(.04 if deep else .012))
    pred=cv2.resize(predicted.reshape(h,w),(fresh.shape[1],fresh.shape[0]),interpolation=cv2.INTER_NEAREST)
    reliable=cv2.resize(confident.reshape(h,w).astype(np.uint8),(fresh.shape[1],fresh.shape[0]),interpolation=cv2.INTER_NEAREST).astype(bool)
    # Require stronger evidence at class boundaries; do not dilate foreground.
    k=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(2*edge+1,2*edge+1))
    boundary=cv2.dilate(pred,k)!=cv2.erode(pred,k)
    reliable &= ~boundary | (pred==fresh)
    out=fresh.copy();out[reliable]=pred[reliable]
    return out,float(reliable.mean())
