"""V4 incremental, cost-aware CPU/GPU orchestrator with safe Drive resume.

Run the exact same entrypoint in Colab after each manual runtime switch.
Source V2 artifacts are strictly read-only; a fresh dense product needs a new,
explicitly approved COLMAP reconstruction before foreground training.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from .core import atomic_json, file_sha256, fingerprint, read_json, valid_image
from .runtime_v3 import runtime_kind

ROOT = Path("/content/drive/MyDrive/3Ds")
SCHEMA = "v4-runtime-1"


def _safe(value):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", value) or ".." in value:
        raise ValueError(f"Unsafe product name {value!r}")
    return value


def _run(command, repo):
    command = [str(x) for x in command]
    print("COMMAND: " + " ".join(command), flush=True)
    begun = time.monotonic()
    proc = subprocess.Popen(command, cwd=repo, start_new_session=True,
                            env={**os.environ, "PYTHONUNBUFFERED":"1"})
    try:
        code = proc.wait()
    except KeyboardInterrupt:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
        raise
    if code != 0:
        raise RuntimeError(f"Command failed ({code}): {' '.join(command)}")
    print(f"DONE: {time.monotonic()-begun:.1f}s", flush=True)


def _state(dest, stage, status, **more):
    file = dest/"checkpoints/mouher3d/runtime_v4.json"
    previous = read_json(file,{})
    history = previous.get("history",[])
    from datetime import datetime, timezone
    history.append({"utc":datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "stage":stage,"status":status,**more})
    atomic_json(file,{"schema":SCHEMA,"stage":stage,"status":status,
                      "history":history[-100:],**more})


def _cpu_python(repo):
    py = Path("/content/mouher-face-py310/bin/python")
    if not py.is_file():
        _run(["bash","scripts/setup_v3_cpu.sh"],repo)
    return py


def _gpu_ready():
    try:
        import torch
        return torch.cuda.is_available()
    except ImportError:
        return False


def plan_valid(root, source, product, source_fps, dense_fps, target, new_budget):
    src, dest = Path(root)/source, Path(root)/product
    plan = read_json(dest/"07_training/v4_plan.json",{})
    if plan.get("schema") != "v4-reuse-1":
        return False
    manifest = read_json(src/"checkpoints/mouher3d/frames.json",{})
    original_sha = manifest.get("source_sha256")
    video = src/"00_source/input.mp4"
    if not original_sha or not video.is_file() or file_sha256(video)!=original_sha:
        raise RuntimeError("Approved V2 source video hash differs from its manifest")
    key = fingerprint(original_sha, source_fps, dense_fps, target, new_budget, "v4-reuse-1")
    if plan.get("config_key") != key:
        raise RuntimeError("Existing V4 plan has different parameters; use a different V4_PRODUCT")
    eligible = plan.get("eligible",[])
    if not eligible or len(eligible)!=len(set(eligible)):
        return False
    return all(valid_image(dest/"01_frames"/n) for n in eligible) and all(
        valid_image(dest/"03_masks"/(Path(n).stem+".png")) for n in plan.get("reused",[]))


def _selected_valid(dest):
    plan = read_json(dest/"07_training/v4_plan.json",{})
    selection = read_json(dest/"04_selection/selected.json",{})
    names = selection.get("selected",[])
    if not names or selection.get("method")!="real_video_temporal_quality_v4":
        return False
    expected = fingerprint(plan.get("config_key"),names,"v4-selection-1")
    if selection.get("key")!=expected or len(names)>plan.get("target",0):
        return False
    return all(n in plan.get("eligible",[]) and valid_image(dest/"05_export/input"/n)
               and valid_image(dest/"05_export/masks"/(n+".png")) for n in names)


def _approved(dest, report):
    entry = read_json(dest/"06_geometry/approval.json",{})
    return entry.get("approved") is True and entry.get("geometry_key")==report.get("key")


def run(args):
    from .v4_segment import missing_plan
    from .v4_geometry import reconstruct

    for value in (args.source,args.product,args.foreground):
        _safe(value)
    if len({args.source,args.product,args.foreground})!=3:
        raise ValueError("Source, V4 geometry and foreground products must have distinct names")
    if args.target<1 or args.new_budget<0 or args.neighbors<2 or args.source_fps<=0 or args.dense_fps<args.source_fps:
        raise ValueError("Invalid sampling parameters")
    rt=runtime_kind()
    repo=Path(__file__).resolve().parents[1]
    src,dest = args.root/args.source,args.root/args.product
    print(f"V4 RUNTIME: {rt.name}; gpu={rt.gpu}",flush=True)
    print(f"V4 WORKSPACE: source={src}; dense={dest}; foreground={args.foreground}",flush=True)
    if not (src/"00_source/input.mp4").is_file():
        raise FileNotFoundError("Expected existing V2 original video on Drive")
    if not plan_valid(args.root,args.source,args.product,args.source_fps,
                      args.dense_fps,args.target,args.new_budget):
        if rt.gpu:
            _state(dest,"sample","waiting_for_cpu",
                   next_action="Change Colab runtime to CPU and rerun same command")
            print("WAITING FOR CPU: real video sampling needs CPU runtime. Rerun the same cell.",flush=True)
            return 0
        cpu=_cpu_python(repo)
        _state(dest,"sample","running")
        _run([cpu,"-u","-m","mouher3d.v4_sampling",
              "--root",args.root,"--source",args.source,"--product",args.product,
              "--source-fps",args.source_fps,"--dense-fps",args.dense_fps,
              "--target",args.target,"--new-budget",args.new_budget],repo)
        if not plan_valid(args.root,args.source,args.product,args.source_fps,
                          args.dense_fps,args.target,args.new_budget):
            raise RuntimeError("V4 sampling did not create valid reusable data")
        _state(dest,"sample","completed")
    else:
        print("[SKIP] Existing V4 sampling plan and source masks",flush=True)

    plan,missing=missing_plan(dest)
    print(f"V4 FRAMES: {len(plan['reused'])} reused masks, "
          f"{len(plan['new_selected'])} new selected, {len(missing)} new masks outstanding",flush=True)
    if missing:
        if not rt.gpu:
            _state(dest,"segment","waiting_for_gpu",
                   next_action="Change Colab runtime to GPU, rerun same cell")
            print("WAITING FOR GPU: only NEW candidate frames require SAM2. "
                  "Previously segmented frames remain untouched.",flush=True)
            return 0
        if not _gpu_ready():
            raise RuntimeError("NVIDIA GPU is visible but torch.cuda.is_available() is false")
        _state(dest,"segment","running")
        _run(["bash","scripts/setup_v4_gpu.sh"],repo)
        _run([sys.executable,"-u","-m","mouher3d.v4_segment",
              "--root",args.root,"--source",args.source,"--product",args.product,
              "--chunk",args.chunk],repo)
        if missing_plan(dest)[1]:
            raise RuntimeError("Not all newly selected SAM2 masks were created")
        _state(dest,"segment","completed")
        print("WAITING FOR CPU: segmentation complete. Switch to CPU for quality scoring and masked COLMAP.",flush=True)
        return 0

    selected = _selected_valid(dest)
    report = read_json(dest/"06_geometry/validation.json",{})
    if not selected or not report:
        if rt.gpu:
            _state(dest,"geometry","waiting_for_cpu",
                   next_action="Change Colab to CPU runtime; rerun same cell")
            print("WAITING FOR CPU: quality selection and COLMAP are CPU-only.",flush=True)
            return 0
        cpu = _cpu_python(repo)
        if not selected:
            _state(dest,"select","running")
            _run([cpu,"-u","-m","mouher3d.v4_geometry","select",
                  "--root",args.root,"--product",args.product],repo)
            _state(dest,"select","completed")
        if not shutil.which("colmap"):
            print("Installing system COLMAP on CPU runtime",flush=True)
            _run(["bash","scripts/setup_v4_colmap.sh"],repo)
        _state(dest,"geometry","running")
        _run([cpu,"-u","-m","mouher3d.v4_geometry","geometry",
              "--root",args.root,"--product",args.product,
              "--neighbors",args.neighbors],repo)
        report = read_json(dest/"06_geometry/validation.json",{})
        _state(dest,"geometry","completed",numeric_gate=report.get("passes_numeric_gate"))

    # Always validate the expected fingerprint. A new approved geometry cannot
    # silently inherit approval from any previous frame selection/configuration.
    if not _selected_valid(dest):
        raise RuntimeError("V4 selected images/masks are missing or stale")
    expected = fingerprint(
        read_json(dest/"04_selection/selected.json")["key"],
        args.neighbors,0.9,2.0,"v4-colmap-sequential-1")
    if report.get("key")!=expected:
        raise RuntimeError("V4 geometry key differs from selected images and matching settings")
    if not report.get("passes_numeric_gate"):
        _state(dest,"geometry","failed_gate",registered=report.get("registered"),
               expected=report.get("expected"))
        print("GEOMETRY_GATE_FAILED: inspect validation.json and sparse points. "
              "Do not train or approve these cameras.",flush=True)
        return 2

    if not _approved(dest,report):
        _state(dest,"approval","waiting_for_approval",
               geometry_key=report["key"],registered=report.get("registered"),
               expected=report.get("expected"))
        print(f"WAITING FOR APPROVAL: geometry {report.get('registered')}/{report.get('expected')} "
              f"points={report.get('point_count')}; review the new sparse point cloud FIRST. "
              f"Only after visual review, create {dest}/06_geometry/approval.json "
              f"with approved=true and geometry_key={report['key']}. "
              "Rerun the same cell afterward.",flush=True)
        return 0

    # V3's validated foreground and Splatfacto runner uses the *new* approved
    # V4 camera geometry. Reuses its built-in CPU -> GPU -> CPU transitions.
    print("V4 APPROVED: running foreground-only V3 training on new V4 poses",flush=True)
    _run([sys.executable,"-u","-m","mouher3d.runtime_v3",
          "--root",args.root,"--source",args.product,"--product",args.foreground,
          "--iterations",args.iterations,"--max-jobs",args.max_jobs],repo)
    foreground_state=read_json(args.root/args.foreground/"checkpoints/mouher3d/runtime_v3.json",{})
    status=foreground_state.get("status")
    if status=="completed":
        _state(dest,"complete","completed",foreground_product=args.foreground)
        print("V4 SUCCESS: new dense camera reconstruction, training/export and PLY cleanup complete.",flush=True)
    else:
        _state(dest,"training_handoff",status or "unknown",foreground_product=args.foreground)
        print(f"V4 TRAINING STAGE: {status}. Follow the CPU/GPU instruction and rerun same cell.",flush=True)
    return 0


def main(argv=None):
    p=argparse.ArgumentParser(description="Checkpointed incremental V4 video-to-Gaussian reconstruction")
    p.add_argument("--root",type=Path,default=ROOT)
    p.add_argument("--source",default=os.environ.get("SOURCE_PRODUCT","mouher-shirt-001-test-v2"))
    p.add_argument("--product",default=os.environ.get("V4_PRODUCT","mouher-shirt-001-test-v4-dense"))
    p.add_argument("--foreground",default=os.environ.get("V4_FOREGROUND_PRODUCT","mouher-shirt-001-test-v4-dense-fg"))
    p.add_argument("--source-fps",type=float,default=5.0)
    p.add_argument("--dense-fps",type=float,default=10.0)
    p.add_argument("--target",type=int,default=160)
    p.add_argument("--new-budget",type=int,default=60)
    p.add_argument("--chunk",type=int,default=8)
    p.add_argument("--neighbors",type=int,default=10)
    p.add_argument("--iterations",type=int,default=7000)
    p.add_argument("--max-jobs",type=int,default=2)
    a=p.parse_args(argv)
    try:
        return run(a)
    except Exception as e:
        print(f"V4 ERROR: {type(e).__name__}: {e}",file=sys.stderr,flush=True)
        return 1


if __name__=="__main__":
    sys.exit(main())
