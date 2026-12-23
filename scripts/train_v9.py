"""Experimental V9: isolated person crops -> official pretrained canonical avatar."""
import argparse
import os
from pathlib import Path
import subprocess
import json
import time
import threading
import shutil
import sys

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--references",type=int,default=8,choices=range(1,9))
    p.add_argument("--preprocess-only",action="store_true")
    a=p.parse_args()
    if not Path("/content/mouher-runtime-ready").is_file():
        raise RuntimeError("Activate the locally built runtime first")
    os.environ.update(MOUHER_PREBUILT_ONLY="1",TORCH_HOME="/content/mouher-torch-cache",HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",PIP_NO_INDEX="1",PIP_DISABLE_PIP_VERSION_CHECK="1")
    source=Path(os.environ["MOUHER_DATA"])
    if (source/"01_frames").is_dir():source=source/"01_frames"
    root=Path(os.environ["MOUHER_OUTPUT"])
    product=root/"v9_human"
    product.mkdir(parents=True,exist_ok=False)
    stop=threading.Event()
    stage=["preprocess"]
    peak=[0]
    def monitor():
        while not stop.is_set():
            try:
                line=subprocess.check_output(["nvidia-smi","--query-gpu=utilization.gpu,memory.used,memory.total","--format=csv,noheader,nounits"],text=True,timeout=5).splitlines()[0]
                util,used,total=map(int,line.split(","))
                peak[0]=max(peak[0],used)
                print("MOUHER_HEARTBEAT "+json.dumps(dict(time=time.time(),stage=stage[0],gpu_util_pct=util,gpu_vram_mib=used,gpu_vram_total_mib=total,peak_sampled_vram_mib=peak[0])),flush=True)
            except (OSError,ValueError,subprocess.SubprocessError):pass
            stop.wait(10)
    watcher=threading.Thread(target=monitor,daemon=True);watcher.start()
    try:
        subprocess.run(["/content/mouher-v9-segment/bin/python","-u","scripts/preprocess_v9.py",str(source),str(product),"--references",str(a.references)],check=True)
        if not a.preprocess_only:
            stage[0]="pretrained_inference"
            subprocess.run(["/content/mouher-lhmpp-env/bin/python","-u","-m","mouher3d.pretrained_v8","--root",str(root),"--product",product.name,"--references",str(a.references),"--allow-gaps","--run","v9","--model-path",Path("/content/mouher-model-path").read_text().strip()],check=True)
            ply=product/"11_pretrained_v8/v9/avatar.ply"
            if not ply.is_file() or ply.stat().st_size<1024:raise RuntimeError("No avatar export")
        (product/"v9_report.json").write_text(json.dumps(dict(mode="preprocess_only" if a.preprocess_only else "canonical_pretrained",sampled_peak_gpu_mib=peak[0],held_out_evaluation=None,source_motion_reconstruction=False),indent=2))
        print("V9 COMPLETE",flush=True)
    finally:
        stop.set();watcher.join()

if __name__=="__main__":main()
