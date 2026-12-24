"""Legacy polygon and brush geometry helpers."""
import cv2
import numpy as np

def apply_regions(mask, regions):
    """Apply ordered normalized include/exclude polygons, preserving holes in the base mask."""
    if not isinstance(regions, list) or len(regions) > 64:
        raise ValueError("Maximum 64 polygon regions")
    h, w = mask.shape
    out = mask.copy()
    for region in regions:
        if not isinstance(region, dict) or region.get("operation") not in (
            "include",
            "exclude",
        ):
            raise ValueError("Invalid polygon operation")
        points = region.get("points")
        if not isinstance(points, list) or not 3 <= len(points) <= 256:
            raise ValueError("Polygon needs 3 to 256 points")
        for p in points:
            if (
                not isinstance(p, list)
                or len(p) != 2
                or not all(
                    type(v) in (int, float) and np.isfinite(v) and 0 <= v <= 1
                    for v in p
                )
            ):
                raise ValueError("Invalid normalized polygon coordinate")
        pts = np.rint(np.array(points) * [w - 1, h - 1]).astype(np.int32)
        if abs(cv2.contourArea(pts)) < 1:
            raise ValueError("Polygon is too small")
        cv2.fillPoly(out, [pts], 1 if region["operation"] == "include" else 0)
    return out

def validate_point(p):
    if (
        not isinstance(p, list)
        or len(p) != 2
        or not all(
            type(v) in (int, float) and np.isfinite(v) and 0 <= v <= 1 for v in p
        )
    ):
        raise ValueError("Invalid normalized point")


def apply_strokes(mask, strokes):
    if not isinstance(strokes, list) or len(strokes) > 128:
        raise ValueError("Maximum 128 brush strokes")
    out = mask.copy()
    h, w = out.shape
    for s in strokes:
        if s.get("operation") not in ("include", "exclude"):
            raise ValueError("Invalid brush operation")
        size = s.get("size")
        points = s.get("points")
        if (
            type(size) not in (int, float)
            or not np.isfinite(size)
            or not 0.001 <= size <= 0.2
            or not isinstance(points, list)
            or not 1 <= len(points) <= 512
        ):
            raise ValueError("Invalid brush stroke")
        for p in points:
            validate_point(p)
        coords = np.rint(np.array(points) * [w - 1, h - 1]).astype(np.int32)
        width = max(1, round(size * min(h, w)))
        value = int(s["operation"] == "include")
        for p in coords:
            cv2.circle(out, tuple(p), max(1, width // 2), value, -1)
        if len(coords) > 1:
            cv2.polylines(out, [coords], False, value, width)
    return out
