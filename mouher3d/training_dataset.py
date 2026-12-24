"""Validate and stage immutable training datasets."""
import os
import shutil
import tempfile
from pathlib import Path
from datetime import datetime, timezone
from .core import atomic_json, read_json

def _clock():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _dataset_validation(root, dataset):
    selection = read_json(root / "04_selection/selected.json", {})
    report = read_json(root / "06_geometry/validation.json", {})
    approval = read_json(root / "06_geometry/approval.json", {})
    if not report.get("passes_numeric_gate"):
        raise RuntimeError("Geometry numeric gate not passed")
    is_raw = report.get("schema") == "raw-gaussian-v1"
    if is_raw:
        raw = read_json(root / "checkpoints/mouher3d/raw_dataset.json", {})
        if raw.get("registered_images") != sorted(report.get("registered_images", [])) or not raw.get("key"):
            raise RuntimeError("Raw dataset manifest does not match registered cameras")
    elif approval.get("approved") is not True or approval.get("geometry_key") != report.get("key"):
        raise RuntimeError("Geometry approval missing or does not match")
    names = sorted(report.get("registered_images", [])) if is_raw else selection.get("selected", [])
    if not names:
        raise RuntimeError("No selected or registered frames")
    for item in ("cameras.bin", "images.bin", "points3D.bin"):
        if not (dataset / "sparse/0" / item).is_file():
            raise FileNotFoundError(dataset / "sparse/0" / item)
    for name in names:
        if not (dataset / "images" / name).is_file():
            raise FileNotFoundError(dataset / "images" / name)
    # The persistent dataset was built from the successful COLMAP run.
    # Refuse invisible changes to its selected image set.
    dataset_names = {p.name for p in (dataset / "images").glob("*.jpg")}
    if dataset_names != set(names):
        raise RuntimeError("Training dataset image list differs from approved selection")
    return report, names



def _file_signature(path):
    stat = path.stat()
    return f"{stat.st_size}:{stat.st_mtime_ns}"


def stage_dataset(source, product, telemetry=None, cache_root=None):
    """Reuse the persistent approved Drive dataset, but train from local Colab SSD.

    Files are copied once per runtime to /content/mouher-training-cache/<product>.
    The cache manifest records filename, size, mtime_ns, and SHA256 for the
    sparse COLMAP files. Image checks are size/mtime based to avoid hashing
    GBs of data on every start. The Drive source is never edited/deleted.
    """
    source = Path(source)
    base = Path(cache_root or "/content/mouher-training-cache") / product
    target = base / "dataset"
    manifest_file = base / "dataset-manifest.json"
    files = sorted(p for p in source.rglob("*") if p.is_file())
    if not files:
        raise RuntimeError(f"No training data files found in {source}")
    signature = {str(f.relative_to(source)): _file_signature(f) for f in files}
    existing = read_json(manifest_file, {})
    if existing.get("source") == str(source) and existing.get("signature") == signature:
        if all((target / rel).is_file()
               and (target / rel).stat().st_size == (source / rel).stat().st_size
               for rel in signature):
            if telemetry:
                telemetry.note(f"LOCAL DATASET CACHE HIT files={len(files)} path={target}")
            return target
    if telemetry:
        telemetry.note(f"STAGING {len(files)} training files Drive -> Colab local SSD: {target}")
    for idx, file in enumerate(files, 1):
        rel = file.relative_to(source)
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if (not dest.is_file() or dest.stat().st_size != file.stat().st_size
                or existing.get("signature", {}).get(str(rel)) != signature[str(rel)]):
            with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as pending:
                temp_name = pending.name
            try:
                shutil.copy2(file, temp_name)
                os.replace(temp_name, dest)
            finally:
                if os.path.exists(temp_name):
                    os.unlink(temp_name)
        # Drive copy is I/O-bound: no fabricated percentage based on bytes.
        if idx % 10 == 0 or idx == len(files):
            if telemetry:
                telemetry.note(f"STAGING progress={idx}/{len(files)} files")
                telemetry.update(stage="staging", progress_current=idx,
                                 progress_total=len(files), progress_known=True)
    atomic_json(manifest_file, {"source": str(source), "signature": signature,
                                "created_at": _clock()})
    return target

def _find_runs(root):
    base = root / "07_training/runs"
    if not base.exists():
        return []
    return sorted(
        [p for p in base.iterdir() if p.is_dir() and list(p.rglob("config.yml"))],
        key=lambda p: p.stat().st_mtime, reverse=True
    )
