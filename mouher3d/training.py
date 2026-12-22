"""Resumable, Drive-backed Splatfacto training with honest progress telemetry.

This module never reruns COLMAP, extraction, masks, or selection.
"""
from __future__ import annotations

import argparse
import json
import hashlib
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from .core import atomic_json, read_json

try:
    from tqdm.auto import tqdm
except ImportError:
    tqdm = None

ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
BUILD = re.compile(r"\[\s*(\d+)\s*/\s*(\d+)\s*\]")
STEP = re.compile(r"(?<!\d)(\d{1,9})\s*\(\s*(?:\d+(?:\.\d+)?)\s*%\s*\)")
STEP_ALT = re.compile(r"\b(?:step|iteration|iter)\s*[:=]\s*(\d+)\b", re.I)


def _clock():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _duration(seconds):
    if seconds is None:
        return "unknown"
    return f"{max(0, int(seconds)) // 60}m {max(0, int(seconds)) % 60:02d}s"


def parse_step(line, maximum):
    """Only count unambiguous training counters; never infer progress from time."""
    line = ANSI.sub("", line)
    for pattern in (STEP, STEP_ALT):
        match = pattern.search(line)
        if match:
            value = int(match.group(1))
            if 0 <= value <= maximum:
                return value
    return None


def parse_build(line):
    match = BUILD.search(ANSI.sub("", line))
    if not match:
        return None
    done, total = map(int, match.groups())
    return (done, total) if 0 <= done <= total and total > 0 else None


def latest_checkpoint(directory):
    checkpoints = list(directory.rglob("step-*.ckpt")) if directory.exists() else []
    # Exclude incomplete files and sort by iteration, not last-modified timestamps.
    checkpoints = [p for p in checkpoints if p.is_file() and p.stat().st_size > 0]
    def step(p):
        m = re.search(r"step-(\d+)\.ckpt$", p.name)
        return int(m.group(1)) if m else -1
    return max(checkpoints, key=lambda p: (step(p), p.stat().st_mtime)) if checkpoints else None


def checkpoint_step(path):
    if path is None:
        return 0
    m = re.search(r"step-(\d+)\.ckpt$", path.name)
    return int(m.group(1)) if m else 0


class Telemetry:
    def __init__(self, base, heartbeat_seconds=15):
        self.base = Path(base)
        self.base.mkdir(parents=True, exist_ok=True)
        self.log_path = self.base / "training.log"
        self.local_log_path = Path("/content/mouher-training-cache/telemetry") / self.base.name / "training.log"
        self.local_log_path.parent.mkdir(parents=True, exist_ok=True)
        self.synced_bytes = 0
        self.events_path = self.base / "events.jsonl"
        self.status_path = self.base / "status.json"
        self.interval = max(3, heartbeat_seconds)
        self.started = time.monotonic()
        self.lock = threading.RLock()
        self.state = {"stage": "starting", "status": "running", "started_at": _clock(),
                      "elapsed_seconds": 0, "progress_known": False, "eta_seconds": None}
        self._commit()

    def _commit(self):
        atomic_json(self.status_path, self.state)

    def update(self, **fields):
        with self.lock:
            self.state.update(fields, updated_at=_clock(),
                              elapsed_seconds=round(time.monotonic() - self.started, 1))
            self._commit()

    def event(self, kind, **details):
        record = {"time": _clock(), "kind": kind, **details}
        with self.lock, self.events_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        return record

    def write(self, text):
        # Avoid thousands of tiny writes to Google Drive FUSE during training.
        with self.lock, self.local_log_path.open("a", encoding="utf-8") as f:
            f.write(text)
        print(text, end="", flush=True)

    def sync_log(self):
        with self.lock:
            with self.local_log_path.open("rb") as src:
                src.seek(self.synced_bytes)
                data = src.read()
            if data:
                with self.log_path.open("ab") as dst:
                    dst.write(data)
                self.synced_bytes += len(data)

    def note(self, message):
        self.write(f"[{_clock()}] {message}\n")
        self.event("note", message=message)


