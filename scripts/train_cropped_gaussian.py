"""Train from a Mouher Gaussian export, using its masks and shared crop."""
import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mouher3d import raw_gaussian as raw
from mouher3d.core import atomic_json, file_sha256, fingerprint


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--product", default="cropped_gaussian")
    parser.add_argument("--iterations", type=int, default=10000)
    parser.add_argument("--prepare-only", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.iterations <= 100000:
        parser.error("iterations must be 1..100000")
    product = raw._safe(args.product)
    source = args.source.resolve()
    manifest = json.loads((source / "manifest.json").read_text())
    if manifest.get("schema") != "mouher-gaussian-crop-v1":
        raise ValueError("Select the gaussian export directory")
    frames = manifest["frames"]
    names = sorted(f["image"] for f in frames)
    if len(names) < 3 or len(set(names)) != len(names):
        raise ValueError("At least three unique images required")
    import cv2
    size = (manifest["cropRect"]["height"], manifest["cropRect"]["width"])
    hashes = {}
    for name in names:
        if Path(name).name != name or not name.endswith(".jpg"):
            raise ValueError("Invalid image name")
        image = source / "images" / name
        mask = source / "masks" / (Path(name).stem + ".png")
        a = cv2.imread(str(image))
        b = cv2.imread(str(mask), cv2.IMREAD_GRAYSCALE)
        if a is None or b is None or a.shape[:2] != size or b.shape != size or not b.any():
            raise ValueError("Invalid cropped image or mask: " + name)
        hashes[name] = [file_sha256(image), file_sha256(mask)]
    root = args.output.resolve()
    dst = root / product
    dst.mkdir(parents=True, exist_ok=False)
    images = dst / "01_frames"
    masks = dst / "colmap_masks"
    images.mkdir()
    masks.mkdir()
    for name in names:
        shutil.copy2(source / "images" / name, images / name)
        # COLMAP expects image.jpg.png; Nerfstudio expects image.png.
        shutil.copy2(source / "masks" / (Path(name).stem + ".png"), masks / (name + ".png"))
    atomic_json(dst / "checkpoints/mouher3d/raw_frames.json",
                {"schema": raw.SCHEMA, "key": fingerprint(hashes, manifest), "names": names, "source": str(source)})
    report = raw.geometry(root, product, names, mask_dir=masks)
    registered = raw.dataset(root, product, report)
    dataset = dst / "07_training/dataset"
    (dataset / "masks").mkdir()
    for name in registered:
        shutil.copy2(source / "masks" / (Path(name).stem + ".png"), dataset / "masks" / (Path(name).stem + ".png"))
    atomic_json(dst / "07_training/v3_manifest.json",
                {"selected": registered, "cropped_poses": True, "source": str(source)})
    print("CROPPED GAUSSIAN DATASET:", dataset, flush=True)
    if not args.prepare_only:
        raw.train(root, product, registered, args.iterations, 2, 10, masked=True)


if __name__ == "__main__":
    main()
