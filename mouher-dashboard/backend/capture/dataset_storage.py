"""Versioned capture storage; legacy sessions remain readable until migrated."""

import json
import os
import re
import shutil
import tempfile
from pathlib import Path

STEP = re.compile(r"(middle|upper|lower)_photo_(\d{3})")
LAYERS = ("semantic", "ignore", "trimap", "alpha")
ARTIFACT_FIELDS = {
    "foreground": "masks/foreground/{id}.png",
    "binaryMask": "masks/all-foreground/{id}.png",
    "subjectMask": "masks/subject/{id}.png",
    "semanticMask": "masks/semantic/{id}.png",
    "instanceMask": "masks/instance/{id}.png",
    "baseMask": "masks/base/{id}.png",
    "annotations": "annotations/{id}.json",
    "classes": "classes/{id}.json",
    "objects": "objects/{id}.json",
    "source": "images/source/{id}.jpg",
    "light": "light/{id}.json",
}


def frame_id(step):
    m = STEP.fullmatch(step)
    if not m:
        raise ValueError("Invalid photo step")
    # Stable IDs even if a frame is recaptured or recorded out of order.
    return f"{1+1000*('middle','upper','lower').index(m[1])+int(m[2]):04d}"


def record_path(root, step):
    return root / (
        "setup/" + step + ".json"
        if step in ("calibration", "environment")
        else "metadata/" + frame_id(step) + ".json"
    )


def records(root):
    paths = list(root.glob("*_photo_*.json")) + list(root.glob("metadata/*.json"))
    rows = {}
    for p in paths:
        row = json.loads(p.read_text())
        rows[row["step"]] = row
    for step in ("calibration", "environment"):
        p = record_path(root, step)
        if not p.exists():
            p = root / (step + ".json")
        if p.exists():
            rows[step] = json.loads(p.read_text())
    # Filesystem iteration order is unspecified. Keep setup first, then
    # stable capture order (middle, upper, lower; ascending angle index).
    def order(row):
        step = row["step"]
        if step in ("calibration", "environment"):
            return (0, ("calibration", "environment").index(step), step)
        match = STEP.fullmatch(step)
        if match:
            return (1, int(frame_id(step)), step)
        return (2, 0, step)

    return sorted(rows.values(), key=order)


def paths_for(row):
    row = dict(row)
    i = frame_id(row["step"])
    row.update(
        frameId=i, file="images/" + i + ".jpg", mask="masks/binary/" + i + ".png"
    )
    row["maskLayers"] = {
        k: "masks/" + k + "/" + i + ".png"
        for k in row.get("maskLayers", {})
        if k in LAYERS
    }
    for key, template in ARTIFACT_FIELDS.items():
        if row.get(key):
            row[key] = template.format(id=i)
    return row


def record_files(row):
    """All relative media/metadata files owned by a frame record."""
    paths = []
    for key in ("file", "mask", *ARTIFACT_FIELDS):
        value = row.get(key)
        if isinstance(value, str) and value and value not in paths:
            paths.append(value)
    for value in (row.get("maskLayers") or {}).values():
        if isinstance(value, str) and value and value not in paths:
            paths.append(value)
    return paths


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def write_record(root, row):
    if row.get("kind") == "photo":
        atomic_write(
            root / ("quality/" + frame_id(row["step"]) + ".json"),
            json.dumps(row["quality"], indent=2).encode(),
        )
    atomic_write(record_path(root, row["step"]), json.dumps(row, indent=2).encode())


def copy(source, dest):
    atomic_write(dest, source.read_bytes())


def migrate(root):
    """Copy first, verify, then archive legacy files; never delete originals."""
    if not root.exists():
        return
    legacy = list(root.glob("*_photo_*.json"))
    for p in legacy:
        old = json.loads(p.read_text())
        new = paths_for(old)
        pairs = [(old["file"], new["file"]), (old["mask"], new["mask"])]
        pairs.extend((old["maskLayers"][k], v) for k, v in new["maskLayers"].items())
        pairs.extend(
            (old[k], new[k])
            for k in ARTIFACT_FIELDS
            if old.get(k) and new.get(k)
        )
        for src, dst in pairs:
            s = root / src
            d = root / dst
            if s.exists():
                if d.exists() and d.read_bytes() != s.read_bytes():
                    raise ValueError("Migration conflict: " + dst)
                if not d.exists():
                    copy(s, d)
            elif not d.exists():
                raise ValueError("Missing legacy file: " + src)
        write_record(root, new)
        archive = root / "history" / "legacy-layout"
        for src, dst in pairs:
            s = root / src
            if s.exists():
                copy(s, archive / src)
        copy(p, archive / p.name)
        for src, dst in pairs:
            (root / src).unlink(missing_ok=True)
        p.unlink()
    for step in ("calibration", "environment"):
        p = root / (step + ".json")
        if p.exists():
            copy(p, record_path(root, step))
            copy(p, root / "history" / "legacy-layout" / p.name)
            p.unlink()
    if legacy:
        manifest = root / "manifest.json"
        if manifest.exists():
            data = json.loads(manifest.read_text())
            data["steps"] = records(root)
            data["storageVersion"] = 2
            atomic_write(manifest, json.dumps(data, indent=2).encode())


def summary(root):
    rows = records(root)
    photos = [r for r in rows if r.get("kind") == "photo"]
    missing = [
        p
        for r in photos
        for p in record_files(r)
        if not (root / p).is_file()
    ]
    return dict(
        session=root.name,
        accepted=len(photos),
        warnings=sum(bool(r.get("quality", {}).get("warnings")) for r in photos),
        missing=missing,
        bytes=sum(
            p.stat().st_size
            for p in root.rglob("*")
            if p.is_file() and not p.is_symlink()
        ),
        modified=root.stat().st_mtime,
    )
