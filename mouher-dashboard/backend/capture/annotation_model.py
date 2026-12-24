"""Validation for versioned semantic annotation state and lossless masks.

The browser owns interactive drawing; this module is the trust boundary for
persisted/QA data.  Label masks are single-channel PNG files.  Class IDs are
0..254 (0 is background); instance masks use 0 for background, 255 for an
unassigned foreground object, and 1..N for the corresponding object entry.
"""

import json
import math
import re

import cv2
import numpy as np

SCHEMA_VERSION = 2
MAX_CLASSES = 255
MAX_OBJECTS = 254
MAX_ANNOTATIONS = 512
MAX_MASK_BYTES = 16 * 1024 * 1024
DEFAULT_CLASSES = [
    {"id": 0, "name": "Background", "color": "#000000", "role": "background"},
    {"id": 1, "name": "Hair", "color": "#a855f7", "role": "subject"},
    {"id": 2, "name": "Body skin", "color": "#eab308", "role": "subject"},
    {"id": 3, "name": "Face skin", "color": "#84cc16", "role": "subject"},
    {"id": 4, "name": "Clothes", "color": "#14b8a6", "role": "subject"},
    {"id": 5, "name": "Other", "color": "#94a3b8", "role": "context"},
    {"id": 6, "name": "Chair", "color": "#3b82f6", "role": "context"},
    {"id": 7, "name": "Person", "color": "#f472b6", "role": "subject"},
]
ROLES = {"background", "subject", "context"}
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
OBJECT_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")
ANNOTATION_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")
CLASS_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _integer(value):
    return type(value) is int


def _clean_text(value, maximum):
    if not isinstance(value, str):
        raise ValueError("Expected text")
    text = value.strip()
    if not text or len(text) > maximum:
        raise ValueError("Invalid text length")
    return text


def _validate_class(raw):
    if not isinstance(raw, dict):
        raise ValueError("Invalid class definition")
    ident = raw.get("id")
    if not _integer(ident) or not 0 <= ident < MAX_CLASSES:
        raise ValueError("Invalid class id")
    fallback = next((c for c in DEFAULT_CLASSES if c["id"] == ident), None)
    name = _clean_text(raw.get("name", fallback["name"] if fallback else ""), 64)
    color = raw.get("color", fallback["color"] if fallback else "")
    if not isinstance(color, str) or not COLOR_RE.fullmatch(color):
        raise ValueError("Invalid class color")
    role = raw.get("role", fallback["role"] if fallback else "context")
    if ident == 0:
        role = "background"
    elif role not in ("subject", "context"):
        raise ValueError("Invalid class role")
    if ident != 0 and role == "background":
        raise ValueError("Only background may have the background role")
    visible = raw.get("visible", True)
    if not isinstance(visible, bool):
        raise ValueError("Invalid class visibility")
    return {
        "id": ident,
        "name": name,
        "color": color.lower(),
        "role": role,
        "visible": visible,
        "builtin": bool(fallback or raw.get("builtin") is True),
    }