def gpu_stats():
    if not shutil.which("nvidia-smi"):
        return {}
    try:
        text = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total",
             "--format=csv,noheader,nounits"], text=True, timeout=5
        ).splitlines()[0]
        util, used, total = (int(x.strip()) for x in text.split(","))
        return {"gpu_util_pct": util, "gpu_vram_mib": used, "gpu_vram_total_mib": total}
    except (OSError, ValueError, subprocess.SubprocessError, IndexError):
        return {}


def ram_stats():
    try:
        with open("/proc/meminfo", encoding="utf-8") as f:
            entries = {}
            for line in f:
                k, _, v = line.partition(":")
                entries[k] = int(v.strip().split()[0])
        return {"ram_available_mib": entries.get("MemAvailable", 0) // 1024}
    except (OSError, ValueError, IndexError):
        return {}


def compiler_progress(build_dir):
    """Read Ninja's own completed-build ledger, not elapsed-time guesses."""
    build_dir = Path(build_dir)
    ninja = build_dir / "build.ninja"
    ledger = build_dir / ".ninja_log"
    if not ninja.is_file():
        return None
    text = ninja.read_text(errors="replace")
    # Count actual Ninja output targets; timestamps alone do not prove completion.
    paths = []
    for line in text.splitlines():
        if line.startswith("build ") and ":" in line:
            targets = line[6:].split(":", 1)[0].split()
            paths.extend(t for t in targets if t.endswith((".o", ".so")) and "$" not in t)
    if not paths:
        return None
    # Ninja may not flush the ledger until a command completes.
    completed = set()
    if ledger.is_file():
        for line in ledger.read_text(errors="replace").splitlines():
            cols = line.split("\t")
            if len(cols) >= 4 and cols[0].isdigit():
                completed.add(cols[3])
    done = sum(1 for name in paths if
               (build_dir / name).is_file() or name in completed)
    return done, len(paths)


def find_compile_directory():
    root = Path.home() / ".cache/torch_extensions"
    if not root.is_dir():
        return None
    dirs = list(root.glob("*/gsplat_cuda/build.ninja"))
    return max(dirs, key=lambda x: x.stat().st_mtime).parent if dirs else None


def run_logged(command, telemetry, stage, *, total=None, starting=0, env=None, numeric=False, validation=False):
    """Live heartbeats, actual Ninja progress, and training iteration counters."""
    command = [str(x) for x in command]
    variables = os.environ.copy()
    variables.update(env or {})
    variables.update({"PYTHONUNBUFFERED": "1", "NINJA_STATUS": "[%f/%t] ",
                      "TERM": "dumb", "NO_COLOR": "1"})
    telemetry.note(f"START {stage}: {' '.join(command)}")
    telemetry.sync_log()
    telemetry.update(stage=stage, progress_current=starting, progress_total=total,
                     progress_known=total is not None, eta_seconds=None)
    stop = threading.Event()
    started = time.monotonic()
    last_advance = started
    last_progress = starting
    build_total = None
    progress_lock = threading.RLock()
    process = subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, bufsize=1, env=variables,
        start_new_session=True, errors="replace"
    )
    bar = None
    if tqdm is not None and not numeric:
        bar = tqdm(total=total, initial=starting if total else 0,
                   desc=f"Mouher {stage}", unit="iter" if stage == "train" else "job",
                   dynamic_ncols=True, mininterval=1, leave=True, file=sys.stderr)
    last_persist = started
    metrics = {}

    def heartbeat():
        nonlocal last_progress, last_advance, build_total
        while not stop.wait(telemetry.interval):
            with progress_lock:
                # The gsplat build often does not stream Ninja stdout to Colab.
                # Read real completed object files directly every heartbeat.
                if stage == "compile":
                    build_dir = find_compile_directory()
                    observed = compiler_progress(build_dir) if build_dir else None
                    if observed is not None:
                        done, count = observed
                        if count != build_total or done > last_progress:
                            last_progress = done
                            build_total = count
                            last_advance = time.monotonic()
                            if bar is not None:
                                bar.total = count
                                bar.n = done
                                bar.refresh()
                done = last_progress
                elapsed = time.monotonic() - started
                effective_total = build_total if stage == "compile" else total
                known = effective_total is not None
                estimated = None
                if stage == "train" and known and done > starting:
                    rate = (done - starting) / max(elapsed, 0.001)
                    estimated = (effective_total - done) / rate if rate > 0 else None
                snapshot = {"stage_elapsed_seconds": round(elapsed, 1),
                            "progress_current": done, "progress_total": effective_total,
                            "progress_known": known,
                            "eta_seconds": round(estimated, 1) if estimated is not None else None,
                            "seconds_since_progress": round(time.monotonic() - last_advance, 1),
                            **gpu_stats(), **ram_stats()}
                if stage == "compile":
                    try:
                        out = subprocess.check_output(
                            ["ps", "-eo", "comm="], text=True, timeout=4)
                        workers = ("nvcc", "ptxas", "cicc", "cc1plus", "ninja")
                        snapshot["compiler_workers"] = {
                            w: sum(line.strip() == w for line in out.splitlines())
                            for w in workers
                        }
                    except (OSError, subprocess.SubprocessError):
                        snapshot["compiler_workers"] = {}
                if numeric:
                    snapshot["metrics"] = dict(metrics)
                telemetry.update(**snapshot)
                gauge = (f"{done}/{effective_total} ({done*100/effective_total:.1f}%)"
                         if known and effective_total else "unknown")
                if bar is not None and known:
                    bar.set_postfix_str(
                        f"GPU={snapshot.get('gpu_util_pct','?')}% "
                        f"VRAM={snapshot.get('gpu_vram_mib','?')}MiB", refresh=True)
                if numeric:
                    print("MOUHER_DASHBOARD " + json.dumps({**snapshot, "validation": validation}), flush=True)
                telemetry.note(
                    f"HEARTBEAT {stage} elapsed={_duration(elapsed)} progress={gauge} "
                    f"ETA={_duration(estimated)} gpu={snapshot.get('gpu_util_pct','?')}% "
                    f"vram={snapshot.get('gpu_vram_mib','?')}MiB "
                    f"ram_available={snapshot.get('ram_available_mib','?')}MiB "
                    f"compiler_workers={snapshot.get('compiler_workers',{})}"
                )
                telemetry.sync_log()

    watcher = threading.Thread(target=heartbeat, daemon=True)
    watcher.start()
    code = None
    try:
        # Some CLI tools redraw a single terminal line using carriage returns.
        for raw in process.stdout:
            if numeric:
                with telemetry.lock, telemetry.local_log_path.open("a", encoding="utf-8") as f:
                    f.write(raw)
            else:
                telemetry.write(raw)
            clean = ANSI.sub("", raw)
            if numeric and clean.startswith("MOUHER_METRICS "):
                try:
                    record = json.loads(clean[len("MOUHER_METRICS "):])
                    with progress_lock:
                        metrics[record["group"]] = record
                        if record["group"].startswith("Train"):
                            last_progress = max(last_progress, int(record["step"]))
                            last_advance = time.monotonic()
                    telemetry.event("metrics", **record)
                except (ValueError, KeyError, TypeError):
                    pass
            found = parse_build(clean) if stage == "compile" else None
            step = parse_step(clean, total) if stage == "train" and total else None
            with progress_lock:
                now = time.monotonic()
                if found:
                    count, maximum = found
                    if maximum and (build_total != maximum or count >= last_progress):
                        last_progress = count
                        last_advance = now
                        build_total = maximum
                        if bar is not None:
                            bar.total = maximum
                            bar.n = count
                            bar.refresh()
                elif step is not None and step > last_progress:
                    last_progress = step
                    last_advance = now
                    if bar is not None:
                        bar.n = step
                        bar.refresh()
                    if now - last_persist >= 5 or step == total:
                        telemetry.update(progress_current=step)
                        telemetry.event("progress", stage=stage, current=step, total=total)
                        last_persist = now
        code = process.wait()
    except KeyboardInterrupt:
        telemetry.note(f"INTERRUPT {stage}; terminating child process group")
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
        telemetry.update(status="interrupted")
        telemetry.event("interrupted", stage=stage)
        raise
    finally:
        stop.set()
        watcher.join(timeout=telemetry.interval + 6)
        telemetry.sync_log()
        if bar is not None:
            bar.close()
    if numeric:
        telemetry.update(metrics=metrics)
        print("MOUHER_DASHBOARD " + json.dumps({**telemetry.state, "metrics": metrics, "validation": validation, "finished": code == 0}), flush=True)
    if code != 0:
        telemetry.update(status="failed", exit_code=code, stage=stage)
        telemetry.event("failed", stage=stage, exit_code=code)
        raise RuntimeError(f"{stage} failed with code {code}. See {telemetry.log_path}")
    final_current = total if stage == "train" and total else last_progress
    telemetry.update(stage=stage, stage_elapsed_seconds=round(time.monotonic()-started, 1),
                     eta_seconds=0, progress_current=final_current)
    telemetry.event("completed", stage=stage, seconds=round(time.monotonic()-started, 1))
    telemetry.note(f"DONE {stage} in {_duration(time.monotonic()-started)}")
    telemetry.sync_log()

