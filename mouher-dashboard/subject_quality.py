"""Local prompt-box foreground segmentation and independent captured-image QA."""

import cv2
import numpy as np
import base64

from annotation_model import state_json, validate_annotation_state, validate_final_masks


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


def analyze(
    raw,
    box,
    compact=False,
    regions=None,
    manual=False,
    seed=None,
    prompts=None,
    strokes=None,
    selected=None,
    mobile_mask=None,
    mobile_model=None,
    mobile_roi=None,
    semantic_raw=None,
    mobile_classes=None,
    capture_target=None,
    annotation_state=None,
    final_semantic_mask=None,
    binary_mask=None,
    subject_mask=None,
    instance_mask=None,
    base_semantic_mask=None,
    annotation_schema_version=None,
):
    image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Invalid image")
    h, w = image.shape[:2]
    if h * w > 20000000:
        raise ValueError("Image too large")
    if len(box) != 4 or not all(
        isinstance(v, (int, float)) and np.isfinite(v) for v in box
    ):
        raise ValueError("Select a subject rectangle")
    x, y, bw, bh = box
    if min(x, y) < 0 or min(bw, bh) < 0.03 or x + bw > 1 or y + bh > 1:
        raise ValueError("Invalid subject rectangle")
    scale = min(1, 640 / max(h, w))
    small = cv2.resize(image, (max(1, round(w * scale)), max(1, round(h * scale))))
    sh, sw = small.shape[:2]
    x0 = max(1, int(x * sw))
    y0 = max(1, int(y * sh))
    x1 = min(sw - 1, int((x + bw) * sw))
    y1 = min(sh - 1, int((y + bh) * sh))
    if x1 - x0 < 5 or y1 - y0 < 5:
        raise ValueError("Subject selection too small")
    has_final = any(
        value is not None
        for value in (
            annotation_state,
            final_semantic_mask,
            binary_mask,
            subject_mask,
            instance_mask,
            base_semantic_mask,
        )
    )
    final_state = None
    final_masks = None
    if has_final:
        if annotation_state is None or final_semantic_mask is None:
            raise ValueError("Final semantic mask and annotation state are required")
        final_state = validate_annotation_state(
            annotation_state, schema_version=annotation_schema_version
        )
        final_masks = validate_final_masks(
            (h, w),
            final_state,
            final_semantic_mask,
            binary_mask=binary_mask,
            subject_mask=subject_mask,
            instance_mask=instance_mask,
            base_semantic_mask=base_semantic_mask,
        )
    labels = np.zeros((sh, sw), np.uint8)
    prompts = prompts or []
    strokes = strokes or []
    if not isinstance(prompts, list) or len(prompts) > 128:
        raise ValueError("Maximum 128 guidance points")
    if seed is not None:
        prompts = [{"point": seed, "positive": True}] + prompts
    if not has_final and not manual and selected is None and mobile_mask is None:
        if prompts:
            labels[y0:y1, x0:x1] = cv2.GC_PR_BGD
            for item in prompts:
                p = item.get("point")
                validate_point(p)
                sx, sy = round(p[0] * (sw - 1)), round(p[1] * (sh - 1))
                if item.get("positive") is True:
                    cv2.circle(
                        labels, (sx, sy), max(3, min(sw, sh) // 18), cv2.GC_PR_FGD, -1
                    )
                    cv2.circle(labels, (sx, sy), 3, cv2.GC_FGD, -1)
                else:
                    cv2.circle(
                        labels, (sx, sy), max(4, min(sw, sh) // 35), cv2.GC_BGD, -1
                    )
            if np.isin(labels, [1, 3]).any() and np.isin(labels, [0, 2]).any():
                cv2.grabCut(small, labels, None, None, None, 5, cv2.GC_INIT_WITH_MASK)
            else:
                raise ValueError("Add at least one foreground guidance point")
        else:
            cv2.grabCut(
                small,
                labels,
                (x0, y0, x1 - x0, y1 - y0),
                None,
                None,
                5,
                cv2.GC_INIT_WITH_RECT,
            )
    base = np.isin(labels, [1, 3]).astype(np.uint8)
    full = cv2.resize(base, (w, h), interpolation=cv2.INTER_NEAREST)
    roi_edges = []
    roi_pixels = None
    semantic_full = None
    accept_pixels = None
    allowed_bottom = False
    critical_full = None
    sidecars = {}
    if mobile_mask is not None:
        if mobile_model not in ("selfie", "human") or manual or selected is not None:
            raise ValueError("Invalid mobile mask configuration")
        supplied = cv2.imdecode(
            np.frombuffer(mobile_mask, np.uint8), cv2.IMREAD_GRAYSCALE
        )
        if (
            supplied is None
            or supplied.size > 1024 * 1024
            or not np.isin(supplied, [0, 255]).all()
        ):
            raise ValueError("Invalid binary mobile mask")
        if mobile_roi is None:
            full = cv2.resize(supplied // 255, (w, h), interpolation=cv2.INTER_NEAREST)
        else:
            if (
                not isinstance(mobile_roi, list)
                or len(mobile_roi) != 4
                or not all(
                    type(v) in (int, float) and np.isfinite(v) for v in mobile_roi
                )
            ):
                raise ValueError("Invalid mobile ROI")
            rx, ry, rw, rh = mobile_roi
            if (
                min(rx, ry) < 0
                or min(rw, rh) < 0.03
                or rx + rw > 1.000001
                or ry + rh > 1.000001
            ):
                raise ValueError("Invalid mobile ROI")
            l, t, r, b = (
                round(rx * w),
                round(ry * h),
                min(w, round((rx + rw) * w)),
                min(h, round((ry + rh) * h)),
            )
            if r <= l or b <= t:
                raise ValueError("Empty mobile ROI")
            roi_pixels = (l, t, r, b)
            full = np.zeros((h, w), np.uint8)
            full[t:b, l:r] = cv2.resize(
                supplied // 255, (r - l, b - t), interpolation=cv2.INTER_NEAREST
            )
            if semantic_raw is not None:
                sem = cv2.imdecode(
                    np.frombuffer(semantic_raw, np.uint8), cv2.IMREAD_GRAYSCALE
                )
                max_class = 5 if mobile_model == "human" else 1
                if sem is None or sem.shape != supplied.shape or sem.max() > max_class:
                    raise ValueError("Invalid semantic labels")
                if not isinstance(mobile_classes, list) or any(
                    type(k) is not int or not 1 <= k <= max_class
                    for k in mobile_classes
                ):
                    raise ValueError("Invalid semantic selection")
                if capture_target not in (
                    "head",
                    "body",
                    "clothing",
                    "accessory",
                    "object",
                ):
                    raise ValueError("Invalid capture target")
                expected = np.isin(sem, mobile_classes).astype(np.uint8)
                if not np.array_equal(expected, supplied // 255):
                    raise ValueError("Semantic and binary masks disagree")
                al, at, ar, ab = (
                    round(x * w),
                    round(y * h),
                    round((x + bw) * w),
                    round((y + bh) * h),
                )
                if not (l <= al < ar <= r and t <= at < ab <= b):
                    raise ValueError("Accept ROI must be inside processing ROI")
                accept_pixels = (al, at, ar, ab)
                semantic_full = np.full((h, w), 255, np.uint8)
                semantic_full[t:b, l:r] = cv2.resize(
                    sem, (r - l, b - t), interpolation=cv2.INTER_NEAREST
                )
                allowed_bottom = capture_target == "head" and mobile_model == "human"
                critical_full = (
                    np.isin(semantic_full, [1, 3]).astype(np.uint8)
                    if allowed_bottom
                    else full.copy()
                )
            # Inspect the unedited model prediction so erasing clipped edges cannot silently pass.
            edge = max(1, round(min(supplied.shape) * 0.005))
            for name, band in (
                ("left", supplied[:, :edge]),
                ("right", supplied[:, -edge:]),
                ("top", supplied[:edge, :]),
                ("bottom", supplied[-edge:, :]),
            ):
                if allowed_bottom:
                    semantic_band = {
                        "left": sem[:, :edge],
                        "right": sem[:, -edge:],
                        "top": sem[:edge, :],
                        "bottom": sem[-edge:, :],
                    }[name]
                    if np.isin(semantic_band, [1, 3]).any():
                        roi_edges.append(name)
                elif np.any(band):
                    roi_edges.append(name)
    if selected is not None:
        if not isinstance(selected, list) or any(
            type(k) is not int or not 0 <= k < 10 for k in selected
        ):
            raise ValueError("Invalid color region selection")
        from studio import regions_for

        full = np.isin(regions_for(image), selected).astype(np.uint8)
    if has_final:
        semantic_full = final_masks["semantic"]
        binary_full = final_masks["binary"]
        subject_full = final_masks["subject"]
        instance_full = final_masks["instances"]
        base_full = final_masks["base"]
        if base_full is None:
            base_full = np.zeros((h, w), np.uint8)
        full = (subject_full > 0).astype(np.uint8)
        accept_pixels = None
        roi_pixels = None
        roi_edges = []
        allowed_bottom = False
        critical_full = None
        sidecars = {
            "semantic": semantic_full,
            "ignore": np.zeros((h, w), np.uint8),
            "trimap": subject_full,
            "alpha": subject_full.copy(),
            "binary_mask": binary_full,
            "subject_mask": subject_full,
            "semantic_mask": semantic_full,
            "instance_mask": (
                instance_full
                if instance_full is not None
                else np.zeros((h, w), np.uint8)
            ),
            "base_mask": base_full,
        }
    else:
        full = apply_regions(full, regions or [])
        full = apply_strokes(full, strokes)
    if accept_pixels is not None:
        al, at, ar, ab = accept_pixels
        context = full.copy()
        valid = np.zeros((h, w), np.uint8)
        valid[at:ab, al:ar] = 1
        full *= valid
        edge_x = max(1, round((ar - al) * 0.025))
        edge_y = max(1, round((ab - at) * 0.025))
        for name, band in (
            ("left", critical_full[at:ab, : al + edge_x]),
            ("right", critical_full[at:ab, ar - edge_x :]),
            ("top", critical_full[: at + edge_y, al:ar]),
            ("bottom", critical_full[ab - edge_y :, al:ar]),
        ):
            if np.any(band) and name not in roi_edges:
                roi_edges.append(name)
        if not allowed_bottom:
            for name, band in (
                ("left", context[at:ab, : al + edge_x]),
                ("right", context[at:ab, ar - edge_x :]),
                ("top", context[: at + edge_y, al:ar]),
                ("bottom", context[ab - edge_y :, al:ar]),
            ):
                if np.any(band) and name not in roi_edges:
                    roi_edges.append(name)
        ignore = (1 - valid) * 255
        trimap = np.where(valid == 0, 128, full * 255).astype(np.uint8)
        alpha = cv2.GaussianBlur(context * 255, (5, 5), 0) * valid
        sidecars = {
            "semantic": semantic_full,
            "ignore": ignore,
            "trimap": trimap,
            "alpha": alpha,
        }
    mask = cv2.resize(full, (sw, sh), interpolation=cv2.INTER_NEAREST)
    ys, xs = np.where(mask)
    area = float(mask.mean())
    margin = (
        min(
            xs.min() / sw,
            ys.min() / sh,
            (sw - 1 - xs.max()) / sw,
            (sh - 1 - ys.max()) / sh,
        )
        if len(xs)
        else 0
    )
    # If the mask presses against the prompt boundary, completeness is uncertain.
    prompt_margin = (
        min(
            (xs.min() - x0) / sw,
            (ys.min() - y0) / sh,
            (x1 - 1 - xs.max()) / sw,
            (y1 - 1 - ys.max()) / sh,
        )
        if len(xs)
        else 0
    )
    if accept_pixels is not None:
        al, at, ar, ab = accept_pixels
        area = float(full.sum() / ((ar - al) * (ab - at)))
        margin = (
            min(xs.min() / sw, ys.min() / sh, (sw - 1 - xs.max()) / sw)
            if allowed_bottom and len(xs)
            else margin
        )
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    inside = cv2.erode(mask, np.ones((5, 5), np.uint8)).astype(bool)
    if allowed_bottom:
        head = cv2.resize(
            critical_full * full, (sw, sh), interpolation=cv2.INTER_NEAREST
        )
        inside = cv2.erode(head, np.ones((5, 5), np.uint8)).astype(bool)
    pixels = gray[inside]
    sharp = float(cv2.Laplacian(gray, cv2.CV_32F)[inside].var()) if pixels.size else 0
    light = float(pixels.mean()) if pixels.size else 0
    smooth = cv2.medianBlur(gray, 3).astype(np.float32)
    residual = np.abs(gray.astype(np.float32) - smooth)
    flat = inside & (
        np.abs(cv2.Sobel(gray, cv2.CV_32F, 1, 0))
        + np.abs(cv2.Sobel(gray, cv2.CV_32F, 0, 1))
        < 25
    )
    noise = float(np.median(residual[flat])) if flat.sum() >= 100 else None
    exposure_pixels = pixels
    exposure_source = "foreground"
    if allowed_bottom:
        face = cv2.resize(
            ((semantic_full == 3) & (full > 0)).astype(np.uint8),
            (sw, sh),
            interpolation=cv2.INTER_NEAREST,
        )
        face = cv2.erode(face, np.ones((3, 3), np.uint8)).astype(bool)
        if face.sum() >= 30:
            exposure_pixels = gray[face]
            exposure_source = "face_skin"
    exposure = exposure_quality(exposure_pixels)
    exposure["source"] = exposure_source
    checks = dict(
        subject=0.02 <= area <= 0.85,
        framing=(not roi_edges if accept_pixels is not None else margin >= 0.025)
        and (
            bool(
                regions
                or strokes
                or selected is not None
                or mobile_mask is not None
                or has_final
            )
            or prompt_margin >= 0.005
        ),
        lighting=exposure["state"] != "fail",
        sharpness=sharp >= 45,
        noise=noise is not None and noise <= 8,
        resolution=min(h, w) >= 1080,
    )
    if roi_pixels is not None:
        checks["roi_clearance"] = not roi_edges
    checks = {k: bool(v) for k, v in checks.items()}
    full = full * 255

    def png(a):
        ok, b = cv2.imencode(".png", a)
        if not ok:
            raise ValueError("PNG encoding failed")
        return base64.b64encode(b).decode("ascii")

    report = dict(
        passed=all(checks.values()),
        checks=checks,
        area=area,
        margin=float(margin),
        light=light,
        exposure=exposure,
        warnings=["lighting"] if exposure["state"] == "warning" else [],
        sharpness=sharp,
        noise=noise,
        mobile_roi=mobile_roi,
        roi_edges=roi_edges,
        method=(
            "semantic_annotations"
            if has_final
            else (
                ("browser_mediapipe_" + mobile_model)
                if mobile_mask is not None
                else (
                    "manual_multipolygon"
                    if manual
                    else "color_regions"
                    if selected is not None
                    else "grabcut_multipolygon"
                )
            )
        ),
        regions=regions or [],
        manualBase=bool(manual),
        seed=seed,
        prompts=prompts,
        strokes=strokes,
        selected=selected,
        mask=png(full),
    )
    if has_final:
        rgba = cv2.cvtColor(image, cv2.COLOR_BGR2BGRA)
        rgba[:, :, 3] = subject_full
        sidecars["foreground"] = rgba
        report.update(
            accept_roi=box,
            capture_target=capture_target,
            mobile_classes=mobile_classes,
            mask_schema="semantic-v2",
            annotationSchemaVersion=final_state["version"],
            annotationCount=len(final_state["annotations"]),
            objectCount=len(final_state["objects"]),
            classCount=len(final_state["classes"]),
            subjectOnly=True,
            sidecars={k: png(v) for k, v in sidecars.items()},
        )
        report["foreground"] = png(rgba)
    else:
        if sidecars:
            report.update(
                accept_roi=box,
                capture_target=capture_target,
                mobile_classes=mobile_classes,
                mask_schema="roi-v2",
                sidecars={k: png(v) for k, v in sidecars.items()},
            )
        if not compact:
            rgba = cv2.cvtColor(image, cv2.COLOR_BGR2BGRA)
            rgba[:, :, 3] = full
            report["foreground"] = png(rgba)
    return report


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
