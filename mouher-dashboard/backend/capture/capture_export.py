"""Local extraction of selected foregrounds and tightly cropped captures.

The guided capture stores full-frame photos, masks and annotation state.  This
module derives a caller-selected foreground (optionally ignoring the automatic
base mask so the result follows the drawn polygons/brushes), crops tightly to
its bounding box, and writes mask/cutout/crop files inside the session folder.
"""

import json
import math
import re
import secrets
import shutil
import time
from pathlib import Path

import cv2
import numpy as np

from annotation_model import (
    DEFAULT_CLASSES,
    compose_masks,
    derive_binary,
    derive_subject,
    validate_annotation_state,
)
from dataset_storage import atomic_write, records as dataset_records

MODES = ("subject", "foreground", "annotations", "class")
STEP_RE = re.compile(r"^(middle|upper|lower)_photo_[0-9]{3}$")
ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")


def _png_bytes(array):
    ok, encoded = cv2.imencode(".png", array)
    if not ok:
        raise ValueError("PNG encoding failed")
    return encoded.tobytes()


def _jpg_bytes(array):
    ok, encoded = cv2.imencode(
        ".jpg", array, [cv2.IMWRITE_JPEG_QUALITY, 95]
    )
    if not ok:
        raise ValueError("JPEG encoding failed")
    return encoded.tobytes()


def _safe_path(root, relative, label):
    if not isinstance(relative, str) or not relative:
        raise ValueError("Missing " + label)
    rel = Path(relative)
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError("Invalid " + label)
    path = (root / rel).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("Invalid " + label)
    return path


def _decode_image(path, flags=cv2.IMREAD_UNCHANGED, label="image"):
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise ValueError("Missing " + label) from exc
    image = cv2.imdecode(np.frombuffer(data, np.uint8), flags)
    if image is None:
        raise ValueError("Unreadable " + label)
    return image


def _load_mask(root, row, key, shape, label):
    relative = row.get(key)
    if not relative:
        return None
    path = _safe_path(root, relative, label)
    if not path.is_file():
        return None
    mask = _decode_image(path, cv2.IMREAD_UNCHANGED, label)
    if mask.ndim == 3:
        mask = mask[:, :, 0]
    if mask.shape != shape:
        raise ValueError(label + " dimensions do not match capture")
    return mask


def _load_state(root, row):
    annotations_rel = row.get("annotations")
    if not annotations_rel:
        return None
    annotations_path = _safe_path(root, annotations_rel, "annotation file")
    if not annotations_path.is_file():
        return None
    annotations_doc = json.loads(annotations_path.read_text())
    classes_doc = {}
    if row.get("classes"):
        classes_path = _safe_path(root, row["classes"], "classes file")
        if classes_path.is_file():
            classes_doc = json.loads(classes_path.read_text())
    objects_doc = {}
    if row.get("objects"):
        objects_path = _safe_path(root, row["objects"], "objects file")
        if objects_path.is_file():
            objects_doc = json.loads(objects_path.read_text())
    state = {
        "version": annotations_doc.get("version", 2),
        "coordinateSystem": "normalized",
        "classes": classes_doc.get("classes", DEFAULT_CLASSES),
        "objects": objects_doc.get("objects", []),
        "annotations": annotations_doc.get("annotations", []),
        "activeClassId": annotations_doc.get("activeClassId", 3),
        "activeObjectId": annotations_doc.get("activeObjectId"),
    }
    return validate_annotation_state(state)


def _semantic_mask(root, row, shape, state):
    semantic = _load_mask(root, row, "semanticMask", shape, "semantic mask")
    if state is not None and row.get("baseMask"):
        base = _load_mask(root, row, "baseMask", shape, "base mask")
        if base is not None:
            return compose_masks(state, shape, base)["labels"]
    if semantic is not None:
        return semantic
    if state is None:
        raise ValueError("Semantic mask or annotation state is required")
    base = _load_mask(root, row, "baseMask", shape, "base mask")
    return compose_masks(state, shape, base)["labels"]


