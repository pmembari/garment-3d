"""Scene detections are metadata, not trusted masks or QA decisions."""

import math, re


def validate_scene(rows):
    if not isinstance(rows, list):
        return []
    result = []
    for r in rows[:30]:
        if not isinstance(r, dict):
            continue
        label = r.get("label")
        ident = r.get("id")
        box = r.get("box")
        score = r.get("score")
        if not isinstance(label, str) or not re.fullmatch(
            r"[A-Za-z0-9 _-]{1,60}", label
        ):
            continue
        if not isinstance(ident, str) or not re.fullmatch(r"scene-[0-9]{1,9}", ident):
            continue
        if (
            not isinstance(box, list)
            or len(box) != 4
            or not all(
                type(v) in (float, int) and math.isfinite(v) and 0 <= v <= 1
                for v in box
            )
        ):
            continue
        if (
            box[2] <= 0
            or box[3] <= 0
            or not type(score) in (float, int)
            or not 0 <= score <= 1
        ):
            continue
        result.append(
            dict(
                id=ident,
                label=label,
                box=box,
                score=score,
                source="browser_efficientdet_lite0",
            )
        )
    return result
