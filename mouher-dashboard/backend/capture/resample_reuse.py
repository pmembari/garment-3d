"""Copy exact matching saved frames into a new sampling session, never modify parent."""
import copy
from pathlib import Path
from backend.capture.dataset_storage import records, record_files, paths_for, atomic_write, write_record

def reuse_records(source, destination, old, new):
    old_frames = {f["step"]: f for f in old["frames"]}
    new_frames = {f["sourceIndex"]: f for f in new["frames"]}
    candidates = []
    for row in records(source):
        frame = old_frames.get(row.get("step"))
        if not frame or row.get("kind") != "photo":
            continue
        target = new_frames.get(frame["sourceIndex"])
        if not target:
            continue
        # Compare actual sampled images, not merely nominal timestamps.
        before = source / "video/frames" / (frame["step"] + ".jpg")
        after = destination / "video/frames" / (target["step"] + ".jpg")
        if not before.is_file() or before.read_bytes() != after.read_bytes():
            continue
        temporal = row.get("temporal") or {}
        # Reuse manual and independent masks only. Derived masks need their original references.
        if temporal.get("stale") or (not temporal.get("keyframe") and (temporal.get("parent") or temporal.get("references"))):
            continue
        updated = copy.deepcopy(row)
        updated["step"] = target["step"]
        updated = paths_for(updated)
        pairs = list(zip(record_files(row), record_files(updated)))
        if len(record_files(row)) != len(record_files(updated)):
            continue
        if any(not (source / src).is_file() for src, dst in pairs):
            continue
        if any(not (source / src).resolve().is_relative_to(source.resolve()) for src, dst in pairs):
            continue
        candidates.append((updated, pairs))
    for updated, pairs in candidates:
        for src, dst in pairs:
            atomic_write(destination / dst, (source / src).read_bytes())
        write_record(destination, updated)
    return len(candidates)