def _select_mask(root, row, shape, mode, state, class_ids, annotation_ids):
    if mode == "subject":
        subject = _load_mask(root, row, "subjectMask", shape, "subject mask")
        if subject is not None and not (state is not None and row.get("baseMask")):
            return (subject > 0).astype(np.uint8) * 255, state
        semantic = _semantic_mask(root, row, shape, state)
        classes = state["classes"] if state else DEFAULT_CLASSES
        return derive_subject(semantic, classes), state
    if mode == "foreground":
        binary = _load_mask(root, row, "binaryMask", shape, "binary mask")
        if binary is not None and not (state is not None and row.get("baseMask")):
            return (binary > 0).astype(np.uint8) * 255, state
        semantic = _semantic_mask(root, row, shape, state)
        return derive_binary(semantic), state
    if mode == "class":
        if state is None:
            raise ValueError("Annotation state is required for class extraction")
        declared = {cls["id"] for cls in state["classes"]}
        unknown = sorted(set(class_ids) - declared)
        if unknown:
            raise ValueError("Unknown class id in selection")
        semantic = _semantic_mask(root, row, shape, state)
        return (
            np.isin(semantic, list(class_ids)).astype(np.uint8) * 255,
            state,
        )
    if mode == "annotations":
        if state is None:
            raise ValueError(
                "This frame has no saved annotation state for polygon extraction"
            )
        exported = json.loads(json.dumps(state))
        annotations = exported["annotations"]
        if annotation_ids:
            wanted = set(annotation_ids)
            annotations = [a for a in annotations if a["id"] in wanted]
            if not annotations:
                raise ValueError(
                    "Selected annotation was not found in this frame"
                )
        if class_ids:
            wanted_classes = set(class_ids)
            annotations = [
                a for a in annotations if a["classId"] in wanted_classes
            ]
            if not annotations:
                raise ValueError(
                    "No saved annotations match the selected classes"
                )
        exported["annotations"] = annotations
        labels = compose_masks(exported, shape, None)["labels"]
        return derive_binary(labels), exported
    raise ValueError("Unsupported extraction mode")


def _validate_options(data):
    mode = data.get("mode", "subject")
    if mode not in MODES:
        raise ValueError("Unsupported extraction mode")
    margin = data.get("margin", 0.02)
    if (
        type(margin) not in (int, float)
        or not math.isfinite(margin)
        or not 0 <= margin <= 0.25
    ):
        raise ValueError("Crop margin must be between 0 and 0.25")
    steps = data.get("steps")
    if steps is not None:
        if not isinstance(steps, list) or not steps:
            raise ValueError("Steps must be a non-empty list")
        if any(not isinstance(step, str) or not STEP_RE.fullmatch(step) for step in steps):
            raise ValueError("Invalid step in extraction selection")
        steps = list(dict.fromkeys(steps))
    annotation_ids = data.get("annotationIds", data.get("annotation_ids", []))
    if not isinstance(annotation_ids, list) or any(
        not isinstance(item, str) or not ID_RE.fullmatch(item)
        for item in annotation_ids
    ):
        raise ValueError("Invalid annotation selection")
    annotation_ids = list(dict.fromkeys(annotation_ids))
    class_ids = data.get("classIds", data.get("class_ids", []))
    if not isinstance(class_ids, list) or any(
        type(item) is not int or not 1 <= item <= 254 for item in class_ids
    ):
        raise ValueError("Invalid class selection")
    class_ids = list(dict.fromkeys(class_ids))
    if mode == "class" and not class_ids:
        raise ValueError("Choose at least one class to extract")
    return mode, float(margin), steps, annotation_ids, class_ids


def _output_options(data):
    defaults = {
        "exportForeground": True,
        "exportCrops": True,
        "includeOriginalImages": False,
        "exportBackground": False,
        "includeMasks": True,
        "includeAnnotations": True,
    }
    options = {key: data.get(key, value) for key, value in defaults.items()}
    if any(type(value) is not bool for value in options.values()):
        raise ValueError("Export options must be booleans")
    treatment = data.get("backgroundTreatment", "transparent")
    if treatment not in ("transparent", "black", "white", "original"):
        raise ValueError("Invalid background treatment")
    if not any(options[key] for key in ("exportForeground", "exportCrops")):
        raise ValueError("Choose at least one foreground image output")
    options["backgroundTreatment"] = treatment
    return options


def foreground_pixels(image, mask, treatment="transparent"):
    """Extract actual color pixels; never retain hidden background RGB."""
    selected = mask > 0
    if treatment == "original":
        return image.copy()
    if treatment == "transparent":
        result = cv2.cvtColor(image, cv2.COLOR_BGR2BGRA)
        result[~selected] = 0
        result[:, :, 3] = selected.astype(np.uint8) * 255
        return result
    result = image.copy()
    result[~selected] = 255 if treatment == "white" else 0
    return result