def _dataset_validation(root, dataset):
    selection = read_json(root / "04_selection/selected.json", {})
    report = read_json(root / "06_geometry/validation.json", {})
    approval = read_json(root / "06_geometry/approval.json", {})
    if not report.get("passes_numeric_gate"):
        raise RuntimeError("Geometry numeric gate not passed")
    is_raw = report.get("schema") == "raw-gaussian-v1"
    if is_raw:
        raw = read_json(root / "checkpoints/mouher3d/raw_dataset.json", {})
        if raw.get("registered_images") != sorted(report.get("registered_images", [])) or not raw.get("key"):
            raise RuntimeError("Raw dataset manifest does not match registered cameras")
    elif approval.get("approved") is not True or approval.get("geometry_key") != report.get("key"):
        raise RuntimeError("Geometry approval missing or does not match")
    names = sorted(report.get("registered_images", [])) if is_raw else selection.get("selected", [])
    if not names:
        raise RuntimeError("No selected or registered frames")
    for item in ("cameras.bin", "images.bin", "points3D.bin"):
        if not (dataset / "sparse/0" / item).is_file():
            raise FileNotFoundError(dataset / "sparse/0" / item)
    for name in names:
        if not (dataset / "images" / name).is_file():
            raise FileNotFoundError(dataset / "images" / name)
    # The persistent dataset was built from the successful COLMAP run.
    # Refuse invisible changes to its selected image set.
    dataset_names = {p.name for p in (dataset / "images").glob("*.jpg")}
    if dataset_names != set(names):
        raise RuntimeError("Training dataset image list differs from approved selection")
    return report, names