def validate_annotation_state(data, schema_version=None):
    """Validate and return a normalized annotation state dictionary."""
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except json.JSONDecodeError as exc:
            raise ValueError("Invalid annotation JSON") from exc
    if isinstance(data, list):
        data = {"version": 1, "classes": DEFAULT_CLASSES, "annotations": data}
    if not isinstance(data, dict):
        raise ValueError("Annotation state must be an object")

    supplied_version = schema_version
    if supplied_version is not None and isinstance(supplied_version, str):
        try:
            supplied_version = int(supplied_version)
        except ValueError as exc:
            raise ValueError("Unsupported annotation schema version") from exc
    if supplied_version is not None and (
        not _integer(supplied_version) or supplied_version not in (1, 2)
    ):
        raise ValueError("Unsupported annotation schema version")
    version = data.get("version", supplied_version if supplied_version is not None else 1)
    if not _integer(version) or version not in (1, 2):
        raise ValueError("Unsupported annotation schema version")
    if supplied_version is not None and version != supplied_version:
        raise ValueError("Annotation schema version mismatch")

    raw_classes = data.get("classes", DEFAULT_CLASSES)
    if not isinstance(raw_classes, list) or not 1 <= len(raw_classes) <= MAX_CLASSES:
        raise ValueError("Invalid annotation classes")
    classes = []
    class_ids = set()
    names = set()
    for raw in raw_classes:
        cls = _validate_class(raw)
        if cls["id"] in class_ids:
            raise ValueError("Duplicate class id")
        if cls["name"].casefold() in names:
            raise ValueError("Duplicate class name")
        class_ids.add(cls["id"])
        names.add(cls["name"].casefold())
        classes.append(cls)
    if 0 not in class_ids:
        raise ValueError("Background class is required")

    raw_objects = data.get("objects", [])
    if not isinstance(raw_objects, list) or len(raw_objects) > MAX_OBJECTS:
        raise ValueError("Invalid object definitions")
    objects = []
    object_ids = set()
    for raw in raw_objects:
        if not isinstance(raw, dict):
            raise ValueError("Invalid object definition")
        ident = raw.get("id")
        if not isinstance(ident, str) or not OBJECT_ID_RE.fullmatch(ident):
            raise ValueError("Invalid object id")
        if ident in object_ids:
            raise ValueError("Duplicate object id")
        name = _clean_text(raw.get("name", ""), 64)
        class_id = raw.get("classId")
        if class_id is not None:
            if not _integer(class_id) or class_id not in class_ids:
                raise ValueError("Object references an unknown class")
        objects.append({"id": ident, "name": name, "classId": class_id})
        object_ids.add(ident)

    raw_annotations = data.get("annotations", [])
    if not isinstance(raw_annotations, list) or len(raw_annotations) > MAX_ANNOTATIONS:
        raise ValueError("Invalid annotation list")
    annotations = []
    annotation_ids = set()
    for raw in raw_annotations:
        if not isinstance(raw, dict):
            raise ValueError("Invalid annotation")
        ident = raw.get("id")
        if not isinstance(ident, str) or not ANNOTATION_ID_RE.fullmatch(ident):
            raise ValueError("Invalid annotation id")
        if ident in annotation_ids:
            raise ValueError("Duplicate annotation id")
        kind = raw.get("type")
        if kind not in ("polygon", "brush"):
            raise ValueError("Invalid annotation type")
        operation = raw.get("operation")
        if operation not in ("include", "exclude"):
            raise ValueError("Invalid annotation operation")
        class_id = raw.get("classId")
        if not _integer(class_id) or class_id not in class_ids:
            raise ValueError("Annotation references an unknown class")
        if operation == "exclude" and class_id != 0:
            raise ValueError("Exclude operations must use the background class")
        if operation == "include" and class_id == 0:
            raise ValueError("Background annotations must be exclude operations")
        points = raw.get("points")
        minimum, maximum = (3, 256) if kind == "polygon" else (1, 512)
        if not isinstance(points, list) or not minimum <= len(points) <= maximum:
            raise ValueError("Invalid annotation point count")
        clean_points = []
        for point in points:
            if (
                not isinstance(point, (list, tuple))
                or len(point) != 2
                or not all(_number(v) and 0 <= v <= 1 for v in point)
            ):
                raise ValueError("Invalid normalized annotation point")
            clean_points.append([float(point[0]), float(point[1])])
        object_id = raw.get("objectId")
        if object_id is not None:
            if not isinstance(object_id, str) or object_id not in object_ids:
                raise ValueError("Annotation references an unknown object")
        if class_id == 0:
            object_id = None
        annotation = {
            "id": ident,
            "type": kind,
            "operation": operation,
            "classId": class_id,
            "objectId": object_id,
            "points": clean_points,
            "enabled": True,
        }
        if "enabled" in raw:
            if not isinstance(raw["enabled"], bool):
                raise ValueError("Invalid annotation enabled state")
            annotation["enabled"] = raw["enabled"]
        if kind == "brush":
            size = raw.get("size")
            if not _number(size) or not 0.001 <= size <= 0.2:
                raise ValueError("Brush requires a normalized diameter")
            annotation["size"] = float(size)
        annotations.append(annotation)
        annotation_ids.add(ident)

    active_class = data.get("activeClassId", 3)
    if not _integer(active_class) or active_class not in class_ids:
        active_class = 0
    active_object = data.get("activeObjectId")
    if active_object is not None and active_object not in object_ids:
        active_object = None
    return {
        "version": SCHEMA_VERSION,
        "coordinateSystem": "normalized",
        "classes": classes,
        "objects": objects,
        "annotations": annotations,
        "activeClassId": active_class,
        "activeObjectId": active_object,
    }


