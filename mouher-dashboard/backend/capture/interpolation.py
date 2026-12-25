"""Bidirectional categorical mask interpolation with reliability gating."""
import numpy as np
from backend.capture.temporal import correspondence


def bracket(rows, rank, step):
    before=[r for r in rows if rank[r["step"]]<rank[step]]
    after=[r for r in rows if rank[r["step"]]>rank[step]]
    if not before or not after:
        raise ValueError("Interpolation requires a corrected keyframe on each side")
    return [max(before,key=lambda r:rank[r["step"]]),min(after,key=lambda r:rank[r["step"]])]


def fuse(fresh,left,right,left_valid,right_valid,fraction):
    """Use agreeing labels or a single reliable direction; abstain on ambiguous conflicts."""
    if not 0<fraction<1:raise ValueError("Target must lie strictly between keyframes")
    result=fresh.copy()
    agree=left_valid & right_valid & (left==right)
    only_left=left_valid & ~right_valid
    only_right=right_valid & ~left_valid
    conflict=left_valid & right_valid & (left!=right)
    # Near an endpoint, favor its reliable prediction; in the central interval
    # preserve feature-matched target labels rather than invent a class.
    if fraction<=.25:only_left |= conflict
    elif fraction>=.75:only_right |= conflict
    result[agree|only_left]=left[agree|only_left]
    result[only_right]=right[only_right]
    relevant=(fresh!=0)|(left_valid & (left!=0))|(right_valid & (right!=0))
    uncertainty=float((conflict|~(left_valid|right_valid))[relevant].mean()) if relevant.any() else 1.
    return result,uncertainty


def interpolate(target,fresh,left,right,fraction):
    a,av=correspondence(left[0],target,left[1])
    b,bv=correspondence(right[0],target,right[1])
    result,uncertainty=fuse(fresh,a,b,av,bv,fraction)
    return result,uncertainty
