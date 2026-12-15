"""Colab preprocessing: extract, segment, score, select and export with validated outputs."""
from __future__ import annotations

import csv
import json
import math
import shutil
import subprocess
import tempfile
from pathlib import Path

from .core import (
    Workspace, atomic_image, atomic_json, file_sha256, fingerprint,
    image_names, read_json, valid_image, video_file
)


def run_command(args, **kwargs):
    print("$", " ".join(str(a) for a in args), flush=True)
    subprocess.run([str(x) for x in args], check=True, **kwargs)


def extract(workspace: Workspace):
    from PIL import Image, ImageOps, ImageDraw
    w, s = workspace, workspace.settings
    video = video_file(w)
    source_key = fingerprint(file_sha256(video), s.fps, "extract-v3")
    directory = w.root / "01_frames"

    def verify():
        saved = read_json(w.manifest("frames"), {})
        names = saved.get("files", [])
        return bool(names and all(valid_image(directory / n) for n in names))

    if not w.decision("frames", source_key, verify):
        return [directory / n for n in read_json(w.manifest("frames"))["files"]]
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg is required")
    with tempfile.TemporaryDirectory(prefix="mouher-frames-") as temp:
        run_command(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                     "-i", video, "-vf", f"fps={s.fps}", "-q:v", "2",
                     str(Path(temp) / "%06d.jpg")])
        candidates = sorted(Path(temp).glob("*.jpg"))
        if not candidates or not all(valid_image(x) for x in candidates):
            raise RuntimeError("Frame extraction produced incomplete images")
        for p in candidates:
            dst = directory / p.name
            if not valid_image(dst):
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, dst)
        names = [p.name for p in candidates]
    # Remove stale output from the logical dataset only after success, not as a destructive pre-clean.
    # Downstream consumers use the manifest's list, never a broad glob.
    frames = [directory / n for n in names]
    preview = Image.new("RGB", (4 * 160, 2 * 280), "#222222")
    for idx, p in enumerate([frames[min(i * (len(frames) - 1) // 7, len(frames) - 1)] for i in range(8)]):
        img = ImageOps.contain(Image.open(p).convert("RGB"), (155, 250))
        preview.paste(img, ((idx % 4) * 160, (idx // 4) * 280))
    atomic_image(w.root / "previews" / "01_frames.png", preview)
    w.mark("frames", source_key, files=names, source_sha256=file_sha256(video), fps=s.fps)
    return frames


def _get_models(workspace: Workspace, checkpoint: Path):
    # Imports happen only at execution time; never import SAM2 from /content/sam2 parent.
    import os
    import sys
    from ultralytics import YOLO
    from sam2.build_sam import build_sam2_video_predictor
    model = YOLO("yolo11n.pt")
    predictor = build_sam2_video_predictor(
        "configs/sam2.1/sam2.1_hiera_s.yaml", str(checkpoint),
        device="cuda", mode="eval"
    )
    return model, predictor


def segment(workspace: Workspace, frames: list[Path], checkpoint: Path,
            manual_boxes: dict | None = None, box_padding: float = 0.0):
    import gc
    import cv2
    import numpy as np
    import torch
    from PIL import Image, ImageDraw
    w, s = workspace, workspace.settings
    manual_boxes = manual_boxes or {}
    if not 0 <= box_padding <= 0.3:
        raise ValueError("box_padding must be in [0, 0.3]")
    if not torch.cuda.is_available():
        raise RuntimeError("SAM 2 video predictor requires a Colab GPU")
    if not checkpoint.is_file():
        raise FileNotFoundError(f"SAM2 weight not found: {checkpoint}")
    mask_dir = w.root / "03_masks"
    detect_dir = w.root / "02_detection"
    preview_dir = w.root / "previews"
    models = None
    source_key = read_json(w.manifest("frames"), {}).get("key")
    if not source_key:
        raise RuntimeError("Frames stage is missing")
    version = fingerprint(source_key, file_sha256(checkpoint),
                          s.chunk, manual_boxes, "sam2.1-chunk-v4",
                          *(["padded-box-v3", box_padding] if box_padding else []))
    for start in range(0, len(frames), s.chunk):
        group = frames[start:start + s.chunk]
        stage = f"mask_{start:06d}"
        key = fingerprint(version, [p.name for p in group])
        marker = w.manifest(stage)

        def verify():
            return all(valid_image(mask_dir / p.with_suffix(".png").name)
                       for p in group)

        if not w.decision(stage, key, verify):
            continue
        if models is None:
            models = _get_models(w, checkpoint)
        detector, predictor = models
        with tempfile.TemporaryDirectory(prefix="mouher-sam2-") as local:
            local_dir = Path(local)
            for i, p in enumerate(group):
                shutil.copyfile(p, local_dir / f"{i:06d}.jpg")
            anchor = len(group) // 2
            original = cv2.imread(str(group[anchor]))
            if original is None:
                raise RuntimeError(f"Unable to read {group[anchor]}")
            if str(start) in manual_boxes:
                box = np.asarray(manual_boxes[str(start)], dtype=np.float32)
            else:
                result = detector(original, classes=[0], verbose=False)[0]
                boxes = result.boxes.xyxy.cpu().numpy()
                if len(boxes) == 0:
                    raise RuntimeError(f"No person detected in chunk {start}; set manual box")
                box = max(boxes, key=lambda a: (a[2] - a[0]) * (a[3] - a[1]))
            box = np.asarray(box, dtype=np.float32)
            if box_padding:
                from .v3 import padded_box
                box = np.asarray(padded_box(box, original.shape[1], original.shape[0],
                                            box_padding), dtype=np.float32)
            if box.shape != (4,):
                raise ValueError(f"Invalid person box for {start}: {box}")
            atomic_json(detect_dir / f"{start:06d}.json", {"box": box.tolist(),
                                                         "frame": group[anchor].name})
            drawing = Image.open(group[anchor]).convert("RGB")
            ImageDraw.Draw(drawing).rectangle(box.tolist(), outline="lime", width=3)
            atomic_image(detect_dir / f"{start:06d}.png", drawing)
            # Writing a chunk's mask files without marking the chunk complete is safe:
            # the next invocation recomputes the entire uncommitted chunk.
            produced = {}
            with torch.inference_mode():
                state = predictor.init_state(video_path=str(local_dir),
                                             offload_video_to_cpu=True,
                                             offload_state_to_cpu=True)
                try:
                    predictor.add_new_points_or_box(
                        inference_state=state, frame_idx=anchor, obj_id=1, box=box
                    )
                    for reverse in (False, True):
                        for index, ids, logits in predictor.propagate_in_video(
                            state, start_frame_idx=anchor, reverse=reverse
                        ):
                            ids_list = ids.tolist() if hasattr(ids, "tolist") else list(ids)
                            if 1 not in ids_list:
                                continue
                            mask = (logits[ids_list.index(1), 0] > 0).cpu().numpy()
                            produced[index] = (mask.astype("uint8") * 255)
                finally:
                    predictor.reset_state(state)
                    del state
            if set(produced) != set(range(len(group))):
                raise RuntimeError(f"Missing masks for chunk {start}: {sorted(produced)}")
            for idx, frame in enumerate(group):
                image = Image.fromarray(produced[idx])
                expected_size = Image.open(frame).size
                if image.size != expected_size:
                    raise RuntimeError(f"Mask size mismatch: {frame.name}")
                atomic_image(mask_dir / frame.with_suffix(".png").name, image)
            if not verify():
                raise RuntimeError(f"Saved masks failed validation in chunk {start}")
            rgba = Image.open(group[anchor]).convert("RGBA")
            rgba.putalpha(Image.open(mask_dir / group[anchor].with_suffix(".png").name).convert("L"))
            atomic_image(preview_dir / f"chunk_{start:06d}.png", rgba)
            w.mark(stage, key, files=[p.name for p in group])
            print(f"Committed masks for chunk {start}")
    if models is not None:
        del models
        gc.collect()
        torch.cuda.empty_cache()
    return [mask_dir / f.with_suffix(".png").name for f in frames]


def _sharpness(frame: Path, mask: Path) -> float:
    import cv2
    import numpy as np
    src = cv2.imread(str(frame), cv2.IMREAD_GRAYSCALE)
    alpha = cv2.imread(str(mask), cv2.IMREAD_GRAYSCALE)
    if src is None or alpha is None or alpha.shape != src.shape:
        raise RuntimeError(f"Bad frame or mask: {frame.name}")
    interior = cv2.erode((alpha > 127).astype("uint8"),
                         np.ones((5, 5), dtype="uint8"), iterations=2).astype(bool)
    if interior.sum() < 100:
        return 0.0
    return float(cv2.Laplacian(src, cv2.CV_32F)[interior].var())


def score_select_export(workspace: Workspace, frames: list[Path],
                        reject: list[int] | None = None, smart: bool = False):
    from PIL import Image, ImageDraw, ImageOps
    w, s = workspace, workspace.settings
    reject = reject or []
    mask_dir = w.root / "03_masks"
    if not frames or not all(valid_image(mask_dir / p.with_suffix(".png").name) for p in frames):
        raise RuntimeError("Masks missing. Run segmentation first.")
    mask_stages = [
        read_json(w.manifest(f"mask_{start:06d}"), {})
        for start in range(0, len(frames), s.chunk)
    ]
    if any(x.get("status") != "completed" for x in mask_stages):
        raise RuntimeError("Segmentation stage manifests missing")
    key = fingerprint([v["key"] for v in mask_stages],
                      s.target, sorted(reject), "selection-v4",
                      *(["foreground-smart-v3"] if smart else []))
    selection = w.root / "04_selection"
    export = w.root / "05_export"
    manifest = selection / "selected.json"

    def verify():
        data = read_json(manifest, {})
        names = data.get("selected", [])
        return (bool(names) and all(valid_image(export / "input" / n)
                  and valid_image(export / "masks" / (n + ".png"))
                  and valid_image(export / "transparent" / (Path(n).stem + ".png"))
                  for n in names))

    if not w.decision("selection_export", key, verify):
        return read_json(manifest)["selected"]
    rows = []
    for i, frame in enumerate(frames):
        value = _sharpness(frame, mask_dir / frame.with_suffix(".png").name)
        row = {"index": i, "file": frame.name, "sharpness": value}
        if smart:
            import cv2
            import numpy as np
            mask_data = cv2.imread(str(mask_dir / frame.with_suffix(".png").name), 0)
            inside = mask_data > 127
            edge_touch = (inside[0].mean() + inside[-1].mean()
                          + inside[:, 0].mean() + inside[:, -1].mean()) / 4
            coverage = float(inside.mean())
            # No made-up camera views: score within each original temporal bin.
            row["coverage"] = round(coverage, 4)
            row["edge_touch"] = round(float(edge_touch), 4)
            row["score"] = round(math.log1p(max(0.0, value))
                                 * max(0.3, 1.0 - 2*edge_touch)
                                 * min(1.0, coverage/0.1), 5)
        rows.append(row)
    # Temporal bins preserve coverage despite variable sharpness. Angles are NOT inferred.
    k = min(s.target, len(frames))
    selected = []
    for bin_index in range(k):
        left = math.floor(bin_index * len(rows) / k)
        right = math.floor((bin_index + 1) * len(rows) / k)
        candidates = [r for r in rows[left:max(right, left + 1)]
                      if r["index"] not in reject]
        if candidates:
            selected.append(max(candidates, key=lambda r: r["score"] if smart else r["sharpness"]))
    if not selected:
        raise RuntimeError("No acceptable frames")
    with tempfile.TemporaryDirectory(prefix="mouher-exports-") as temporary:
        temp = Path(temporary)
        for sub in ("input", "masks", "transparent"):
            (temp / sub).mkdir()
        for row in selected:
            file = row["file"]
            img = Image.open(w.root / "01_frames" / file).convert("RGB")
            mask = Image.open(mask_dir / (Path(file).stem + ".png")).convert("L")
            atomic_image(temp / "input" / file, img)
            atomic_image(temp / "masks" / (file + ".png"), mask)
            rgba = img.convert("RGBA")
            rgba.putalpha(mask)
            atomic_image(temp / "transparent" / (Path(file).stem + ".png"), rgba)
        for row in selected:
            file = row["file"]
            for sub, name in (("input", file), ("masks", file + ".png"),
                              ("transparent", Path(file).stem + ".png")):
                dest = export / sub / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(temp / sub / name, dest)
    with (selection / "scores.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    contact = Image.new("RGB", (6 * 160, math.ceil(len(selected) / 6) * 290), "white")
    for j, row in enumerate(selected):
        img = ImageOps.contain(Image.open(export / "input" / row["file"]).convert("RGB"), (154, 256))
        x, y = (j % 6) * 160, (j // 6) * 290
        contact.paste(img, (x, y))
        ImageDraw.Draw(contact).text((x + 4, y + 260), row["file"], fill="black")
    atomic_image(w.root / "previews" / "06_selected_contact_sheet.png", contact)
    atomic_json(manifest, {"selected": [r["file"] for r in selected],
                          "key": key, "method": "foreground_quality_temporal_bins_v3" if smart else "sharpness_with_temporal_bins",
                          "warning": "Time coverage is not proven angular coverage."})
    w.mark("selection_export", key, count=len(selected))
    return [r["file"] for r in selected]
