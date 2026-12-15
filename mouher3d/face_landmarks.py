"""CPU-only MediaPipe facial quality for a fixed set of real source frames.

Runs in an isolated Python environment to avoid Nerfstudio's protobuf pin.
No identity recognition, beautification, synthetic faces, or training.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import statistics
import cv2
import mediapipe as mp

from .core import atomic_json, read_json
from .v3 import face_quality


def analyze(source: Path, destination: Path) -> dict:
    chosen = read_json(source / "04_selection/selected.json", {}).get("selected", [])
    if not chosen:
        raise RuntimeError("Run real-frame selection before facial quality analysis")
    cached = read_json(destination / "08_evaluation/face_landmarks.json", {})
    if cached.get("schema") == "face-qa-v3.1" and cached.get("source") == str(source) and cached.get("selected") == chosen:
        if len(cached.get("frames", {})) == len(chosen):
            print(f"FACE QA CACHE HIT {len(chosen)} frames", flush=True)
            return cached
    result = {}
    with mp.solutions.face_mesh.FaceMesh(
        static_image_mode=True, max_num_faces=1,
        refine_landmarks=True, min_detection_confidence=0.5
    ) as detector:
        for index, name in enumerate(chosen, 1):
            photo = cv2.imread(str(source / "05_export/input" / name))
            if photo is None:
                raise RuntimeError(f"Missing selected RGB image {name}")
            result[name] = face_quality(photo, detector)
            if index % 10 == 0 or index == len(chosen):
                print(f"FACE QA {index}/{len(chosen)}: visible="
                      f"{sum(x['face_visible'] for x in result.values())}", flush=True)
    # Detect short-lived eye closure relative to adjacent real frames.
    # A blink should not poison 3D eye geometry while the clothing remains valid.
    for i, name in enumerate(chosen):
        current = result[name]
        current["temporal_eye_outlier"] = False
        if not current["face_visible"] or current["eye_open"] is None:
            continue
        neighborhood = []
        for j in range(max(0, i-2), min(len(chosen), i+3)):
            if j == i:
                continue
            other = result[chosen[j]]
            if other["face_visible"] and other["eye_open"] is not None:
                neighborhood.append(float(other["eye_open"]))
        if len(neighborhood) >= 2:
            local_median = statistics.median(neighborhood)
            current["temporal_eye_outlier"] = bool(
                local_median > 0.14 and float(current["eye_open"]) < 0.65 * local_median
            )
    report = {"schema": "face-qa-v3.1", "source": str(source), "selected": chosen, "frames": result,
              "face_visible": sum(x["face_visible"] for x in result.values()),
              "note": "Eyes/face quality only; no human identity inference."}
    atomic_json(destination / "08_evaluation/face_landmarks.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description="Analyze natural blink and facial blur on CPU")
    parser.add_argument("--root", type=Path, default=Path("/content/drive/MyDrive/3Ds"))
    parser.add_argument("--source", default="mouher-shirt-001-test-v2")
    parser.add_argument("--product", default="mouher-shirt-001-test-v3")
    arguments = parser.parse_args()
    analyze(arguments.root / arguments.source, arguments.root / arguments.product)


if __name__ == "__main__":
    main()
