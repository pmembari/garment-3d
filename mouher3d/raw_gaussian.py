"""Optional raw-video path: every decoded frame, COLMAP poses, Splatfacto.

No SAM2, frame filtering, MediaPipe or foreground alteration. Source videos and
existing V4/V3 outputs are never written. Safe stage-level Drive resume.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .core import atomic_json, file_sha256, fingerprint, read_json

SCHEMA = "raw-gaussian-v1"
DEFAULT_ROOT = Path("/content/drive/MyDrive/3Ds")
ENV = Path("/content/mouher-prebuilt-py310")


def _safe(name):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name) or ".." in name:
        raise ValueError(f"Unsafe product name: {name!r}")
    return name


def _run(command, *, cwd=None, env=None):
    cmd = [str(x) for x in command]
    print("COMMAND: " + " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True, cwd=cwd, env=env)


def _paths(root, source, product):
    _safe(source)
    _safe(product)
    if source == product:
        raise ValueError("Raw output must differ from source product")
    return root / source, root / product


def _key(source_video, fps):
    return fingerprint(file_sha256(source_video), float(fps), SCHEMA)


def _images(folder):
    return sorted(p.name for p in folder.glob("*.jpg") if p.is_file() and p.stat().st_size > 100)


def _frames_ready(dst, key):
    state = read_json(dst / "checkpoints/mouher3d/raw_frames.json", {})
    names = state.get("names", [])
    frames = dst / "01_frames"
    return bool(state.get("schema") == SCHEMA and state.get("key") == key and
                names and len(names) == len(set(names)) and
                _images(frames) == names)


def extract(root, source, product, fps):
    src, dst = _paths(root, source, product)
    video = src / "00_source/input.mp4"
    if not video.is_file():
        raise FileNotFoundError(video)
    import math
    if not math.isfinite(fps) or fps <= 0 or fps > 120:
        raise ValueError("fps must be >0 and <=120")
    key = _key(video, fps)
    if _frames_ready(dst, key):
        names = _images(dst / "01_frames")
        print(f"[SKIP] RAW FRAMES {len(names)} images", flush=True)
        return names
    old = dst / "checkpoints/mouher3d/raw_frames.json"
    if old.exists():
        raise RuntimeError("Raw frame manifest is invalid or parameters changed; "
                           "use a new raw product name to protect prior results")
    if any((dst / x).exists() for x in ("06_geometry/validation.json",
                                        "07_training/dataset", "09_web_export")):
        raise RuntimeError("Target contains existing 3D assets; use a different raw product name")
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg is required")
    with tempfile.TemporaryDirectory(prefix="mouher-raw-") as temp:
        images = Path(temp)
        _run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", video,
              "-vf", f"fps={fps:g}", "-q:v", "2", images / "%06d.jpg"])
        names = _images(images)
        if len(names) < 3:
            raise RuntimeError("Raw extraction produced fewer than three frames")
        target = dst / "01_frames"
        target.mkdir(parents=True, exist_ok=True)
        for i, name in enumerate(names, 1):
            existing = target / name
            if existing.exists() and file_sha256(existing) != file_sha256(images / name):
                raise RuntimeError(f"Existing raw frame differs: {name}; no overwrite")
            if not existing.exists():
                shutil.copy2(images / name, existing)
            if i % 25 == 0 or i == len(names):
                print(f"RAW EXTRACTION {i}/{len(names)}", flush=True)
        atomic_json(old, {"schema": SCHEMA, "key": key, "source": source, "fps": fps,
                          "video_sha256": file_sha256(video), "names": names})
        print(f"RAW FRAMES READY: {len(names)} from unmodified video", flush=True)
    return names


def _parse_registered(images_txt):
    lines = images_txt.read_text().splitlines()
    names = []
    # COLMAP writes one image metadata line followed by one 2D-points line
    # (possibly empty). Never remove blank lines before pairing.
    # Preserve empty observation lines: each image has exactly two rows.
    rows = [line for line in lines if not line.startswith("#")]
    while rows and not rows[0].strip():
        rows.pop(0)
    while rows and not rows[-1].strip():
        rows.pop()
    if len(rows) % 2:
        raise RuntimeError("COLMAP images.txt has an odd number of data lines")
    for line in rows[::2]:
        cols = line.split()
        if len(cols) < 10:
            raise RuntimeError("Malformed COLMAP image metadata row")
        names.append(cols[9])
    return names


def _geometry_ready(dst, names, key):
    report = read_json(dst / "06_geometry/validation.json", {})
    sparse = dst / "06_geometry/sparse/0"
    return (report.get("schema") == SCHEMA and report.get("key") == key
            and report.get("source_images") == names and
            bool(report.get("passes_numeric_gate")) and
            all((sparse / n).is_file() and (sparse / n).stat().st_size > 0
                for n in ("cameras.bin", "images.bin", "points3D.bin"))
            and (sparse / "images.txt").is_file())


def geometry(root, product, names, neighbors=10, *, mask_dir=None):
    dst = root / product
    plan = read_json(dst / "checkpoints/mouher3d/raw_frames.json", {})
    if not plan:
        raise RuntimeError("Raw frames manifest missing")
    if not (2 <= neighbors <= 100):
        raise ValueError("neighbors must be 2..100")
    key = fingerprint(plan["key"], names, neighbors, SCHEMA, "colmap", "masked" if mask_dir else "unmasked") if mask_dir else fingerprint(plan["key"], names, neighbors, SCHEMA, "colmap")
    if _geometry_ready(dst, names, key):
        print("[SKIP] RAW COLMAP existing valid geometry", flush=True)
        return read_json(dst / "06_geometry/validation.json", {})
    if (dst / "06_geometry/validation.json").exists():
        raise RuntimeError("Existing geometry differs or failed numeric gate; "
                           "refusing to overwrite. Inspect before using new product ID.")
    if not shutil.which("colmap"):
        repo = Path(__file__).resolve().parents[1]
        _run(["bash", "scripts/setup_v4_colmap.sh"], cwd=repo)
    # A COLMAP mapper may register fewer images than were sampled. Never pass
    # unregistered images to Nerfstudio and claim they have known camera poses.
    with tempfile.TemporaryDirectory(prefix="mouher-raw-colmap-") as temp:
        tmp = Path(temp)
        output = tmp / "sparse"
        output.mkdir()
        images = tmp / "images"
        images.mkdir()
        for i, name in enumerate(names, 1):
            shutil.copyfile(dst / "01_frames" / name, images / name)
            if i % 25 == 0 or i == len(names):
                print(f"RAW COLMAP STAGING {i}/{len(names)}", flush=True)
        db = tmp / "database.db"
        _run(["colmap", "feature_extractor", "--database_path", db,
              "--image_path", images, "--ImageReader.single_camera", "1",
              "--SiftExtraction.use_gpu", "0"] + (["--ImageReader.mask_path", mask_dir] if mask_dir else []))
        _run(["colmap", "sequential_matcher", "--database_path", db,
              "--SiftMatching.use_gpu", "0", "--SequentialMatching.overlap",
              str(neighbors), "--SequentialMatching.loop_detection", "0"])
        # Rotating-video closure: use the same bounded end-to-start matching
        # technique as the previously successful V4 reconstruction.
        first, last = names[:min(neighbors, len(names))], names[-min(neighbors, len(names)):]
        closure = sorted({tuple(sorted((a, b))) for a in first for b in last if a != b})
        if closure:
            pairs = tmp / "loop_pairs.txt"
            pairs.write_text("".join(f"{a} {b}\n" for a, b in closure))
            _run(["colmap", "matches_importer", "--database_path", db,
                  "--match_list_path", pairs, "--match_type", "pairs",
                  "--SiftMatching.use_gpu", "0"])
        _run(["colmap", "mapper", "--database_path", db,
              "--image_path", images, "--output_path", output])
        candidates = sorted(p for p in output.iterdir() if p.is_dir())
        if not candidates:
            raise RuntimeError("COLMAP produced no camera reconstruction")
        models = []
        for candidate in candidates:
            txt = tmp / f"text_{candidate.name}"
            txt.mkdir()
            _run(["colmap", "model_converter", "--input_path", candidate,
                  "--output_path", txt, "--output_type", "TXT"])
            registered = _parse_registered(txt / "images.txt")
            models.append((len(registered), candidate, txt, registered))
        count, chosen, txt, registered = max(models, key=lambda x: x[0])
        if count < 3 or len(set(registered)) != count or not set(registered).issubset(names):
            raise RuntimeError("COLMAP output has insufficient or invalid camera registrations")
        points = [line for line in (txt / "points3D.txt").read_text().splitlines()
                  if line.strip() and not line.startswith("#")]
        # Keep the model independently inspectable; do not make a new approval.
        sparse = dst / "06_geometry/sparse/0"
        sparse.mkdir(parents=True, exist_ok=True)
        for n in ("cameras.bin", "images.bin", "points3D.bin"):
            shutil.copy2(chosen / n, sparse / n)
        for n in ("cameras.txt", "images.txt", "points3D.txt"):
            shutil.copy2(txt / n, sparse / n)
    report = {"schema": SCHEMA, "key": key, "source_images": names,
              "registered": count, "expected": len(names),
              "registered_images": sorted(registered), "point_count": len(points),
              "registered_fraction": count / len(names),
              "passes_numeric_gate": count >= max(3, int(0.9 * len(names))) and bool(points),
              "warning": "Raw COLMAP: background may dominate; registration is not proof of human geometry."}
    atomic_json(dst / "06_geometry/validation.json", report)
    print(f"RAW COLMAP: registered {count}/{len(names)}; sparse points {len(points)}", flush=True)
    if not report["passes_numeric_gate"]:
        raise RuntimeError("Raw COLMAP numeric gate failed")
    return report


def dataset(root, product, report):
    dst = root / product
    names = sorted(report["registered_images"])
    folder = dst / "07_training/dataset"
    state_path = dst / "checkpoints/mouher3d/raw_dataset.json"
    old = read_json(state_path, {})
    key = fingerprint(report["key"], names, SCHEMA, "dataset")
    if old.get("key") == key and _images(folder / "images") == names and all((folder / "images" / n).is_file()
             and (folder / "images" / n).stat().st_size > 100 for n in names) and all(
             (folder / "sparse/0" / n).is_file() for n in
             ("cameras.bin", "images.bin", "points3D.bin")):
        print("[SKIP] RAW DATASET", flush=True)
        return names
    if old and old.get("key") != key:
        raise RuntimeError("Existing raw dataset belongs to different geometry")
    if (folder / "images").exists() and set(_images(folder / "images")) - set(names):
        raise RuntimeError("Raw dataset contains stale unregistered frames; use a fresh product name")
    (folder / "images").mkdir(parents=True, exist_ok=True)
    (folder / "sparse/0").mkdir(parents=True, exist_ok=True)
    for i, name in enumerate(names, 1):
        source = dst / "01_frames" / name
        target = folder / "images" / name
        if not target.is_file() or target.stat().st_size != source.stat().st_size:
            shutil.copy2(source, target)
        if i % 25 == 0 or i == len(names):
            print(f"RAW DATASET {i}/{len(names)}", flush=True)
    for name in ("cameras.bin", "images.bin", "points3D.bin"):
        source = dst / "06_geometry/sparse/0" / name
        target = folder / "sparse/0" / name
        if not target.is_file() or target.stat().st_size != source.stat().st_size:
            shutil.copy2(source, target)
    atomic_json(state_path, {"schema": SCHEMA, "key": key, "registered_images": names})
    return names


def train(root, product, registered, iterations, max_jobs, heartbeat, *, masked=False):
    dst = root / product
    ply_files = sorted((dst / "09_web_export").rglob("splat.ply"))
    if ply_files and any(f.stat().st_size > 0 for f in ply_files):
        print("[SKIP] RAW EXPORT exists:", ply_files[-1], flush=True)
        return
    repo = Path(__file__).resolve().parents[1]
    py = ENV / "bin/python"
    if not py.is_file() or not (ENV / ".mouher-ready-v1").is_file():
        _run(["bash", "scripts/train_prebuilt.sh", "--setup-only"], cwd=repo)
    env = os.environ.copy()
    env["PATH"] = str(ENV / "bin") + os.pathsep + env.get("PATH", "")
    env["MPLBACKEND"] = "Agg"
    # The existing training runner performs checkpoint resume and exports PLY.
    _run([py, "-u", "-m", "mouher3d.training",
          "--root", root, "--product", product,
          "--iterations", iterations, "--max-jobs", max_jobs,
          "--heartbeat", heartbeat, "--export", "--raw-all-frames"] + (["--foreground-v3"] if masked else []), cwd=repo, env=env)


def run(args):
    src, dst = _paths(args.root, args.source, args.product)
    if not shutil.which("nvidia-smi"):
        raise RuntimeError("Keep one NVIDIA T4 GPU runtime for all phases")
    names = extract(args.root, args.source, args.product, args.fps)
    report = geometry(args.root, args.product, names, args.neighbors)
    registered = dataset(args.root, args.product, report)
    print(f"RAW TRAINING: {len(registered)} registered images of {len(names)} extracted", flush=True)
    train(args.root, args.product, registered, args.iterations, args.max_jobs, args.heartbeat)
    print(f"RAW DONE: {dst / '09_web_export'}", flush=True)


def main(argv=None):
    p = argparse.ArgumentParser(description="Optional raw frames -> COLMAP -> Gaussian Splatting")
    p.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    p.add_argument("--source", default="mouher-shirt-001-test-v2")
    p.add_argument("--product", default="mouher-shirt-001-test-v5-raw")
    p.add_argument("--fps", type=float, default=10.0)
    p.add_argument("--neighbors", type=int, default=10)
    p.add_argument("--iterations", type=int, default=7000)
    p.add_argument("--max-jobs", type=int, default=2)
    p.add_argument("--heartbeat", type=int, default=15)
    a = p.parse_args(argv)
    try:
        run(a)
        return 0
    except Exception as exc:
        print(f"RAW ERROR: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