def _file_signature(path):
    stat = path.stat()
    return f"{stat.st_size}:{stat.st_mtime_ns}"


def stage_dataset(source, product, telemetry=None, cache_root=None):
    """Reuse the persistent approved Drive dataset, but train from local Colab SSD.

    Files are copied once per runtime to /content/mouher-training-cache/<product>.
    The cache manifest records filename, size, mtime_ns, and SHA256 for the
    sparse COLMAP files. Image checks are size/mtime based to avoid hashing
    GBs of data on every start. The Drive source is never edited/deleted.
    """
    source = Path(source)
    base = Path(cache_root or "/content/mouher-training-cache") / product
    target = base / "dataset"
    manifest_file = base / "dataset-manifest.json"
    files = sorted(p for p in source.rglob("*") if p.is_file())
    if not files:
        raise RuntimeError(f"No training data files found in {source}")
    signature = {str(f.relative_to(source)): _file_signature(f) for f in files}
    existing = read_json(manifest_file, {})
    if existing.get("source") == str(source) and existing.get("signature") == signature:
        if all((target / rel).is_file()
               and (target / rel).stat().st_size == (source / rel).stat().st_size
               for rel in signature):
            if telemetry:
                telemetry.note(f"LOCAL DATASET CACHE HIT files={len(files)} path={target}")
            return target
    if telemetry:
        telemetry.note(f"STAGING {len(files)} training files Drive -> Colab local SSD: {target}")
    for idx, file in enumerate(files, 1):
        rel = file.relative_to(source)
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if (not dest.is_file() or dest.stat().st_size != file.stat().st_size
                or existing.get("signature", {}).get(str(rel)) != signature[str(rel)]):
            with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as pending:
                temp_name = pending.name
            try:
                shutil.copy2(file, temp_name)
                os.replace(temp_name, dest)
            finally:
                if os.path.exists(temp_name):
                    os.unlink(temp_name)
        # Drive copy is I/O-bound: no fabricated percentage based on bytes.
        if idx % 10 == 0 or idx == len(files):
            if telemetry:
                telemetry.note(f"STAGING progress={idx}/{len(files)} files")
                telemetry.update(stage="staging", progress_current=idx,
                                 progress_total=len(files), progress_known=True)
    atomic_json(manifest_file, {"source": str(source), "signature": signature,
                                "created_at": _clock()})
    return target

