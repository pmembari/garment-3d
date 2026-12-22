"""Train static Gaussian splats from uploaded selected JPEGs."""
import argparse
import os
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mouher3d import raw_gaussian as raw
from mouher3d.core import atomic_json, file_sha256, fingerprint


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=10000)
    args = parser.parse_args()
    if not 1 <= args.iterations <= 100000:
        parser.error("iterations must be 1..100000")
    source = Path(os.environ["MOUHER_DATA"])
    if (source / "01_frames").is_dir():
        source = source / "01_frames"
    images = sorted(p for p in source.glob("*.jpg") if p.is_file() and p.stat().st_size > 100)
    if len(images) < 3:
        raise RuntimeError("Choose a folder containing at least three JPEG frames")
    root = Path(os.environ["MOUHER_OUTPUT"])
    product = "gaussian_training"
    dst = root / product
    dst.mkdir(parents=True, exist_ok=False)
    frames = dst / "01_frames"
    frames.mkdir()
    names = [p.name for p in images]
    hashes = {p.name: file_sha256(p) for p in images}
    for p in images:
        shutil.copy2(p, frames / p.name)
    atomic_json(dst / "checkpoints/mouher3d/raw_frames.json", {
        "schema": raw.SCHEMA, "key": fingerprint(hashes, raw.SCHEMA),
        "names": names, "source": "selected JPEGs", "sha256": hashes})
    print(f"SELECTED FRAMES: {len(names)}", flush=True)
    report = raw.geometry(root, product, names)
    registered = raw.dataset(root, product, report)
    raw.train(root, product, registered, args.iterations, 2, 15)
    if not any(p.stat().st_size > 0 for p in (dst / "09_web_export").rglob("*.ply")):
        raise RuntimeError("No nonempty Gaussian PLY exported")
    print("GAUSSIAN TRAINING COMPLETE", flush=True)


if __name__ == "__main__":
    main()
