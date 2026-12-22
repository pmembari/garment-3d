"""Run high-quality training from existing raw dataset in one Colab runtime."""
import argparse
import os
import subprocess
import shutil
import sys
import json
from pathlib import Path
from .training import _dataset_validation

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path("/content/drive/MyDrive/3Ds"))
    p.add_argument("--product", default="mouher-shirt-001-test-v5-raw")
    p.add_argument("--iterations", type=int, default=30000)
    p.add_argument("--validation", action="store_true")
    args = p.parse_args(argv)
    if not shutil.which("nvidia-smi"):
        p.error("Select a Colab GPU runtime before setup")
    subprocess.run(["nvidia-smi"], check=True)
    if args.iterations < 1:
        p.error("iterations must be positive")
    if Path(args.product).name != args.product or args.product in ("", ".", ".."):
        p.error("invalid product")
    root = args.root / args.product
    report, names = _dataset_validation(root, root / "07_training/dataset")
    if report.get("schema") != "raw-gaussian-v1":
        raise RuntimeError("An existing valid V5 raw dataset is required")
    print(f"REUSE {len(names)} registered images; no extraction or COLMAP", flush=True)
    repo = Path(__file__).resolve().parents[1]
    env_dir = Path("/content/mouher-prebuilt-py310")
    env = dict(os.environ, PATH=str(env_dir / "bin") + os.pathsep + os.environ.get("PATH", ""),
               PYTHONUNBUFFERED="1", MPLBACKEND="Agg")
    if not (env_dir / "bin/python").is_file() or not (env_dir / ".mouher-ready-v1").is_file():
        subprocess.run(["bash", "scripts/train_prebuilt.sh", "--setup-only"], cwd=repo, check=True)
    cmd = [str(env_dir / "bin/python"), "-u", "-m", "mouher3d.training",
                    "--root", str(args.root), "--product", args.product,
                    "--profile", "high-quality", "--raw-all-frames", "--export",
                    "--iterations", str(args.iterations), "--heartbeat", "5"]
    if args.validation:
        cmd.append("--validation")
    subprocess.run(cmd, cwd=repo, env=env, check=True)

if __name__ == "__main__":
    main()
