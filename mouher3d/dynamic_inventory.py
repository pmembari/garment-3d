"""Prepare an isolated V7 research input inventory; no training or downloads."""
import argparse
import json
import re
from pathlib import Path
from .training import _dataset_validation
from .core import atomic_json

def select_window(names, start, count, fps):
    if start < 0 or count < 1 or fps <= 0:
        raise ValueError("Invalid window or FPS")
    if len(names) < start + count:
        raise ValueError("Not enough registered frames")
    if any(not re.fullmatch(r"[0-9]+\.jpg", name) for name in names):
        raise ValueError("Expected numbered raw extraction frames")
    ordered = sorted(names, key=lambda n: int(Path(n).stem))
    chosen = ordered[start:start+count]
    indices = [int(Path(n).stem) for n in chosen]
    if any(b != a+1 for a,b in zip(indices, indices[1:])):
        raise ValueError("Window has missing registered frames")
    return [{"image": n, "time_seconds": (i-1)/fps} for n,i in zip(chosen,indices)]

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path("/content/drive/MyDrive/3Ds"))
    p.add_argument("--product", default="mouher-shirt-001-test-v5-raw")
    p.add_argument("--start", type=int, default=0)
    p.add_argument("--count", type=int, default=64)
    p.add_argument("--fps", type=float, default=10)
    a = p.parse_args(argv)
    if Path(a.product).name != a.product or a.product in ("", ".", ".."):
        p.error("Invalid product")
    root = a.root / a.product
    dataset = root / "07_training/dataset"
    report, names = _dataset_validation(root, dataset)
    if report.get("schema") != "raw-gaussian-v1":
        p.error("Expected existing raw dataset")
    frames = select_window(names, a.start, a.count, a.fps)
    out = root / "10_dynamic_research" / f"window_{a.start}_{a.count}"
    payload = {"schema": "v7-inventory-v1", "source_dataset": str(dataset),
               "geometry_key": report["key"], "fps": a.fps, "frames": frames,
               "status": "inventory_only", "camera_conversion": "pending",
               "backend": "4DGT research candidate", "commercial_use": "not approved"}
    target = out / "inventory.json"
    if target.exists() and json.loads(target.read_text()) != payload:
        raise RuntimeError("Existing inventory differs; refusing overwrite")
    if not target.exists():
        atomic_json(target, payload)
    print(f"REUSE {len(names)} frames; selected {len(frames)}; {target}")
    print("Inventory only. Rectification, camera convention conversion and GPU backend remain unimplemented.")

if __name__ == "__main__":
    main()
