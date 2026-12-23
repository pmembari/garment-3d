"""V8.1: official pretrained LHM++ canonical Gaussian export, isolated from V6/V7."""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from .core import atomic_json, file_sha256, read_json

UPSTREAM = "https://github.com/aigc3d/LHM-plusplus.git"
REV = "906b5d9fb967ab42efb92f6fa55bf22cac86b653"
MODEL = "LHMPP-700M-SMPLX-FREE"

LOG = None
LOG_LOCK = threading.Lock()

def log(message):
    line = f"[{datetime.now().strftime('%H:%M:%S')}] {message}"
    with LOG_LOCK:
        print(line, flush=True)
        if LOG is not None:
            with LOG.open("a", encoding="utf-8") as f:
                f.write(line + "\n")

def run(args, cwd=None, env=None, stage="COMMAND"):
    command = list(map(str,args))
    log(f"START {stage}: {' '.join(command)}")
    child_env = dict(os.environ if env is None else env)
    child_env["PYTHONUNBUFFERED"] = "1"
    child_env["PIP_PROGRESS_BAR"] = "off"
    started = time.monotonic()
    stop = threading.Event()
    def heartbeat():
        while not stop.wait(10):
            log(f"HEARTBEAT {stage} | elapsed {int(time.monotonic()-started)}s | running")
    proc = subprocess.Popen(command, cwd=cwd, env=child_env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, bufsize=1,
                            errors="replace")
    watcher = threading.Thread(target=heartbeat, daemon=True)
    watcher.start()
    try:
        for line in proc.stdout:
            log(line.rstrip())
        code = proc.wait()
    except BaseException:
        proc.terminate()
        proc.wait()
        raise
    finally:
        stop.set()
        watcher.join()
    log(f"END {stage} | exit={code} | elapsed={int(time.monotonic()-started)}s")
    if code:
        raise subprocess.CalledProcessError(code, command)

