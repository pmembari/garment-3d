"""Conservative non-destructive 3DGS cleanup and measurable export QA.

This is *not* photorealistic quality evaluation. Original splat.ply is retained.
"""
from __future__ import annotations

import argparse
import os
import tempfile
from pathlib import Path

from .core import atomic_json


def review_ply(original: Path, cleaned: Path, report_path: Path):
    import numpy as np
    from plyfile import PlyData, PlyElement
    from scipy.spatial import cKDTree

    original = Path(original)
    if not original.is_file():
        raise FileNotFoundError(original)
    source = PlyData.read(str(original))
    vertex = source["vertex"].data
    for field in ("x", "y", "z", "opacity"):
        if field not in vertex.dtype.names:
            raise RuntimeError(f"Gaussian PLY missing {field}: {original}")
    xyz = np.stack([vertex[a] for a in ("x", "y", "z")], axis=-1).astype(np.float32)
    raw_opacity = np.asarray(vertex["opacity"], dtype=np.float32)
    opacity = 1.0 / (1.0 + np.exp(-np.clip(raw_opacity, -30, 30)))
    valid = np.isfinite(xyz).all(axis=1) & np.isfinite(opacity)
    if int(valid.sum()) < 50:
        raise RuntimeError("Too few finite Gaussians for safe cleanup")
    reference = xyz[valid]
    # Distance to eighth-nearest real splat detects *isolated* floating splats,
    # without imposing an arbitrary sphere that could erase hands or clothing.
    tree = cKDTree(reference)
    d, _ = tree.query(reference, k=min(8, len(reference)), workers=2)
    kth = d[:, -1] if getattr(d, "ndim", 0) > 1 else d
    typical = float(np.median(kth))
    isolated = kth > max(typical * 12.0, 1e-4)
    retained = valid.copy()
    retained[np.where(valid)[0]] &= ~isolated
    # Guard against aggressive geometric pruning: require manual review if
    # the proposed filter would affect more than 2% of the model.
    removed = len(vertex) - int(retained.sum())
    removal_fraction = removed / max(len(vertex), 1)
    if removal_fraction > 0.02:
        retained = valid.copy()
        removed = len(vertex) - int(retained.sum())
        conservative = True
    else:
        conservative = False
    cleaned.parent.mkdir(parents=True, exist_ok=True)
    elements = [PlyElement.describe(vertex[retained], "vertex")]
    elements.extend(el for el in source.elements if el.name != "vertex")
    with tempfile.NamedTemporaryFile(dir=cleaned.parent, suffix=".ply", delete=False) as pending:
        tmp = Path(pending.name)
    try:
        PlyData(elements, text=False, comments=list(source.comments)).write(str(tmp))
        os.replace(tmp, cleaned)
    finally:
        if tmp.exists():
            tmp.unlink()
    report = {
        "original": str(original), "cleaned": str(cleaned),
        "gaussians_input": int(len(vertex)),
        "gaussians_output": int(retained.sum()),
        "removed": int(removed), "removed_percent": round(100 * removed/max(len(vertex), 1), 3),
        "opacity_median": round(float(np.median(opacity[valid])), 4),
        "nn8_median_world_units": round(typical, 6),
        "fallback_nonfinite_only": conservative,
        "warning": "Heuristic isolated-splat cleanup; not a visual/face-accuracy guarantee."
    }
    atomic_json(report_path, report)
    print(f"V3 PLY QA: {report['gaussians_output']}/{report['gaussians_input']} kept; "
          f"{report['removed_percent']}% removed, original preserved", flush=True)
    return report


def main():
    parser = argparse.ArgumentParser(description="Review/export isolated V3 Gaussian PLY")
    parser.add_argument("--root", type=Path, default=Path("/content/drive/MyDrive/3Ds"))
    parser.add_argument("--product", default="mouher-shirt-001-test-v3")
    args = parser.parse_args()
    base = args.root / args.product
    candidates = sorted((base / "09_web_export").rglob("splat.ply"), key=lambda p: p.stat().st_mtime)
    if not candidates:
        raise FileNotFoundError("No trained V3 Gaussian export found")
    original = candidates[-1]
    review_ply(original, original.with_name("splat_clean.ply"),
               base / "08_evaluation" / (original.parent.name + "_ply_qa.json"))


if __name__ == "__main__":
    main()
