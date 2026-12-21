"""V4 incremental video sampling with reuse of existing SAM2 person masks.

The validated 5fps V2 masks are the canonical sources. A denser 10fps timeline
maps the same timestamps to the exact original V2 JPG/mask pairs. Missing
timestamps are extracted and segmented only when necessary. New geometry is
always rebuilt in a separate product root; nothing in V2 is modified.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .core import atomic_json, file_sha256, fingerprint, valid_image


def _positive_number(value, name):
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a positive finite number")


def map_fps(source_fps, dense_fps, dense_count, source_count):
    """1-based ffmpeg fps frame map. Only exact matching timestamps are reused.

    Frame n from ffmpeg fps is timestamp (n-1)/fps. Floating input rates are
    compared with an exact rational representation of their decimal string.
    """
    from fractions import Fraction
    _positive_number(source_fps, "source_fps")
    _positive_number(dense_fps, "dense_fps")
    if dense_count < 1 or source_count < 1:
        raise ValueError("Frame counts must be positive")
    source = Fraction(str(source_fps))
    dense = Fraction(str(dense_fps))
    mapping = {}
    for j in range(1, dense_count+1):
        index0 = Fraction(j-1) * source / dense
        if index0.denominator == 1 and 0 <= index0.numerator < source_count:
            mapping[j] = index0.numerator+1
    return mapping


def _run(args):
    print("$ " + " ".join(str(a) for a in args), flush=True)
    subprocess.run([str(x) for x in args], check=True)


def _cached_mask(source, index):
    name = f"{index:06d}"
    for folder in ("03_masks", "05_export/masks"):
        p = source / folder / (name + (".png" if folder == "03_masks" else ".jpg.png"))
        if valid_image(p):
            return p
    return None


def _eligible_source(source):
    manifest = source / "checkpoints/mouher3d/frames.json"
    try:
        record = json.loads(manifest.read_text())
    except (OSError, ValueError):
        raise RuntimeError(f"V2 frames manifest missing: {manifest}")
    filenames = record.get("files", [])
    if not filenames:
        raise RuntimeError("Source frames manifest is empty")
    expected = [f"{i:06d}.jpg" for i in range(1, len(filenames)+1)]
    if filenames != expected:
        raise RuntimeError("Source frames are not sequential 1-based ffmpeg filenames")
    return record, filenames


def _video_info(video):
    if not shutil.which("ffprobe"):
        raise RuntimeError("ffprobe is required")
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=duration:format=duration",
         "-of", "json", str(video)], capture_output=True, text=True, check=True
    )
    obj = json.loads(result.stdout)
    duration = obj.get("streams", [{}])[0].get("duration") or obj.get("format", {}).get("duration")
    if not duration:
        raise RuntimeError("Video duration unavailable")
    return float(duration)


def prepare(root, source_name, product, source_fps=5.0, dense_fps=10.0,
            target=160, new_budget=80):
    """Generate a dense experiment without rerunning SAM2 for cached frames.

    Reused V2 images and masks are copied byte-for-byte; the new-only timeline
    is stored in '07_training/v4_pending.json'. No synthetic viewpoints.
    """
    if not 0 <= new_budget <= 10000:
        raise ValueError("new_budget must be 0..10000")
    if target < 1:
        raise ValueError("target must be positive")
    root = Path(root)
    src, dst = root / source_name, root / product
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", source_name) or ".." in source_name:
        raise ValueError("Invalid source product")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", product) or ".." in product:
        raise ValueError("Invalid product")
    if src.resolve() == dst.resolve():
        raise ValueError("Source and destination products must differ")
    _positive_number(source_fps, "source_fps")
    _positive_number(dense_fps, "dense_fps")
    # Normalize Python int/float inputs to a stable config hash across CLI,
    # notebooks and retries (5 and 5.0 describe the same frame rate).
    source_fps, dense_fps = float(source_fps), float(dense_fps)
    if dense_fps < source_fps:
        raise ValueError("Dense FPS must be >= existing source FPS")

    source_manifest, names = _eligible_source(src)
    if abs(float(source_manifest.get("fps", -1))-source_fps) > 1e-8:
        raise RuntimeError("Existing source FPS differs from requested source_fps")
    video = src / "00_source/input.mp4"
    if not video.is_file():
        raise FileNotFoundError(video)
    source_sha = source_manifest.get("source_sha256")
    if not source_sha or source_sha != file_sha256(video):
        raise RuntimeError("Source video hash differs from V2 frames manifest")
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg not installed")
    dst.mkdir(parents=True, exist_ok=True)
    (dst / "01_frames").mkdir(parents=True, exist_ok=True)
    (dst / "03_masks").mkdir(parents=True, exist_ok=True)
    (dst / "07_training").mkdir(parents=True, exist_ok=True)
    video_dst = dst / "00_source/input.mp4"
    video_dst.parent.mkdir(parents=True, exist_ok=True)
    if video_dst.is_file() and file_sha256(video_dst) != source_sha:
        raise RuntimeError("Destination video belongs to a different source; refusing overwrite")
    if not video_dst.is_file():
        shutil.copy2(video, video_dst)
    # Verify existing target manifest is bound to the exact source configuration.
    config = fingerprint(source_sha, source_fps, dense_fps, target, new_budget, "v4-reuse-1")
    existing = dst / "07_training/v4_plan.json"
    if existing.is_file():
        try:
            old = json.loads(existing.read_text())
        except (OSError, ValueError):
            raise RuntimeError("Existing V4 plan unreadable: refuse silent overwrite")
        if old.get("config_key") != config:
            raise RuntimeError("V4 product already belongs to a different plan; use another product name")

    # Extract at 10 fps into /content scratch, not Drive. Do not retain duplicate
    # images when exact V2 images exist. This is CPU-only video decode.
    with tempfile.TemporaryDirectory(prefix="mouher-v4-extract-") as temp:
        _run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
              "-i", video_dst, "-vf", f"fps={dense_fps:g}", "-q:v", "2",
              str(Path(temp) / "%06d.jpg")])
        extracted = sorted(Path(temp).glob("*.jpg"))
        if not extracted:
            raise RuntimeError("No dense frames extracted")
        pairing = map_fps(source_fps, dense_fps, len(extracted), len(names))
        reuse, new = [], []
        for j, extracted_path in enumerate(extracted, 1):
            name = extracted_path.name
            to_frame = dst / "01_frames" / name
            to_mask = dst / "03_masks" / (Path(name).stem + ".png")
            src_idx = pairing.get(j)
            src_frame = src / "01_frames" / f"{src_idx:06d}.jpg" if src_idx else None
            mask = _cached_mask(src, src_idx) if src_idx else None
            # Reuse only with actual image/mask integrity; corrupt originals
            # fall back to new extraction + SAM2, never to a wrong frame.
            if src_frame is not None and valid_image(src_frame) and mask is not None:
                from PIL import Image
                with Image.open(src_frame) as original, Image.open(mask) as alpha:
                    same_size = original.size == alpha.size
                if same_size:
                    reuse.append(j)
                    if not valid_image(to_frame):
                        shutil.copy2(src_frame, to_frame)
                    if not valid_image(to_mask):
                        shutil.copy2(mask, to_mask)
                    continue
            new.append(j)
            # Do not copy every unselected 10fps frame to Drive. Only chosen
            # new candidates need a new JPEG or GPU mask.
        # For new-only images choose a bounded, uniform temporal sample.
        # This is not a claim that timestamps imply distinct 3D angles.
        indices = new
        limit = min(len(indices), new_budget)
        selected_new = []
        if limit:
            for i in range(limit):
                selected_new.append(indices[min(len(indices)-1, (2*i+1)*len(indices)//(2*limit))])
        selected_new = sorted(set(selected_new))
        for index in selected_new:
            extracted_path = extracted[index-1]
            target_path = dst / "01_frames" / extracted_path.name
            if not valid_image(target_path):
                shutil.copy2(extracted_path, target_path)
        # All cached frames remain eligible; new frames not chosen are NOT sent to SAM2.
        eligible = sorted(set(reuse) | set(selected_new))
        manifest = {
            "schema": "v4-reuse-1", "config_key": config,
            "source": source_name, "product": product,
            "source_fps": source_fps, "dense_fps": dense_fps, "target": target,
            "source_video_sha256": source_sha,
            "original_frames": len(names), "dense_frames": len(extracted),
            "reused": [f"{i:06d}.jpg" for i in reuse],
            "new_candidates": [f"{i:06d}.jpg" for i in new],
            "new_selected": [f"{i:06d}.jpg" for i in selected_new],
            "eligible": [f"{i:06d}.jpg" for i in eligible],
            "pending_masks": [f"{i:06d}.jpg" for i in selected_new
                              if not valid_image(dst / "03_masks" / f"{i:06d}.png")],
            "important": "Only real video frames. New views need new COLMAP poses and separate approval."
        }
        atomic_json(existing, manifest)
    print(f"V4 PLAN: {len(reuse)} reused masked frames; {len(new)} new extracted; "
          f"{len(selected_new)} new selected; {len(manifest['pending_masks'])} awaiting SAM2", flush=True)
    return manifest


def main():
    parser = argparse.ArgumentParser(description="Reuse V2 frame+mask pairs and prepare incremental V4 sampling")
    parser.add_argument("--root", type=Path, default=Path("/content/drive/MyDrive/3Ds"))
    parser.add_argument("--source", default="mouher-shirt-001-test-v2")
    parser.add_argument("--product", default="mouher-shirt-001-test-v4-dense")
    parser.add_argument("--source-fps", type=float, default=5.0)
    parser.add_argument("--dense-fps", type=float, default=10.0)
    parser.add_argument("--target", type=int, default=160)
    parser.add_argument("--new-budget", type=int, default=80)
    args = parser.parse_args()
    prepare(args.root, args.source, args.product, args.source_fps, args.dense_fps,
            args.target, args.new_budget)


if __name__ == "__main__":
    main()
