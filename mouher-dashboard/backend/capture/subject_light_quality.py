"""Exposure assessment and light adjustment validation."""
import numpy as np


LIGHT_ADJUSTMENT_FIELDS = ("exposure", "contrast", "shadows", "highlights")


def validate_light_adjustments(value):
    """Validate the optional light/luminance edit recipe attached to a capture."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError("Light adjustments must be an object")
    unknown = set(value) - set(LIGHT_ADJUSTMENT_FIELDS)
    if unknown:
        raise ValueError("Unknown light adjustment field")
    out = {}
    for key in LIGHT_ADJUSTMENT_FIELDS:
        raw = value.get(key, 0)
        if type(raw) not in (int, float) or not np.isfinite(raw):
            raise ValueError("Invalid light adjustment for " + key)
        if raw < -100 or raw > 100:
            raise ValueError("Light adjustment out of range for " + key)
        out[key] = round(float(raw), 2)
    return out


def exposure_quality(pixels):
    """Exposure clipping is distinct from naturally dark texture."""
    if pixels.size < 30:
        return dict(
            state="fail",
            reason="Insufficient exposure samples",
            median=None,
            shadow=None,
            highlight=None,
        )
    median = float(np.median(pixels))
    shadow = float((pixels <= 12).mean())
    highlight = float((pixels >= 250).mean())
    # Fail only near-total loss of detail; dark clothing and bright backdrops
    # should be recoverable warnings instead of blocking capture.
    severe = median < 10 or median > 250 or shadow > 0.85 or highlight > 0.85
    warning = median < 55 or median > 205 or shadow > 0.15 or highlight > 0.15
    state = "fail" if severe else "warning" if warning else "pass"
    return dict(
        state=state,
        median=median,
        shadow=shadow,
        highlight=highlight,
        reason=(
            "Severe exposure loss — recover with light tools or retake"
            if severe
            else "Review dark or bright detail — light tools can adjust" if warning else "Exposure acceptable"
        ),
    )
