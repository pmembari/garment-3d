"""Masked COLMAP reconstruction and fail-closed geometry/training gate."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .core import Workspace, atomic_json, fingerprint, read_json
from .preprocess import run_command


def _parse_colmap_text(path: Path):
    # COLMAP images.txt: two lines per registered image, excluding comment lines.
    rows = [line.strip() for line in path.read_text().splitlines()
            if line.strip() and not line.startswith("#")]
    if len(rows) % 2:
        raise RuntimeError(f"Unexpected COLMAP images.txt structure: {path}")
    return [rows[x].split()[9] for x in range(0, len(rows), 2)]


def _model_stats(model_dir: Path, expected: int) -> dict:
    images_txt = model_dir / "images.txt"
    points_txt = model_dir / "points3D.txt"
    registered = _parse_colmap_text(images_txt)
    errors = []
    for line in points_txt.read_text().splitlines():
        if line.startswith("#") or not line.strip():
            continue
        chunks = line.split()
        if len(chunks) >= 8:
            errors.append(float(chunks[7]))
    if expected < 1:
        raise ValueError("No expected images")
    return {
        "expected": expected,
        "registered": len(registered),
        "registered_fraction": len(registered) / expected,
        "registered_images": registered,
        "point_count": len(errors),
        "mean_point_reprojection_error_px": sum(errors) / len(errors) if errors else None,
        "note": "Camera orbit, human rigidity, and clothing accuracy require visual review."
    }


def reconstruct(workspace: Workspace, minimum_fraction: float = 0.9,
                max_reprojection_px: float = 2.0) -> dict:
    w = workspace
    selected = read_json(w.root / "04_selection" / "selected.json", {})
    names = selected.get("selected", [])
    if not names or not selected.get("key"):
        raise RuntimeError("Run selection/export first")
    key = fingerprint(selected["key"], minimum_fraction, max_reprojection_px, "colmap-v3")
    directory = w.root / "06_geometry"
    report_file = directory / "validation.json"
    sparse = directory / "sparse" / "0"

    def verify():
        report = read_json(report_file, {})
        return (report.get("key") == key and
                (sparse / "cameras.bin").is_file() and
                (sparse / "images.bin").is_file() and
                (sparse / "points3D.bin").is_file())

    if not w.decision("geometry", key, verify):
        return read_json(report_file)
    if not shutil.which("colmap"):
        raise RuntimeError("COLMAP is not installed")
    export = w.root / "05_export"
    for name in names:
        if not (export / "input" / name).is_file() or not (export / "masks" / (name + ".png")).is_file():
            raise RuntimeError(f"Missing COLMAP image/mask: {name}")
    # Operate on isolated dataset; legacy stale images and masks cannot bleed into a run.
    with tempfile.TemporaryDirectory(prefix="mouher-colmap-") as tmp:
        base = Path(tmp)
        images = base / "images"
        masks = base / "masks"
        images.mkdir()
        masks.mkdir()
        for name in names:
            shutil.copyfile(export / "input" / name, images / name)
            shutil.copyfile(export / "masks" / (name + ".png"), masks / (name + ".png"))
        db = base / "database.db"
        sparse_output = base / "sparse"
        sparse_output.mkdir()
        run_command(["colmap", "feature_extractor", "--database_path", db,
                     "--image_path", images, "--ImageReader.mask_path", masks,
                     "--ImageReader.single_camera", "1",
                     "--SiftExtraction.use_gpu", "0"])
        run_command(["colmap", "exhaustive_matcher", "--database_path", db,
                     "--SiftMatching.use_gpu", "0"])
        run_command(["colmap", "mapper", "--database_path", db,
                     "--image_path", images, "--output_path", sparse_output])
        candidates = sorted((p for p in sparse_output.iterdir() if p.is_dir()),
                            key=lambda p: int(p.name) if p.name.isdigit() else 99999)
        if not candidates:
            raise RuntimeError("COLMAP mapper produced no sparse model")
        stats = []
        for candidate in candidates:
            converted = base / "txt" / candidate.name
            converted.mkdir(parents=True, exist_ok=True)
            run_command(["colmap", "model_converter", "--input_path", candidate,
                         "--output_path", converted, "--output_type", "TXT"])
            stat = _model_stats(converted, len(names))
            stats.append((stat["registered"], candidate, stat, converted))
        _, best, result, text_model = max(stats, key=lambda x: x[0])
        if not (best / "images.bin").is_file():
            raise RuntimeError("COLMAP binary model missing")
        sparse.mkdir(parents=True, exist_ok=True)
        for file in ("cameras.bin", "images.bin", "points3D.bin"):
            # Copy outputs after successful computation; geometry marker saved last.
            shutil.copy2(best / file, sparse / file)
        for file in ("cameras.txt", "images.txt", "points3D.txt"):
            shutil.copy2(text_model / file, sparse / file)
    mean = result["mean_point_reprojection_error_px"]
    result["passes_numeric_gate"] = bool(
        result["registered_fraction"] >= minimum_fraction
        and result["point_count"] > 0
        and mean is not None
        and mean <= max_reprojection_px
    )
    result["key"] = key
    result["thresholds"] = {
        "minimum_registered_fraction": minimum_fraction,
        "maximum_mean_reprojection_px": max_reprojection_px
    }
    atomic_json(report_file, result)
    w.mark("geometry", key, registered=result["registered"],
           points=result["point_count"])
    return result


def require_approved_geometry(workspace: Workspace) -> dict:
    report = read_json(workspace.root / "06_geometry" / "validation.json", {})
    approval = read_json(workspace.root / "06_geometry" / "approval.json", {})
    if not report.get("passes_numeric_gate"):
        raise RuntimeError("Geometry numeric gate failed; do not train")
    if approval.get("geometry_key") != report.get("key") or approval.get("approved") is not True:
        raise RuntimeError(
            "Inspect real COLMAP images and sparse point cloud, then create "
            "06_geometry/approval.json with approved=true and geometry_key matching validation.json."
        )
    return report


def train_splatfacto(workspace: Workspace, max_iterations: int = 7000):
    """Actual Nerfstudio training, opt-in. No fake geometry or fallback optimization."""
    w = workspace
    geometry = require_approved_geometry(w)
    ns_train = shutil.which("ns-train")
    if ns_train is None:
        raise RuntimeError("Nerfstudio is not installed. Use the optional training setup cell.")
    # COLMAP images in 05_export/input and sparse models in 06_geometry/sparse/0
    # are not a complete nerfstudio dataset. Copy validated inputs into a clean dataset.
    with tempfile.TemporaryDirectory(prefix="mouher-ns-") as tmp:
        dataset = Path(tmp)
        shutil.copytree(w.root / "05_export" / "input", dataset / "images")
        shutil.copytree(w.root / "06_geometry" / "sparse", dataset / "sparse")
        output = w.root / "07_training"
        output.mkdir(parents=True, exist_ok=True)
        # Nerfstudio's COLMAP dataparser expects a compatible sparse/0 and image layout.
        run_command([
            ns_train, "splatfacto", "--max-num-iterations", str(max_iterations),
            "--output-dir", str(output), "--viewer.quit-on-train-completion", "True",
            "colmap", "--data", str(dataset), "--colmap-path", "sparse/0"
        ])
    return output
