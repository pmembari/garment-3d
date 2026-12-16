"""Single-entrypoint CPU/GPU phase controller with durable Drive checkpoints.

Colab runtime type must be changed manually. The orchestrator returns 0 when
waiting for another runtime and never restarts successful V2 processing.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import pathlib
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass

from .core import atomic_json, read_json

ROOT = pathlib.Path("/content/drive/MyDrive/3Ds")
SCHEMA = "v3-runtime-phases-1"

@dataclass(frozen=True)
class Runtime:
    gpu: bool
    name: str

def runtime_kind():
    """Detect usable NVIDIA GPU without importing CUDA/PyTorch on CPU runtime."""
    if not shutil.which("nvidia-smi"):
        return Runtime(False, "CPU (nvidia-smi unavailable)")
    try:
        p = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
                           capture_output=True, text=True, timeout=6)
        name = p.stdout.strip().splitlines()[0] if p.returncode == 0 and p.stdout.strip() else ""
        return Runtime(bool(name), name if name else "CPU (GPU unavailable)")
    except (OSError, subprocess.SubprocessError):
        return Runtime(False, "CPU (GPU unavailable)")

def _file_ok(path):
    path = pathlib.Path(path)
    return path.is_file() and path.stat().st_size > 0

def _source_signature(src):
    chosen = read_json(src / "04_selection/selected.json", {})
    validation = read_json(src / "06_geometry/validation.json", {})
    approval = read_json(src / "06_geometry/approval.json", {})
    names = chosen.get("selected", [])
    if not names or not validation.get("passes_numeric_gate"):
        raise RuntimeError("Missing or invalid approved source geometry")
    if approval.get("approved") is not True or approval.get("geometry_key") != validation.get("key"):
        raise RuntimeError("Source geometry is not approved")
    for name in names:
        if not _file_ok(src / "05_export/input" / name) or not _file_ok(src / "05_export/masks" / (name + ".png")):
            raise RuntimeError("Selected source RGB or mask missing: " + name)
    packed = json.dumps([str(src), chosen.get("key"), names, validation.get("key")], sort_keys=True)
    return hashlib.sha256(packed.encode("utf-8")).hexdigest(), names, validation

def _face_valid(src, dest, chosen):
    report = read_json(dest / "08_evaluation/face_landmarks.json", {})
    return (report.get("schema") == "face-qa-v3.1"
            and report.get("source") == str(src)
            and report.get("selected") == chosen
            and set(report.get("frames", {})) == set(chosen))

def _dataset_valid(src, dest, chosen, validation):
    data = dest / "07_training/dataset"
    metadata = read_json(dest / "07_training/v3_manifest.json", {})
    if not (metadata.get("source_product") == src.name and metadata.get("selected") == chosen
            and metadata.get("geometry_key") == validation.get("key")
            and metadata.get("mask_count") == len(chosen)):
        return False
    if not all(_file_ok(data / "images" / n)
               and _file_ok(data / "masks" / (pathlib.Path(n).stem + ".png"))
               for n in chosen):
        return False
    return all(_file_ok(data / "sparse/0" / n)
               for n in ("cameras.bin", "images.bin", "points3D.bin"))

def _latest_ply(dest):
    folder = dest / "09_web_export"
    files = list(folder.rglob("splat.ply")) if folder.is_dir() else []
    return max(files, key=lambda x: x.stat().st_mtime) if files else None

def _state_file(dest):
    return dest / "checkpoints/mouher3d/runtime_v3.json"

def _save(dest, signature, stage, status, runtime, **details):
    path = _state_file(dest)
    existing = read_json(path, {})
    history = existing.get("history", []) if existing.get("source_signature") == signature else []
    history.append({"time": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                    "stage": stage, "status": status, "runtime": runtime.name, **details})
    atomic_json(path, {
        "schema": SCHEMA, "source_signature": signature, "stage": stage,
        "status": status, "runtime": runtime.name, "history": history[-100:], **details
    })

def _run(command, cwd):
    print("COMMAND:", " ".join(map(str, command)), flush=True)
    started = time.monotonic()
    process = subprocess.Popen([str(x) for x in command], cwd=cwd,
        stdout=None, stderr=None, start_new_session=True,
        env={**os.environ, "PYTHONUNBUFFERED": "1"})
    try:
        code = process.wait()
    except KeyboardInterrupt:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
        raise
    if code:
        raise RuntimeError(f"Command exited {code}: {' '.join(map(str, command))}")
    print(f"DONE after {time.monotonic() - started:.1f}s", flush=True)

def _python(repo):
    return pathlib.Path("/content/mouher-prebuilt-py310/bin/python")

def _cleanup_ready(dest):
    ply = _latest_ply(dest)
    if ply is None or not _file_ok(ply):
        return False
    clean = ply.with_name("splat_clean.ply")
    report = dest / "08_evaluation" / (ply.parent.name + "_ply_qa.json")
    record = read_json(report, {})
    return (_file_ok(clean) and record.get("original") == str(ply)
            and record.get("cleaned") == str(clean)
            and record.get("gaussians_input", 0) > 0)

def run(args):
    repo = pathlib.Path(__file__).resolve().parents[1]
    for label in (args.source, args.product):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", label) or ".." in label:
            raise ValueError(f"Unsafe product directory name: {label!r}")
    src = args.root / args.source
    dest = args.root / args.product
    if args.product == args.source:
        raise ValueError("Source and destination products cannot match")
    sig, chosen, validation = _source_signature(src)
    rt = runtime_kind()
    print(f"RUNTIME: {rt.name}; gpu={rt.gpu}", flush=True)
    print(f"DATA: source={src}; destination={dest}; approved images={len(chosen)}", flush=True)
    dest.mkdir(parents=True, exist_ok=True)
    state = read_json(_state_file(dest), {})
    if state.get("source_signature") not in (None, sig):
        raise RuntimeError("Existing V3 checkpoint belongs to a different source. Use another V3_PRODUCT.")
    if state.get("schema") not in (None, SCHEMA):
        raise RuntimeError("Unknown runtime checkpoint schema")
    face = _face_valid(src, dest, chosen)
    prepared = _dataset_valid(src, dest, chosen, validation)
    exported = _latest_ply(dest)
    if rt.gpu and (not face or not prepared):
        _save(dest, sig, "cpu_preparation", "waiting_for_cpu", rt,
              next_action="Switch to CPU Runtime, run same command; return to GPU after CPU prep")
        print("WAITING FOR CPU: Face QA / foreground preparation is CPU-only. "
              "Change runtime to CPU and rerun this command to avoid wasting GPU quota.", flush=True)
        return 0
    print(f"CHECKPOINTS: face={face} dataset={prepared} export={bool(exported and _file_ok(exported))} "
          f"cleanup={_cleanup_ready(dest)}", flush=True)

    def perform(stage, command):
        _save(dest, sig, stage, "running", rt)
        try:
            _run(command, repo)
        except BaseException as ex:
            _save(dest, sig, stage, "failed", rt, error=str(ex))
            raise
        _save(dest, sig, stage, "completed", rt)

    if not face:
        perform("face_qa", ["bash", "scripts/face_qa_v3.sh",
                             "--root", args.root, "--source", args.source, "--product", args.product])
        if not _face_valid(src, dest, chosen):
            raise RuntimeError("Face QA completed without valid files")
    else:
        print("[SKIP] Existing complete Face QA", flush=True)

    if not prepared:
        if not rt.gpu:
            print("[CPU] Installing isolated prep dependencies if missing", flush=True)
            perform("prepare_env", ["bash", "scripts/setup_v3_cpu.sh"])
            cpu_python = pathlib.Path("/content/mouher-face-py310/bin/python")
            perform("foreground", [cpu_python, "-u", "-m", "mouher3d.v3",
                                    "--root", args.root, "--source", args.source,
                                    "--product", args.product])
        else:
            print("[GPU] Preparing foreground before training (CPU work in GPU runtime)", flush=True)
            cpu_python = pathlib.Path("/content/mouher-face-py310/bin/python")
            if not cpu_python.is_file():
                perform("prepare_env", ["bash", "scripts/setup_v3_cpu.sh"])
            perform("foreground", [cpu_python, "-u", "-m", "mouher3d.v3",
                                    "--root", args.root, "--source", args.source,
                                    "--product", args.product])
        prepared = _dataset_valid(src, dest, chosen, validation)
        if not prepared:
            raise RuntimeError("Foreground dataset still incomplete after preparation")
    else:
        print("[SKIP] Foreground dataset already valid", flush=True)

    exported = _latest_ply(dest)
    if not (exported and _file_ok(exported)):
        if not rt.gpu:
            _save(dest, sig, "train", "waiting_for_gpu", rt, next_action="Switch Colab to GPU runtime and rerun same command")
            print("WAITING FOR GPU: CPU preparation completed. Switch Runtime > Change runtime type > GPU, "
                  "then rerun exactly the same command. Drive checkpoints are preserved.", flush=True)
            return 0
        env_py = _python(repo)
        if not env_py.is_file() or not pathlib.Path("/content/mouher-prebuilt-py310/.mouher-ready-v1").is_file():
            perform("gpu_environment", ["bash", "scripts/train_prebuilt.sh", "--setup-only"])
        perform("train_export", [env_py, "-u", "-m", "mouher3d.training",
                                 "--root", args.root, "--product", args.product,
                                 "--iterations", args.iterations, "--max-jobs", args.max_jobs,
                                 "--heartbeat", args.heartbeat, "--export", "--foreground-v3"])
        exported = _latest_ply(dest)
        if not exported or not _file_ok(exported):
            raise RuntimeError("Training returned success but no Gaussian PLY was exported")
    else:
        print("[SKIP] Existing Gaussian PLY found, will not retrain", flush=True)

    if not _cleanup_ready(dest) and rt.gpu:
        _save(dest, sig, "cleanup", "waiting_for_cpu", rt,
              next_action="Switch Colab to CPU runtime and rerun same command")
        print("WAITING FOR CPU: Gaussian training/export is complete. Switch Runtime > Change runtime type > CPU "
              "and rerun the same command for PLY cleanup. No training will be repeated.", flush=True)
        return 0

    if not _cleanup_ready(dest):
        cleanup_python = pathlib.Path("/content/mouher-face-py310/bin/python")
        # scipy + plyfile installed in isolated CPU environment; never touch CUDA environment.
        if not cleanup_python.is_file():
            perform("prepare_env", ["bash", "scripts/setup_v3_cpu.sh"])
        perform("cleanup", [cleanup_python, "-u", "-m", "mouher3d.refinement",
                            "--root", args.root, "--product", args.product])
        if not _cleanup_ready(dest):
            raise RuntimeError("Cleanup command succeeded without a valid output")
    else:
        print("[SKIP] Cleanup already complete", flush=True)

    _save(dest, sig, "completed", "completed", rt,
          exported_ply=str(exported), cleaned_ply=str(exported.with_name("splat_clean.ply")))
    print("V3 SUCCESS: all stages complete; V2 source and checkpoint remain untouched.", flush=True)
    return 0

def main(argv=None):
    parser = argparse.ArgumentParser(description="Run V3 across CPU/GPU Colab runtimes")
    parser.add_argument("--root", type=pathlib.Path, default=ROOT)
    parser.add_argument("--source", default=os.environ.get("SOURCE_PRODUCT", "mouher-shirt-001-test-v2"))
    parser.add_argument("--product", default=os.environ.get("V3_PRODUCT", "mouher-shirt-001-test-v3"))
    parser.add_argument("--iterations", type=int, default=7000)
    parser.add_argument("--max-jobs", type=int, default=2)
    parser.add_argument("--heartbeat", type=int, default=15)
    args = parser.parse_args(argv)
    try:
        return run(args)
    except Exception as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
