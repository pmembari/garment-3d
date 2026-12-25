"""Explicit local pretrained weight downloads from fixed upstream sources."""
import os
import shutil
import threading
import tempfile
import urllib.request
import importlib.util
from pathlib import Path
from flask import request,jsonify

LOCK=threading.Lock()
JOBS={}
CATALOG={
    "dinov2-small":("dinov2",{
        "config.json":"https://huggingface.co/facebook/dinov2-small/resolve/main/config.json",
        "preprocessor_config.json":"https://huggingface.co/facebook/dinov2-small/resolve/main/preprocessor_config.json",
        "model.safetensors":"https://huggingface.co/facebook/dinov2-small/resolve/main/model.safetensors",
    },("torch","transformers","safetensors")),
    "yolo11m-seg":("yolo",{"yolo11m-seg.pt":"https://github.com/ultralytics/assets/releases/download/v8.3.0/yolo11m-seg.pt"},("ultralytics",)),
    "yolo11n-seg":("yolo",{"yolo11n-seg.pt":"https://github.com/ultralytics/assets/releases/download/v8.3.0/yolo11n-seg.pt"},("ultralytics",)),
    "yolo11s-seg":("yolo",{"yolo11s-seg.pt":"https://github.com/ultralytics/assets/releases/download/v8.3.0/yolo11s-seg.pt"},("ultralytics",)),
}


def model_dir(key):
    folder=CATALOG[key][0]
    env="MOUHER_DINO_DIR" if folder=="dinov2" else "MOUHER_YOLO_DIR"
    return Path(os.environ.get(env,str(Path.home()/".cache/mouher"/folder)))


def inventory():
    rows=[]
    for key,(_,files,deps) in CATALOG.items():
        path=model_dir(key)
        missing=[x for x in deps if importlib.util.find_spec(x) is None]
        installed=all((path/name).is_file() and (path/name).stat().st_size>0 for name in files)
        rows.append(dict(id=key,installed=installed,missingDependencies=missing,job=dict(JOBS.get(key,{}))))
    return rows


def download(key):
    path=model_dir(key)
    try:
        path.mkdir(parents=True,exist_ok=True)
        if shutil.disk_usage(path).free<512*1024*1024:
            raise OSError("At least 512 MiB free disk space required")
        with tempfile.TemporaryDirectory(dir=path) as staging:
            for name,url in CATALOG[key][1].items():
                with urllib.request.urlopen(url,timeout=30) as response, open(Path(staging)/name,"wb") as out:
                    while True:
                        with LOCK:
                            if JOBS[key].get("cancel"):raise InterruptedError("Download stopped")
                        data=response.read(1024*1024)
                        if not data:break
                        out.write(data)
                        with LOCK:JOBS[key]["bytes"]+=len(data)
                if (Path(staging)/name).stat().st_size==0:raise ValueError("Empty model file")
            with LOCK:
                if JOBS[key].get("cancel"):raise InterruptedError("Download stopped")
                for name in CATALOG[key][1]:os.replace(Path(staging)/name,path/name)
                JOBS[key]["state"]="downloaded"
    except Exception as exc:
        with LOCK:
            JOBS[key].update(state="stopped" if isinstance(exc,InterruptedError) else "error",error=str(exc))


def register_models(app):
    @app.get("/api/capture/models")
    def segmentation_models():
        with LOCK:return jsonify(models=inventory())

    @app.post("/api/capture/models")
    def segmentation_model_action():
        d=request.get_json() or {}
        key=d.get("model")
        if key not in CATALOG:return jsonify(error="Unknown model"),400
        with LOCK:
            if d.get("action")=="stop":
                if JOBS.get(key,{}).get("state")=="downloading":JOBS[key]["cancel"]=True
            elif d.get("action")=="download":
                if d.get("licenseAccepted") is not True:return jsonify(error="Review model license first"),400
                if JOBS.get(key,{}).get("state")!="downloading":
                    JOBS[key]=dict(state="downloading",bytes=0,cancel=False)
                    threading.Thread(target=download,args=(key,),daemon=True).start()
            else:return jsonify(error="Invalid action"),400
            return jsonify(models=inventory())
