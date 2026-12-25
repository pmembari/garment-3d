"""Transfer explicit edits, not entire AI predictions, through reliable image correspondence."""
import cv2
import numpy as np
from backend.capture.temporal import correspondence


def correction_delta(final,base):
    if final.shape!=base.shape:raise ValueError("Reference base dimensions differ")
    # 255 means no edit, while 0 is an intentional background correction.
    return np.where(final!=base,final,255).astype(np.uint8)


def transfer(source,target,delta,fresh):
    if not np.any(delta!=255):return fresh.copy(),np.zeros(fresh.shape,bool)
    warped,reliable=correspondence(source,target,delta)
    # Border extrapolation cannot introduce background edits.
    use=reliable & (warped!=255)
    result=fresh.copy()
    result[use]=warped[use]
    return result,use
