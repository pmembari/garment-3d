"""Local prompt-box foreground segmentation and independent captured-image QA."""
import cv2
import numpy as np
import base64

def analyze(raw, box, compact=False):
    image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Invalid image")
    h,w = image.shape[:2]
    if h*w > 20000000:
        raise ValueError("Image too large")
    if len(box)!=4 or not all(isinstance(v,(int,float)) and np.isfinite(v) for v in box):
        raise ValueError("Select a subject rectangle")
    x,y,bw,bh = box
    if min(x,y)<0 or min(bw,bh)<.03 or x+bw>1 or y+bh>1:
        raise ValueError("Invalid subject rectangle")
    scale=min(1,640/max(h,w))
    small=cv2.resize(image,(max(1,round(w*scale)),max(1,round(h*scale))))
    sh,sw=small.shape[:2]
    x0=max(1,int(x*sw));y0=max(1,int(y*sh))
    x1=min(sw-1,int((x+bw)*sw));y1=min(sh-1,int((y+bh)*sh))
    if x1-x0<5 or y1-y0<5:
        raise ValueError("Subject selection too small")
    labels=np.zeros((sh,sw),np.uint8)
    cv2.grabCut(small,labels,(x0,y0,x1-x0,y1-y0),None,None,5,cv2.GC_INIT_WITH_RECT)
    mask=np.isin(labels,[1,3]).astype(np.uint8)
    ys,xs=np.where(mask)
    area=float(mask.mean())
    margin=min(xs.min()/sw,ys.min()/sh,(sw-1-xs.max())/sw,(sh-1-ys.max())/sh) if len(xs) else 0
    # If the mask presses against the prompt boundary, completeness is uncertain.
    prompt_margin=min((xs.min()-x0)/sw,(ys.min()-y0)/sh,(x1-1-xs.max())/sw,(y1-1-ys.max())/sh) if len(xs) else 0
    gray=cv2.cvtColor(small,cv2.COLOR_BGR2GRAY)
    inside=cv2.erode(mask,np.ones((5,5),np.uint8)).astype(bool)
    pixels=gray[inside]
    sharp=float(cv2.Laplacian(gray,cv2.CV_32F)[inside].var()) if pixels.size else 0
    light=float(pixels.mean()) if pixels.size else 0
    smooth=cv2.medianBlur(gray,3).astype(np.float32)
    residual=np.abs(gray.astype(np.float32)-smooth)
    flat=inside & (np.abs(cv2.Sobel(gray,cv2.CV_32F,1,0))+np.abs(cv2.Sobel(gray,cv2.CV_32F,0,1))<25)
    noise=float(np.median(residual[flat])) if flat.sum()>=100 else None
    checks=dict(subject=.02<=area<=.85, framing=margin>=.025 and prompt_margin>=.005,
                lighting=bool(pixels.size and 45<=light<=215 and (pixels<20).mean()<.35 and (pixels>245).mean()<.35),
                sharpness=sharp>=45, noise=noise is not None and noise<=8,
                resolution=min(h,w)>=1080)
    checks={k:bool(v) for k,v in checks.items()}
    full=cv2.resize(mask*255,(w,h),interpolation=cv2.INTER_NEAREST)
    def png(a):
        ok,b=cv2.imencode(".png",a)
        if not ok: raise ValueError("PNG encoding failed")
        return base64.b64encode(b).decode("ascii")
    report=dict(passed=all(checks.values()),checks=checks,area=area,margin=float(margin),
                light=light,sharpness=sharp,noise=noise,method="grabcut_box_experimental",
                mask=png(full))
    if not compact:
        rgba=cv2.cvtColor(image,cv2.COLOR_BGR2BGRA);rgba[:,:,3]=full
        report["foreground"]=png(rgba)
    return report
