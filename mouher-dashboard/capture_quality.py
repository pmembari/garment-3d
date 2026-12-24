"""MCS 1.0: local CPU screening and frame extraction; geometric checks are manual."""

import json
from pathlib import Path
import cv2
import numpy as np


def measure(frame):
    g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    s = 720 / max(g.shape)
    g = cv2.resize(g, (max(1, round(g.shape[1] * s)), max(1, round(g.shape[0] * s))))
    return (
        float(cv2.Laplacian(g, cv2.CV_64F).var()),
        float(g.mean()),
        float(((g <= 8) | (g >= 247)).mean()),
    )


def process(source, dest, mode, checks, maximum, progress):
    cap = cv2.VideoCapture(str(source))
    try:
        if not cap.isOpened():
            raise ValueError("Cannot decode video")
        fps = float(cap.get(cv2.CAP_PROP_FPS))
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        if not np.isfinite(fps) or fps <= 0 or n < 3 or min(w, h) < 1:
            raise ValueError("Invalid metadata")
        duration = n / fps
        if duration > 600:
            raise ValueError("Use a clip under 10 minutes")
        targets = np.unique(np.linspace(0, n - 1, min(n, 120), dtype=int))
        samples = []
        for i in targets:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(i))
            ok, frame = cap.read()
            if ok:
                samples.append(measure(frame))
        if len(samples) < max(3, len(targets) * 0.8):
            raise ValueError("Too many unreadable frames")
        s, b, c = np.array(samples).T
        sharp = float(np.median(s))
        variation = float(np.std(b))
        clipped = float(np.median(c))
        rows = [
            ("Resolution", min(w, h) >= 1080, 15, f"{w} x {h}", "Use 1080p or 4K"),
            (
                "Sharpness",
                sharp >= 60,
                15,
                f"Median Laplacian {sharp:.1f}",
                "Move slowly and lock focus",
            ),
            (
                "Coverage",
                checks.get("coverage") is True,
                25,
                "Manual confirmation",
                "Check front, back and sides",
            ),
            (
                "Stillness",
                checks.get("stillness") is True,
                20,
                "Manual confirmation",
                "Keep subject and clothes still",
            ),
            (
                "Lighting",
                variation <= 18 and clipped <= 0.25 and checks.get("lighting") is True,
                10,
                f"Brightness variation {variation:.1f}; clipped {clipped:.1%}",
                "Use diffuse constant light",
            ),
            (
                "Visibility",
                checks.get("visibility") is True,
                15,
                "Manual confirmation",
                "Keep entire subject visible",
            ),
        ]
        blockers = [x[4] for x in rows if not x[1]]
        if fps < 24:
            blockers.append("Use at least 24 fps")
        if duration < 15:
            blockers.append("Record at least 15 seconds with complete coverage")
        if mode == "motion":
            blockers.append("Dynamic reconstruction is not supported")
        report = dict(
            version="MCS-1.0",
            mode=mode,
            score=sum(x[2] for x in rows if x[1]),
            checks=rows,
            blockers=blockers,
            accepted=not blockers,
            metadata=dict(width=w, height=h, fps=fps, duration=duration),
            dataset=None,
        )
        states = {}
        for name, passed, points, detail, advice in rows:
            if name in ("Coverage", "Stillness", "Visibility"):
                states[name] = "pass" if passed else "unverified"
            elif name == "Lighting":
                states[name] = (
                    "fail"
                    if variation > 18 or clipped > 0.25
                    else ("pass" if passed else "unverified")
                )
            else:
                states[name] = "pass" if passed else "fail"
        known = sum(x[2] for x in rows if states[x[0]] != "unverified")
        report.update(
            states=states,
            verified_weight=known,
            verified_score=round(100 * report["score"] / known) if known else None,
        )
        if blockers:
            return report
        progress("Extracting frames")
        dest.mkdir(parents=True, exist_ok=False)
        frames = dest / "01_frames"
        frames.mkdir()
        selected = []
        candidates = np.unique(np.linspace(0, n - 1, min(n, maximum * 3), dtype=int))
        for group in np.array_split(candidates, min(maximum, len(candidates))):
            best = None
            for i in group:
                cap.set(cv2.CAP_PROP_POS_FRAMES, int(i))
                ok, frame = cap.read()
                if not ok:
                    continue
                q = measure(frame)[0]
                if best is None or q > best[0]:
                    best = (q, int(i), frame)
            if best is None or best[0] < 60:
                continue
            q, i, frame = best
            name = f"{i+1:06d}.jpg"
            if not cv2.imwrite(
                str(frames / name), frame, [cv2.IMWRITE_JPEG_QUALITY, 97]
            ):
                raise OSError("Frame write failed")
            selected.append(dict(name=name, frame=i, sharpness=q))
            progress(f"Extracting: {len(selected)} selected")
        if len(selected) < max(3, maximum // 2):
            raise ValueError("Too few sharp frames")
        report.update(dataset=str(frames), selected=selected)
        (dest / "capture.json").write_text(json.dumps(report, indent=2))
        return report
    finally:
        cap.release()
