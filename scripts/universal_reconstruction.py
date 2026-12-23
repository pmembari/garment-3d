"""Subject-independent hybrid dataset staging and masked sparse reconstruction.

Run with Python 3, ffmpeg, COLMAP and Pillow installed. No human priors.
"""
import argparse
import json
import shutil
import subprocess
from pathlib import Path


def run(*args):
    subprocess.run([str(x) for x in args], check=True)


def prepare(manifest, output, fps):
    from PIL import Image
    manifest = Path(manifest).resolve()
    data = json.loads(manifest.read_text())
    if data.get("captureMethod") not in ("orbit", "turntable") or data.get("staticGroup") != "static_subject":
        raise ValueError("Expected Universal Capture manifest")
    if data.get("missingRequired"):
        raise ValueError("Finish required capture steps before preparing")
    if not 0 < fps <= 10:
        raise ValueError("FPS must be between 0 and 10")
    output = Path(output)
    if output.exists():
        raise FileExistsError("Choose a new output directory")
    sources = []
    for row in data["steps"]:
        if row.get("state") != "accepted" or row.get("group") != "static_subject":
            continue
        name = row["file"]
        if not isinstance(name, str) or Path(name).name != name or name in (".", ".."):
            raise ValueError("Invalid source filename")
        src = manifest.parent / name
        if not src.is_file():
            raise FileNotFoundError(src)
        sources.append((row, src))
    if not sources:
        raise ValueError("No accepted media")
    output.mkdir(parents=True)
    images = output / "images"
    images.mkdir()
    (output / "masks").mkdir()
    provenance = []
    for i, (row, src) in enumerate(sources):
        prefix = f"{i:04d}"
        if row["kind"] == "photo":
            dst = images / (prefix + ".jpg")
            with Image.open(src) as im:
                im.convert("RGB").save(dst, quality=96)
            frames = [dst]
        elif row["kind"] == "video":
            run("ffmpeg", "-nostdin", "-v", "error", "-i", src, "-vf", f"fps={fps}", "-q:v", "2", images / (prefix + "_%05d.jpg"))
            frames = sorted(images.glob(prefix + "_*.jpg"))
        else:
            raise ValueError("Unknown media kind")
        if not frames:
            raise ValueError(f"No frames from {src}")
        provenance.extend(dict(image=p.name, source=src.name, step=row["step"],
                               target_angle=row.get("targetAngle"), elevation=row.get("elevation"),
                               measured_pose=None) for p in frames)
    if len(provenance) < 3:
        raise ValueError("At least three images required")
    report = dict(schema="mouher-universal-1", method=data["captureMethod"],
                  mask_required=data["captureMethod"] == "turntable",
                  images=provenance, warning="Target angles are not measured camera poses.")
    (output / "dataset.json").write_text(json.dumps(report, indent=2))
    print(f"Prepared {len(provenance)} frames. Supply foreground masks for turntable scans.")


def reconstruct(dataset):
    from PIL import Image
    dataset = Path(dataset)
    report = json.loads((dataset / "dataset.json").read_text())
    images = dataset / "images"
    masks = dataset / "masks"
    names = [r["image"] for r in report["images"]]
    use_masks = report["mask_required"] or any(masks.iterdir())
    if use_masks:
        for name in names:
            mask = masks / (name + ".png")
            if not mask.is_file():
                raise ValueError(f"Missing foreground mask: {mask}")
            with Image.open(images / name) as im, Image.open(mask) as m:
                if im.size != m.size:
                    raise ValueError(f"Mask size mismatch: {name}")
                extrema = m.convert("L").getextrema()
                if extrema[0] >= 128 or extrema[1] < 128:
                    raise ValueError(f"Mask must include foreground and background: {name}")
    db = dataset / "database.db"
    sparse = dataset / "sparse"
    if db.exists() or sparse.exists():
        raise FileExistsError("Existing reconstruction; use a new dataset directory")
    if not shutil.which("colmap"):
        raise RuntimeError("Install COLMAP first")
    sparse.mkdir()
    cmd = ["colmap", "feature_extractor", "--database_path", db, "--image_path", images,
           "--SiftExtraction.use_gpu", "0"]
    if use_masks:
        cmd += ["--ImageReader.mask_path", masks]
    run(*cmd)
    run("colmap", "exhaustive_matcher", "--database_path", db, "--SiftMatching.use_gpu", "0")
    run("colmap", "mapper", "--database_path", db, "--image_path", images, "--output_path", sparse)
    models = [p for p in sparse.iterdir() if (p / "images.bin").is_file() and (p / "points3D.bin").is_file()]
    if not models:
        raise RuntimeError("No sparse model recovered")
    print("Sparse models:", *models, "\nReview registration and geometry before dense reconstruction.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("manifest")
    p.add_argument("output")
    p.add_argument("--fps", type=float, default=2)
    p = sub.add_parser("reconstruct")
    p.add_argument("dataset")
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args.manifest, args.output, args.fps)
    else:
        reconstruct(args.dataset)


if __name__ == "__main__":
    main()
