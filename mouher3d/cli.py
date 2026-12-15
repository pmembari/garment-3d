"""CLI for a stage-based 3D research pipeline. Designed for Colab + Google Drive."""
import argparse
import json
from pathlib import Path

from .core import Settings, Workspace


def get_args():
    parser = argparse.ArgumentParser(description="Mouher staged reconstruction")
    parser.add_argument("stage", choices=("status", "frames", "masks", "select", "geometry", "train"))
    parser.add_argument("--root", type=Path, default=Path("/content/drive/MyDrive/3Ds"))
    parser.add_argument("--product", default="mouher-shirt-001")
    parser.add_argument("--fps", type=float, default=10)
    parser.add_argument("--target", type=int, default=64)
    parser.add_argument("--chunk", type=int, default=32)
    parser.add_argument("--run-mode", choices=("auto", "ask", "force"), default="auto")
    parser.add_argument("--sam-weights", type=Path, default=None)
    parser.add_argument("--reject", default="", help="Comma-separated frame indices")
    parser.add_argument("--manual-boxes", type=Path, default=None)
    parser.add_argument("--box-padding", type=float, default=0.0, help="Expand YOLO detection for SAM2 (V3)")
    parser.add_argument("--smart-select", action="store_true", help="Silhouette and sharpness quality in temporal bins (V3)")
    parser.add_argument("--iterations", type=int, default=7000)
    parser.add_argument("--max-jobs", type=int, default=3, help="CUDA compilation parallel jobs")
    parser.add_argument("--heartbeat", type=int, default=15, help="Telemetry interval in seconds")
    parser.add_argument("--export", action="store_true", help="Export trained Gaussian PLY")
    parser.add_argument("--run-dir", type=Path, default=None, help="Existing run directory to resume")
    return parser.parse_args()


def main():
    args = get_args()
    ws = Workspace(Settings(
        root=args.root, product=args.product,
        fps=args.fps, target=args.target,
        chunk=args.chunk, run_mode=args.run_mode
    ))
    if args.stage == "status":
        for path in sorted(ws.checkpoint_dir.glob("*.json")):
            from .core import read_json
            manifest = read_json(path, {})
            print(f"{path.stem:20} {manifest.get('status', 'invalid'):12} {manifest.get('key', '')[:12]}")
        return
    if args.stage == "train":
        from .training import main as train_main
        training_args = ["--root", str(args.root), "--product", args.product,
                         "--iterations", str(args.iterations), "--max-jobs", str(args.max_jobs),
                         "--heartbeat", str(args.heartbeat)]
        if args.export:
            training_args.append("--export")
        if args.run_dir is not None:
            training_args.extend(["--run-dir", str(args.run_dir)])
        train_main(training_args)
        return
    from .core import read_json
    from .preprocess import extract, score_select_export, segment
    if args.stage == "frames":
        frames = extract(ws)
        print(f"Frames ready: {len(frames)}")
    elif args.stage == "masks":
        frames = extract(ws)
        weights = args.sam_weights or ws.root / "checkpoints" / "sam2.1_hiera_small.pt"
        boxes = read_json(args.manual_boxes, {}) if args.manual_boxes else {}
        segment(ws, frames, weights, manual_boxes=boxes, box_padding=args.box_padding)
    elif args.stage == "select":
        frames = extract(ws)
        rejected = [int(x) for x in args.reject.split(",") if x.strip()]
        selected = score_select_export(ws, frames, reject=rejected, smart=args.smart_select)
        print(f"Selected {len(selected)} frames")
    elif args.stage == "geometry":
        from .geometry import reconstruct
        print(json.dumps(reconstruct(ws), indent=2))


if __name__ == "__main__":
    main()