def preview_frame(root, data):
    import base64
    from dataset_storage import record_path
    mode, _, steps, annotations, classes = _validate_options(data)
    if not steps or len(steps) != 1:
        raise ValueError("Choose exactly one saved frame")
    row = json.loads(record_path(root, steps[0]).read_text())
    image = _decode_image(_safe_path(root,row["file"],"capture"),cv2.IMREAD_COLOR)
    state = _load_state(root,row)
    mask,_ = _select_mask(root,row,image.shape[:2],mode,state,classes,annotations)
    pixels = foreground_pixels(image,mask,data.get("backgroundTreatment","transparent"))
    saved = _load_mask(root,row,"subjectMask" if mode=="subject" else "binaryMask",image.shape[:2],"saved mask") if mode in ("subject","foreground") else None
    return dict(png=base64.b64encode(_png_bytes(pixels)).decode("ascii"),
                mask=base64.b64encode(_png_bytes(mask)).decode("ascii"),
                foregroundPixels=int(np.count_nonzero(mask)),width=image.shape[1],height=image.shape[0],
                changedPixels=int(np.count_nonzero((saved>0)!=(mask>0))) if saved is not None else None,
                step=steps[0],session=root.name)


def extract_session(root, data):
    """Extract selected masks and crops into ``root/exports/<id>``."""
    root = Path(root)
    mode, margin, selected_steps, annotation_ids, class_ids = (
        _validate_options(data)
    )
    options = _output_options(data)
    frame_filter = data.get("frameFilter", "approved")
    if frame_filter not in ("processed", "passed", "approved", "manual"):
        raise ValueError("Invalid frame filter")
    video_session = (root / "video/manifest.json").is_file()
    def eligible(row):
        if row.get("temporal", {}).get("stale"):
            return False
        if video_session and frame_filter in ("processed", "passed"):
            return (row.get("state") in ("accepted", "review_pending") and
                    (frame_filter == "processed" or row.get("quality", {}).get("passed") is True))
        return (row.get("state") == "accepted" and
                (row.get("manualApproved") is True or (frame_filter != "manual" and
                 row.get("autoApproved") is True and
                 row.get("quality", {}).get("geometry", {}).get("stage") == "video_annotation" and
                 not row.get("quality", {}).get("warnings"))) and
                row.get("quality", {}).get("passed") is True)
    all_rows = dataset_records(root)
    rows = [
        row
        for row in all_rows
        if row.get("kind") == "photo"
        and eligible(row)
    ]
    if video_session:
        from backend.routes.frame_manager import timeline_ids
        manifest_order = timeline_ids(json.loads((root / "video/manifest.json").read_text()))
        rank = {step:i for i,step in enumerate(manifest_order)}
        rows = sorted((r for r in rows if r["step"] in rank), key=lambda r:rank[r["step"]])
    if selected_steps is not None:
        wanted = set(selected_steps)
        rows = [row for row in rows if row.get("step") in wanted]
    if not rows:
        raise ValueError("No saved frames matched the extraction selection")

    export_id = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)
    out = root / "exports" / export_id
    directories = {
        "foreground": options["exportForeground"],
        "crops": options["exportCrops"],
        "masks": options["includeMasks"],
        "full-masks": options["includeMasks"],
        "annotations": options["includeAnnotations"],
        "originals": options["includeOriginalImages"],
        "background": options["exportBackground"],
    }
    for sub, enabled in directories.items():
        if enabled:
            (out / sub).mkdir(parents=True, exist_ok=True)
    frames = []
    skipped = []
    if video_session:
        requested = selected_steps if selected_steps is not None else manifest_order
        by_step = {r["step"]: r for r in all_rows}
        included = {r["step"] for r in rows}
        for step in requested:
            if step in included:
                continue
            row = by_step.get(step)
            reason = ("Not processed" if row is None else "Stale reference" if row.get("temporal", {}).get("stale") else "Excluded by review filter or timeline")
            skipped.append({"step": step, "reason": reason})
    used_names = set()
    try:
        for row in rows:
            step = row.get("step", "")
            try:
                image_rel = row.get("file")
                if (
                    not isinstance(image_rel, str)
                    or Path(image_rel).name != image_rel
                    and not image_rel.startswith("images/")
                ):
                    raise ValueError("Invalid capture file path")
                image_path = _safe_path(root, image_rel, "capture image")
                image = _decode_image(
                    image_path, cv2.IMREAD_COLOR, "capture image"
                )
                shape = image.shape[:2]
                state = _load_state(root, row)
                mask, exported_state = _select_mask(
                    root,
                    row,
                    shape,
                    mode,
                    state,
                    class_ids,
                    annotation_ids,
                )
                ys, xs = np.nonzero(mask)
                if not len(xs):
                    raise ValueError("Selected foreground is empty")
                height, width = shape
                pad = round(margin * min(height, width))
                x0 = max(0, int(xs.min()) - pad)
                y0 = max(0, int(ys.min()) - pad)
                x1 = min(width, int(xs.max()) + 1 + pad)
                y1 = min(height, int(ys.max()) + 1 + pad)
                crop_mask = mask[y0:y1, x0:x1]
                extracted = foreground_pixels(image, mask, options["backgroundTreatment"])
                if options["backgroundTreatment"] == "transparent" and not np.array_equal(extracted[:, :, 3], (mask > 0).astype(np.uint8) * 255):
                    raise ValueError("Export alpha does not match selected mask")
                frame_id = row.get("frameId") or Path(image_rel).stem
                frame_id = re.sub(r"[^A-Za-z0-9_-]", "_", str(frame_id))
                name = frame_id
                suffix = 2
                while name in used_names:
                    name = frame_id + "-" + str(suffix)
                    suffix += 1
                used_names.add(name)
                paths = {}
                def save_png(key, directory, pixels):
                    relative = directory + "/" + name + ".png"
                    atomic_write(out / relative, _png_bytes(pixels))
                    paths[key] = relative

                if options["exportForeground"]:
                    save_png("foreground", "foreground", extracted)
                if options["exportCrops"]:
                    save_png("crop", "crops", extracted[y0:y1, x0:x1])
                if options["includeMasks"]:
                    save_png("mask", "masks", crop_mask)
                    save_png("fullMask", "full-masks", mask)
                if options["includeOriginalImages"]:
                    relative = "originals/" + name + image_path.suffix.lower()
                    atomic_write(out / relative, image_path.read_bytes())
                    paths["original"] = relative
                if options["exportBackground"]:
                    save_png("background", "background",
                             foreground_pixels(image, np.where(mask > 0, 0, 255).astype(np.uint8)))
                annotations_rel = None
                if options["includeAnnotations"] and exported_state is not None:
                    annotations_rel = "annotations/" + name + ".json"
                    atomic_write(
                        out / annotations_rel,
                        json.dumps(exported_state, indent=2).encode(),
                    )
                frames.append(
                    {
                        "step": step,
                        "frameId": frame_id,
                        "reviewState": row.get("state"),
                        "temporal": row.get("temporal"),
                        "manualApproved": row.get("manualApproved") is True,
                        "autoApproved": row.get("autoApproved") is True,
                        "quality": row.get("quality", {}),
                        "name": name,
                        "source": image_rel,
                        **paths,
                        "originalWidth": width,
                        "originalHeight": height,
                        "annotations": annotations_rel,
                        "cropRect": {
                            "x": x0,
                            "y": y0,
                            "width": x1 - x0,
                            "height": y1 - y0,
                            "normalized": [
                                x0 / width,
                                y0 / height,
                                (x1 - x0) / width,
                                (y1 - y0) / height,
                            ],
                        },
                        "foregroundPixels": int(np.count_nonzero(crop_mask)),
                    }
                )
            except Exception as exc:
                skipped.append({"step": step, "reason": str(exc)})
        if not frames:
            reasons = "; ".join(
                item["step"] + ": " + item["reason"] for item in skipped[:3]
            )
            raise ValueError(
                "No foreground could be extracted"
                + (": " + reasons if reasons else "")
            )
        manifest = {
            "version": 2,
            "options": options,
            "frameFilter": frame_filter,
            "annotationCoordinateSystem": "normalized-original-image",
            "session": root.name,
            "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "mode": mode,
            "margin": margin,
            "annotationIds": annotation_ids,
            "classIds": class_ids,
            "frames": frames,
            "skipped": skipped,
        }
        atomic_write(
            out / "manifest.json",
            json.dumps(manifest, indent=2).encode(),
        )
    except Exception:
        shutil.rmtree(out, ignore_errors=True)
        raise
    return {
        "path": str(out),
        "relative": str(out.relative_to(root)),
        "manifest": manifest,
        "frames": frames,
        "skipped": skipped,
    }
