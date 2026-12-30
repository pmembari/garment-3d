"""Single explicit setup for the local 4 GB NVIDIA profile.
Install in the dashboard's actual interpreter; restart after installation.
No model is certified until a real frame has passed inference.
"""
import os
import sys
import shutil
import subprocess
import threading
import time
from pathlib import Path
from flask import request, jsonify

ROOT = Path.home() / ".cache/mouher"
LOCK = threading.Lock()
JOB = {}
VERIFIED = {}

def hardware():
    try:
        out = subprocess.check_output(["nvidia-smi", "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"], text=True, timeout=5).strip().splitlines()[0]
        name, total, free = out.rsplit(",", 2)
        return dict(name=name.strip(), totalMiB=int(total), freeMiB=int(free))
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return dict(name="CPU", totalMiB=0, freeMiB=0)

def sam_path():
    return Path(os.environ.get("MOUHER_SAM3_DIR", str(ROOT / "sam3")))

def dino_path():
    return Path(os.environ.get("MOUHER_DINO3_DIR", str(ROOT / "dinov3")))

def yolo_path():
    return Path(os.environ.get("MOUHER_YOLO_DIR", str(ROOT / "yolo"))) / "yolo11s-seg.pt"

def has_weights(path):
    return (path / "config.json").is_file() and any(p.stat().st_size > 0 for p in path.glob("*.safetensors"))

def state():
    import importlib.util
    deps = {name: importlib.util.find_spec(name) is not None for name in ("torch", "transformers", "ultralytics", "bitsandbytes", "accelerate")}
    return dict(hardware=hardware(), freeGiB=round(shutil.disk_usage(Path.home()).free / 2**30, 1),
                dependencies=deps, weights=dict(sam3=has_weights(sam_path()), dino=has_weights(dino_path()), yolo=yolo_path().is_file()),
                verified=dict(VERIFIED), job=dict(JOB))

def run_command(args):
    with LOCK:
        JOB["stage"] = " ".join(args[:4])
    result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=3600)
    if result.returncode:
        raise RuntimeError(result.stdout[-3500:])

def install():
    try:
        if shutil.disk_usage(Path.home()).free < 15 * 2**30:
            raise RuntimeError("At least 15 GiB free disk required for setup")
        uv = shutil.which("uv")
        if not uv:
            raise RuntimeError("uv executable not found")
        base = [uv, "pip", "install", "--python", sys.executable]
        run_command(base + ["torch==2.9.1", "torchvision==0.24.1", "--index-url", "https://download.pytorch.org/whl/cu126"])
        run_command(base + ["transformers>=5.0,<6", "accelerate", "bitsandbytes", "huggingface_hub", "safetensors", "ultralytics"])
        # Gated model downloads require the user's own Hugging Face login and approval.
        script = """from huggingface_hub import snapshot_download
import sys
snapshot_download(repo_id=sys.argv[1], local_dir=sys.argv[2], allow_patterns=['*.json','*.safetensors','*.txt','*.model','*.jinja'])
"""
        errors = []
        for repo, path in [("facebook/sam3", sam_path()), ("facebook/dinov3-vits16-pretrain-lvd1689m", dino_path())]:
            if has_weights(path):
                continue
            try:
                if shutil.disk_usage(Path.home()).free < 8 * 2**30:
                    raise RuntimeError("Insufficient remaining disk")
                run_command([sys.executable, "-c", script, repo, str(path)])
            except Exception as exc:
                errors.append(repo + ": " + str(exc))
        if not yolo_path().is_file():
            from urllib.request import urlretrieve
            path = yolo_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix(".partial")
            urlretrieve("https://github.com/ultralytics/assets/releases/download/v8.3.0/yolo11s-seg.pt", temp)
            temp.replace(path)
        with LOCK:
            JOB.update(state="restart-required", stage="Restart dashboard, then test on current frame", error="; ".join(errors))
    except Exception as exc:
        with LOCK:
            JOB.update(state="error", error=str(exc))

def register_local_runtime(app, eco_path):
    @app.post("/api/capture/local-ai/verify")
    def verify_local_ai():
        from backend.routes.local_ai_verify import verify
        try:
            return jsonify(verify(request.get_json() or {}, eco_path))
        except Exception as exc:
            return jsonify(error=str(exc)), 400

    @app.get("/api/capture/local-ai")
    def local_ai_status():
        with LOCK:
            return jsonify(state())

    @app.post("/api/capture/local-ai")
    def local_ai_setup():
        if (request.get_json() or {}).get("licenseAccepted") is not True:
            return jsonify(error="Review and accept upstream model licenses first"), 400
        with LOCK:
            if JOB.get("state") != "installing":
                JOB.clear()
                VERIFIED.clear()
                JOB.update(state="installing", stage="Preparing local runtime")
                threading.Thread(target=install, daemon=True).start()
            return jsonify(state())

def mark_verified(engine, seconds, device, detected):
    with LOCK:
        VERIFIED[engine] = dict(seconds=round(seconds, 3), device=device, detected=detected, time=time.time())