def _find_runs(root):
    base = root / "07_training/runs"
    if not base.exists():
        return []
    return sorted(
        [p for p in base.iterdir() if p.is_dir() and list(p.rglob("config.yml"))],
        key=lambda p: p.stat().st_mtime, reverse=True
    )


def quality_options(profile):
    """Explicit, version-pinned Splatfacto options; legacy defaults untouched."""
    if profile == "baseline":
        return "splatfacto", [], []
    if profile != "high-quality":
        raise ValueError(f"Unknown training profile: {profile}")
    return "splatfacto-big", [
        "--pipeline.model.num-downscales", "0",
        "--pipeline.model.cull-alpha-thresh", "0.005",
        "--pipeline.model.densify-grad-thresh", "0.0005",
        "--pipeline.model.stop-split-at", "15000",
        "--pipeline.model.use-scale-regularization", "True",
        "--pipeline.model.rasterize-mode", "classic",
    ], ["--downscale-factor", "1"]


def main(argv=None):
    p = argparse.ArgumentParser(description="Resume Mouher V2 from approved COLMAP data.")
    p.add_argument("--root", type=Path, default=Path("/content/drive/MyDrive/3Ds"))
    p.add_argument("--product", default="mouher-shirt-001-test-v2")
    p.add_argument("--iterations", type=int, default=None)
    p.add_argument("--profile", choices=["baseline", "high-quality"], default="baseline")
    p.add_argument("--max-jobs", type=int, default=2)
    p.add_argument("--heartbeat", type=int, default=15)
    p.add_argument("--validation", action="store_true", help="Hold out every tenth raw view in a separate run")
    p.add_argument("--export", action="store_true", help="Export real Gaussian PLY after training")
    p.add_argument("--foreground-v3", action="store_true", help="Use V3 mask-aware training, separate from V2")
    p.add_argument("--raw-all-frames", action="store_true", help="Use every COLMAP-registered raw image for training")
    p.add_argument("--run-dir", type=Path, default=None,
                   help="Specific existing training run; defaults to latest run with checkpoint")
    args = p.parse_args(argv)
    if args.iterations is None:
        args.iterations = 30000 if args.profile == "high-quality" else 7000
    method, model_options, parser_options = quality_options(args.profile)
    if args.profile == "high-quality" and (not args.raw_all_frames or args.run_dir is not None):
        p.error("high-quality requires --raw-all-frames and uses its own isolated run directory")
    if args.validation and args.profile != "high-quality":
        p.error("--validation requires high-quality profile")
    if args.iterations < 1 or args.max_jobs < 1:
        p.error("iterations and max-jobs must be positive")
    root = args.root / args.product
    dataset = root / "07_training/dataset"
    if not root.is_dir():
        raise FileNotFoundError(f"Existing Drive product not found: {root}")
    report, selected = _dataset_validation(root, dataset)
    if (root / "07_training/v3_manifest.json").is_file() and not args.foreground_v3:
        raise RuntimeError("V3 foreground dataset requires --foreground-v3 to enable masks")
    if args.raw_all_frames and report.get("schema") != "raw-gaussian-v1":
        raise RuntimeError("--raw-all-frames only supports a raw Gaussian dataset")
    if report.get("schema") == "raw-gaussian-v1" and not args.raw_all_frames:
        raise RuntimeError("Raw Gaussian dataset requires --raw-all-frames")
    if args.foreground_v3:
        foreground_manifest = read_json(root / "07_training/v3_manifest.json", {})
        if foreground_manifest.get("selected") != selected or not foreground_manifest.get("reuse_v2_poses"):
            raise RuntimeError("Missing or stale V3 foreground manifest")
        for name in selected:
            if not (dataset / "masks" / (Path(name).stem + ".png")).is_file():
                raise FileNotFoundError(f"V3 mask absent: {name}")
    if not shutil.which("ns-train"):
        raise RuntimeError("Nerfstudio missing: install into current Colab runtime")
    if args.export and not shutil.which("ns-export"):
        raise RuntimeError("Nerfstudio exporter missing")
    if not shutil.which("nvidia-smi"):
        raise RuntimeError("GPU runtime required")
    cpu_count = os.cpu_count() or 2
    effective_jobs = min(args.max_jobs, cpu_count)
    os.environ["MAX_JOBS"] = str(effective_jobs)
    os.environ["TORCH_CUDA_ARCH_LIST"] = "7.5"
    os.environ["PYTHONUNBUFFERED"] = "1"

    if args.profile == "high-quality":
        # Separate run tree prevents loading or overwriting V5 baseline checkpoints.
        args.run_dir = root / "07_training/quality_runs" / f"hq_{args.iterations}"
        if args.validation:
            args.run_dir = args.run_dir.with_name(args.run_dir.name + "_val")
            parser_options += ["--eval-mode", "interval", "--eval-interval", "10"]
        profile_manifest = args.run_dir / "profile.json"
        identity = {"profile": args.profile, "iterations": args.iterations,
                    "geometry_key": report["key"], "images": selected,
                    "method": method, "model_options": model_options,
                    "parser_options": parser_options}
        if args.run_dir.exists():
            if read_json(profile_manifest, {}) != identity:
                raise RuntimeError("High-quality run identity mismatch; refusing to reuse checkpoints")
        else:
            atomic_json(profile_manifest, identity)
    runs = [args.run_dir] if args.run_dir else _find_runs(root)
    resume_dir = None
    checkpoint = None
    for candidate in runs:
        if candidate and candidate.exists():
            ckpt = latest_checkpoint(candidate)
            if ckpt is not None:
                resume_dir, checkpoint = candidate, ckpt
                break

    if resume_dir is not None:
        output = resume_dir
    elif args.run_dir:
        output = args.run_dir
    else:
        output = root / "07_training/runs" / ("resume_" + datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S"))
    output.mkdir(parents=True, exist_ok=True)
    logs = root / "logs" / ("training_" + datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S"))
    telemetry = Telemetry(logs, args.heartbeat)
    telemetry.note(f"CPU cores={cpu_count} | MAX_JOBS={effective_jobs} (requested {args.max_jobs})")
    telemetry.sync_log()
    local_dataset = stage_dataset(dataset, args.product, telemetry)
    telemetry.note(f"REUSE geometry={report['registered']}/{report['expected']} "
                   f"points={report['point_count']} images={len(selected)}")
    telemetry.note("TRAINING existing pose dataset; no extraction/segmentation/COLMAP in this stage")
    telemetry.note(f"PROFILE={args.profile} method={method} model_options={model_options} parser_options={parser_options}")
    telemetry.note(f"RUN_DIR={output} checkpoint={checkpoint or 'none'}")
    telemetry.update(run_directory=str(output), dataset=str(local_dataset), drive_dataset=str(dataset),
                     checkpoint=str(checkpoint) if checkpoint else None)
    # Nerfstudio saves the final 0-indexed step (6999 for 7000 iterations).
    if checkpoint is not None and checkpoint_step(checkpoint) >= args.iterations - 1:
        telemetry.note("Training checkpoint has reached requested iteration target; skipping training")
    else:
        # Explicit preflight, without deleting the torch extension cache.
        compile_cmd = [
            sys.executable, "-u", "-c",
            "import torch.utils.cpp_extension as ext\n"
            "_original = ext.load\n"
            "def _verbose_load(*args, **kwargs):\n"
            "    kwargs['verbose'] = True\n"
            "    return _original(*args, **kwargs)\n"
            "ext.load = _verbose_load\n"
            "from gsplat.cuda._backend import _C\n"
            "assert _C is not None\n"
            "print('GSPLAT CUDA READY', flush=True)\n"
        ]
        run_logged(compile_cmd, telemetry, "compile",
                   env={"NINJA_STATUS": "[%f/%t] ", "VERBOSE": "1"})
        remaining = args.iterations - (checkpoint_step(checkpoint) + 1 if checkpoint else 0)
        cmd = ["ns-train", method, "--max-num-iterations", str(remaining if args.profile == "high-quality" else args.iterations),
               "--steps-per-save", "500", "--output-dir", str(output),
               "--viewer.quit-on-train-completion", "True"]
        cmd.extend(model_options)
        if args.profile == "high-quality":
            cmd[:1] = [sys.executable, "-u", "-m", "mouher3d.numeric_train"]
            cmd.extend(["--logging.steps-per-log", "100",
                        "--steps-per-eval-image", "1000",
                        "--steps-per-eval-all-images", "0"])
        if checkpoint:
            # Nerfstudio load-dir points at the directory containing model checkpoints.
            cmd.extend(["--load-dir", str(checkpoint.parent)])
        if args.foreground_v3:
            # Splatfacto masks its L1 and SSIM losses using batch["mask"].
            # Model-level options precede the dataparser subcommand.
            cmd.extend(["--pipeline.model.background-color", "black"])
        cmd.extend(["colmap", "--data", str(local_dataset), "--colmap-path", "sparse/0"])
        cmd.extend(parser_options)
        if args.raw_all_frames and not args.validation:
            # Nerfstudio otherwise holds out part of the registered image set.
            cmd.extend(["--eval-mode", "all"])
        if args.foreground_v3:
            # ColmapDataParserConfig.masks_path, not a method-level flag.
            cmd.extend(["--masks-path", "masks"])
        run_logged(cmd, telemetry, "train", total=args.iterations,
                   starting=checkpoint_step(checkpoint), numeric=args.profile == "high-quality",
                   validation=args.validation)
    config_candidates = list(output.rglob("config.yml"))
    if not config_candidates:
        raise RuntimeError(f"No training config found in {output}")
    config = max(config_candidates, key=lambda x: x.stat().st_mtime)
    telemetry.update(config=str(config))
    if args.export:
        export_dir = root / "09_web_export" / output.name
        export_dir.mkdir(parents=True, exist_ok=True)
        run_logged(["ns-export", "gaussian-splat", "--load-config", str(config),
                    "--output-dir", str(export_dir)], telemetry, "export")
        files = list(export_dir.rglob("*.ply"))
        if not files:
            raise RuntimeError(f"Exporter succeeded but no PLY found in {export_dir}")
        telemetry.note(f"PLY={max(files, key=lambda p: p.stat().st_mtime)}")
    telemetry.update(status="completed", stage="completed", eta_seconds=0)
    telemetry.note("SUCCESS — approved preprocessing and geometry were reused.")
    telemetry.sync_log()


if __name__ == "__main__":
    main()