def subject_class_ids(classes):
    return {c["id"] for c in classes if c["id"] != 0 and c["role"] == "subject"}


def decode_label_png(data, shape, name="mask"):
    """Decode a lossless single-channel PNG label mask and validate dimensions."""
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise ValueError("Missing %s" % name)
    if len(data) > MAX_MASK_BYTES:
        raise ValueError("%s is too large" % name)
    if not bytes(data[:8]) == b"\x89PNG\r\n\x1a\n":
        raise ValueError("%s must be a lossless PNG" % name)
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    if image is None:
        raise ValueError("Invalid %s PNG" % name)
    if image.ndim == 3:
        raise ValueError("%s must be a single-channel label mask" % name)
    if image.dtype != np.uint8:
        raise ValueError("%s must use 8-bit labels" % name)
    if tuple(image.shape) != tuple(shape):
        raise ValueError("%s dimensions do not match the original image" % name)
    return image


def validate_semantic_mask(data, shape, classes):
    labels = decode_label_png(data, shape, "semantic mask")
    allowed = {c["id"] for c in classes}
    found = {int(v) for v in np.unique(labels)}
    if not found.issubset(allowed):
        raise ValueError("Semantic mask contains an undeclared class id")
    return labels


def validate_binary_mask(data, shape, name):
    labels = decode_label_png(data, shape, name)
    values = {int(v) for v in np.unique(labels)}
    if not values.issubset({0, 1, 255}):
        raise ValueError("%s must be binary" % name)
    return (labels > 0).astype(np.uint8) * 255


def validate_instance_mask(data, shape, objects):
    labels = decode_label_png(data, shape, "instance mask")
    allowed = {0, 255} | set(range(1, len(objects) + 1))
    values = {int(v) for v in np.unique(labels)}
    if not values.issubset(allowed):
        raise ValueError("Instance mask contains an undeclared object index")
    return labels


def derive_binary(semantic):
    return (semantic > 0).astype(np.uint8) * 255


def derive_subject(semantic, classes):
    allowed = subject_class_ids(classes)
    if not allowed:
        return np.zeros_like(semantic, dtype=np.uint8)
    keep = np.isin(semantic, list(allowed))
    return keep.astype(np.uint8) * 255


def _point_in_polygon_mask(px, py, points, width, height, shape):
    """Vectorized even-odd test matching the browser engine's pixel centers."""
    inside = np.zeros(shape, dtype=bool)
    count = len(points)
    for index in range(count):
        xi = points[index][0] * width
        yi = points[index][1] * height
        xj = points[index - 1][0] * width
        yj = points[index - 1][1] * height
        denominator = yj - yi
        if denominator == 0:
            denominator = 1e-12
        crossing = (yi > py) != (yj > py)
        if not np.any(crossing):
            continue
        edge_x = ((xj - xi) * (py - yi)) / denominator + xi
        inside ^= crossing & (px < edge_x)
    return inside


def _brush_covered_mask(px, py, points, radius, width, height):
    """Rasterize a round-capped brush polyline at pixel centers."""
    pixels = np.array(
        [[point[0] * width, point[1] * height] for point in points],
        dtype=np.float64,
    )
    if pixels.shape[0] == 1:
        return np.hypot(px - pixels[0, 0], py - pixels[0, 1]) <= radius
    covered = np.zeros(px.shape, dtype=bool)
    for index in range(1, pixels.shape[0]):
        ax, ay = pixels[index - 1]
        bx, by = pixels[index]
        dx = bx - ax
        dy = by - ay
        length_squared = dx * dx + dy * dy
        if length_squared == 0:
            distance = np.hypot(px - ax, py - ay)
        else:
            t = np.clip(((px - ax) * dx + (py - ay) * dy) / length_squared, 0, 1)
            distance = np.hypot(px - (ax + t * dx), py - (ay + t * dy))
        covered |= distance <= radius
    return covered