def choose(names, count):
    if not 1 <= count <= min(8,len(names)):
        raise ValueError("Reference count must be 1..8 (upstream export limit)")
    return [names[round(i*(len(names)-1)/max(1,count-1))] for i in range(count)] if count>1 else [names[len(names)//2]]

def main():
    global LOG
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,default=Path("/content/drive/MyDrive/3Ds"))
    p.add_argument("--product",default="mouher-shirt-001-test-v5-raw")
    p.add_argument("--references",type=int,default=8)
    p.add_argument("--allow-gaps",action="store_true",help="Preserve original selected frame IDs")
    p.add_argument("--backend-dir",type=Path,default=Path("/content/mouher-lhmpp"))
    p.add_argument("--env-dir",type=Path,default=Path("/content/mouher-lhmpp-env"))
    p.add_argument("--prepare-only",action="store_true",help="Validate images and stage references without downloading models")
    p.add_argument("--frame-ids",nargs="+",type=int)
    p.add_argument("--run",default="lhmpp_v81")
    p.add_argument("--model-path",type=Path)
    p.add_argument("--pose-json",type=Path,help="Optional existing upstream-compatible SMPL-X pose JSON; one pose only")
    a=p.parse_args()
    for part in (a.product,a.run):
        if not part or Path(part).name!=part or part in (".",".."):
            p.error("Unsafe path")
    log("START V8: locating existing frames")
    root=a.root.expanduser().resolve()/a.product
    frames=root/"01_frames"
    names=sorted(frames.glob("*.jpg"))
    if not names or any(len(x.stem)!=6 or not x.stem.isascii() or not x.stem.isdigit() or int(x.stem)<1 for x in names):
        raise RuntimeError("Expected six-digit positive frame IDs")
    by_id={int(x.stem):x for x in names}
    if not a.allow_gaps and list(by_id)!=list(range(1,len(names)+1)):
        raise RuntimeError("Expected complete numbered raw frame sequence")
    if a.frame_ids:
        if len(set(a.frame_ids))!=len(a.frame_ids) or not 1<=len(a.frame_ids)<=8 or any(i not in by_id for i in a.frame_ids):
            p.error("Provide 1..8 distinct valid frame IDs")
        selected=[by_id[i] for i in sorted(a.frame_ids)]
    else:
        selected=choose(names,a.references)
    log(f"FRAMES {len(names)} | references: {chr(44).join(x.name for x in selected)}")
    pose=a.pose_json.resolve() if a.pose_json else None
    if pose and not pose.is_file():
        raise FileNotFoundError(pose)
    model_path=a.model_path.resolve() if a.model_path else None
    if model_path and not model_path.is_dir():
        raise FileNotFoundError(model_path)
    out=root/"11_pretrained_v8"/a.run
    identity={"upstream":REV,"model":MODEL,"model_path":str(model_path) if model_path else None,
              "frames":len(names),"references":[{"name":x.name,"sha256":file_sha256(x)} for x in selected],
              "pose_json":str(pose) if pose else None,"pose_hash":file_sha256(pose) if pose else None,
              "mode":"single_pose" if pose else "canonical",
              "source_motion_reconstruction":False}
    if a.allow_gaps:
        identity["frame_ids"]=list(by_id)
    manifest=out/"run.json"
    if out.exists() and read_json(manifest)!=identity:
        raise RuntimeError("Run differs; choose another --run")
    if not manifest.exists():
        atomic_json(manifest,identity)
    LOG=out/"pipeline.log"
    log("V8 manifest ready")
    target=out/"avatar.ply"
    def valid_ply(path):
        if not path.is_file() or path.stat().st_size<1024:
            return False
        with path.open("rb") as f:
            header=f.read(65536).split(b"end_header")[0]
        return header.startswith(b"ply") and all(k in header for k in (b"element vertex",b"opacity",b"scale_0",b"rot_0",b"f_dc_0"))
    if valid_ply(target) and read_json(out/"completed.json",{}).get("sha256")==file_sha256(target):
        print("V8 COMPLETE:",target,flush=True)
        return
    if target.exists():
        raise RuntimeError("Unverified existing PLY; choose new run")
    log("START REFERENCE STAGING")
    from .core import valid_image
    for src in names:
        if not valid_image(src):
            raise RuntimeError(f"Invalid image: {src}")
    refs=out/"references"
    refs.mkdir(exist_ok=True)
    for src in selected:
        dst=refs/src.name
        if dst.exists() and file_sha256(dst)!=file_sha256(src):
            raise RuntimeError("Reference changed")
        if not dst.exists():
            shutil.copyfile(src,dst)
    log(f"VALIDATED {len(names)} images; {len(selected)} reconstruction references")
    if a.prepare_only:
        log(f"PREPARE COMPLETE: {refs} (no inference)")
        return
    backend=a.backend_dir.expanduser().resolve()
    env_dir=a.env_dir.expanduser().resolve()
    if os.environ.get("MOUHER_PREBUILT_ONLY")=="1":
        if not (backend/"scripts/inference/to_gs_ply.py").is_file() or not (env_dir/".lhmpp-ready-v1").is_file() or not model_path:
            raise RuntimeError("Prebuilt LHM++ runtime incomplete")
    else:
        if not backend.exists():
            backend.parent.mkdir(parents=True,exist_ok=True)
            run(["git","clone",UPSTREAM,backend],stage="CLONE BACKEND")
        run(["git","-C",backend,"checkout","--detach",REV],stage="PIN BACKEND")
        run(["git","-C",backend,"submodule","update","--init","--recursive"],stage="SUBMODULES")
        setup=Path(__file__).resolve().parents[1]/"scripts/setup_v8.sh"
        run(["bash",setup,backend,env_dir],stage="ENVIRONMENT SETUP")
    python=env_dir/"bin/python"
    with tempfile.TemporaryDirectory(prefix="mouher-v8-") as tmp:
        ply=Path(tmp)/"avatar.ply"
        cmd=[python,"-u","scripts/inference/to_gs_ply.py","--model_name",MODEL,
             "--images_dir",refs,"--ref_view",len(selected),"--output",ply,
             "--work_dir",Path(tmp)/"work","--device","cuda"]
        if model_path:
            cmd+=["--model_path",model_path]
        if pose:
            cmd+=["--pose_dir",pose]
        env=os.environ.copy()
        env["PYTHONUNBUFFERED"]="1"
        env["PATH"]=str(python.parent)+":"+env["PATH"]
        run(cmd,cwd=backend,env=env,stage="WEIGHTS / INFERENCE / PLY EXPORT")
        if not valid_ply(ply):
            raise RuntimeError("Upstream did not produce expected Gaussian PLY")
        pending=out/"avatar.pending.ply"
        shutil.copyfile(ply,pending)
        os.replace(pending,target)
    log("PLY validation passed")
    atomic_json(out/"completed.json",{"sha256":file_sha256(target),"mode":identity["mode"]})
    print("V8 COMPLETE:",target,flush=True)

if __name__=="__main__":
    main()
