"""Conservative multiclass temporal propagation on adjacent sampled frames."""
import cv2
import numpy as np


def correspondence(previous, current, labels):
    if previous.shape != current.shape or labels.shape != current.shape[:2]:
        raise ValueError("Temporal frame dimensions differ")
    h,w=labels.shape
    scale=min(1.,960/max(h,w))
    size=(max(2,round(w*scale)),max(2,round(h*scale)))
    a=cv2.resize(cv2.cvtColor(previous,cv2.COLOR_BGR2GRAY),size)
    b=cv2.resize(cv2.cvtColor(current,cv2.COLOR_BGR2GRAY),size)
    args=(None,.5,4,21,4,7,1.5,0)
    backward=cv2.calcOpticalFlowFarneback(b,a,*args)
    forward=cv2.calcOpticalFlowFarneback(a,b,*args)
    yy,xx=np.indices(a.shape,dtype=np.float32)
    mx,my=xx+backward[:,:,0],yy+backward[:,:,1]
    opposite=cv2.remap(forward,mx,my,cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
    error=np.linalg.norm(backward+opposite,axis=2)
    photo=cv2.absdiff(b,cv2.remap(a,mx,my,cv2.INTER_LINEAR))
    valid=(error<=1.5)&(photo<=30)&(mx>=0)&(my>=0)&(mx<size[0]-1)&(my<size[1]-1)
    flow=cv2.resize(backward,(w,h),interpolation=cv2.INTER_LINEAR)
    flow[:,:,0]*=w/size[0]
    flow[:,:,1]*=h/size[1]
    y,x=np.indices((h,w),dtype=np.float32)
    warped=cv2.remap(labels,x+flow[:,:,0],y+flow[:,:,1],cv2.INTER_NEAREST,borderMode=cv2.BORDER_CONSTANT)
    reliable=cv2.resize(valid.astype(np.uint8),(w,h),interpolation=cv2.INTER_NEAREST).astype(bool)
    return warped,reliable


def propagate(previous,current,labels,fresh,edge=8):
    if labels.shape!=fresh.shape:raise ValueError("Temporal mask dimensions differ")
    warped,reliable=correspondence(previous,current,labels)
    # A boundary band is uncertain, not unconditional dilation.
    k=max(1,2*int(edge)+1)
    kernel=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(k,k))
    boundary=cv2.dilate(warped,kernel)!=cv2.erode(warped,kernel)
    result=fresh.copy()
    # Preserve tracked class interiors including explicitly corrected background.
    use=reliable & ~boundary
    result[use]=warped[use]
    # At reliable boundaries keep the tracked identity when current AI
    # agrees foreground is present; allow newly visible regions elsewhere.
    use_edge=reliable & boundary & (warped!=0) & (fresh!=0)
    result[use_edge]=warped[use_edge]
    relevant=(warped!=0)|(fresh!=0)
    coverage=float(reliable[relevant].mean()) if relevant.any() else 0.
    return result,coverage


def downstream(rows, step, order=None):
    """Stop at an independent manually corrected keyframe."""
    result=[]
    rank = {s:i for i,s in enumerate(order or sorted({r["step"] for r in rows}))}
    for row in sorted(rows,key=lambda r:rank.get(r["step"],-1)):
        if rank.get(row["step"],-1)<=rank.get(step,-1) or row.get("kind")!="photo":
            continue
        if row.get("temporal",{}).get("keyframe"):
            break
        result.append(row)
    return result