def compose_masks(state, shape, base_labels=None):
    """Compose final masks from base labels then ordered annotations.

    Mirrors the browser engine's deterministic normalized rasterization so
    the server can reject masks that disagree with the submitted state.
    """
    height, width = int(shape[0]), int(shape[1])
    if height < 1 or width < 1 or height * width > 20_000_000:
        raise ValueError("Invalid mask dimensions")
    if base_labels is None:
        labels = np.zeros((height, width), np.uint8)
    else:
        if tuple(base_labels.shape) != (height, width):
            raise ValueError("Invalid base mask dimensions")
        labels = np.array(base_labels, dtype=np.uint8, copy=True)
    instance = np.where(labels != 0, 255, 0).astype(np.uint8)
    object_index = {
        obj["id"]: index + 1
        for index, obj in enumerate(state.get("objects", []))
        if index < MAX_OBJECTS
    }
    class_ids = {cls["id"] for cls in state.get("classes", [])}
    minimum = min(width, height)
    for annotation in state.get("annotations", []):
        points = annotation.get("points") or []
        if not annotation.get("enabled", True) or not points:
            continue
        if annotation.get("operation") == "include" and annotation.get("classId") not in class_ids:
            continue
        label = (
            0
            if annotation.get("operation") == "exclude" or annotation.get("classId") == 0
            else int(annotation["classId"])
        )
        instance_value = (
            0
            if label == 0
            else int(object_index.get(annotation.get("objectId"), 255))
        )
        xs = [point[0] for point in points]
        ys = [point[1] for point in points]
        pad = (annotation.get("size") or 0.02) / 2 if annotation["type"] == "brush" else 0
        min_x = max(0.0, min(xs) - pad)
        min_y = max(0.0, min(ys) - pad)
        max_x = min(1.0, max(xs) + pad)
        max_y = min(1.0, max(ys) + pad)
        x0 = max(0, math.floor(min_x * width) - 1)
        y0 = max(0, math.floor(min_y * height) - 1)
        x1 = min(width, math.ceil(max_x * width) + 1)
        y1 = min(height, math.ceil(max_y * height) + 1)
        if x1 <= x0 or y1 <= y0:
            continue
        px = (np.arange(x0, x1, dtype=np.float64) + 0.5)[None, :]
        py = (np.arange(y0, y1, dtype=np.float64) + 0.5)[:, None]
        if annotation["type"] == "polygon":
            covered = _point_in_polygon_mask(
                px, py, points, width, height, (y1 - y0, x1 - x0)
            )
        else:
            radius = ((annotation.get("size") or 0.02) * minimum) / 2
            covered = _brush_covered_mask(
                px, py, points, radius, width, height
            )
        region_labels = labels[y0:y1, x0:x1]
        region_instances = instance[y0:y1, x0:x1]
        region_labels[covered] = label
        region_instances[covered] = instance_value
    return {
        "labels": labels,
        "binary": derive_binary(labels),
        "subject": derive_subject(labels, state.get("classes", [])),
        "instances": instance,
    }


def validate_final_masks(
    shape,
    state,
    final_semantic_mask,
    binary_mask=None,
    subject_mask=None,
    instance_mask=None,
    base_semantic_mask=None,
):
    """Validate all final masks and enforce class-role/subject-mask consistency."""
    semantic = validate_semantic_mask(final_semantic_mask, shape, state["classes"])
    binary = derive_binary(semantic)
    subject = derive_subject(semantic, state["classes"])
    if binary_mask is not None:
        supplied = validate_binary_mask(binary_mask, shape, "binary mask")
        if not np.array_equal(supplied, binary):
            raise ValueError("Binary mask disagrees with the semantic mask")
    if subject_mask is not None:
        supplied = validate_binary_mask(subject_mask, shape, "subject mask")
        if not np.array_equal(supplied, subject):
            raise ValueError("Subject mask disagrees with subject class roles")
    instances = None
    if instance_mask is not None:
        instances = validate_instance_mask(instance_mask, shape, state["objects"])
        background = semantic == 0
        if np.any(instances[background] != 0):
            raise ValueError("Background pixels must have instance id 0")
        if np.any((semantic != 0) & (instances == 0)):
            raise ValueError("Foreground pixels need an instance label or 255")
    base = None
    if base_semantic_mask is not None:
        base = validate_semantic_mask(base_semantic_mask, shape, state["classes"])
        expected = compose_masks(state, shape, base)
        if not np.array_equal(semantic, expected["labels"]):
            raise ValueError(
                "Final semantic mask disagrees with the annotation state"
            )
        if instances is not None and not np.array_equal(
            instances, expected["instances"]
        ):
            raise ValueError(
                "Instance mask disagrees with the annotation state"
            )
    return {
        "semantic": semantic,
        "binary": binary,
        "subject": subject,
        "instances": instances,
        "base": base,
    }


def state_json(state):
    return json.dumps(state, indent=2)
