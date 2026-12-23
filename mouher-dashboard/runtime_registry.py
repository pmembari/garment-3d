"""Local V9 bundle manifest and checksum validation."""
import hashlib
import json
import re
from pathlib import Path

SETUP="bash scripts/activate_runtime.sh v9-t4"
ROOT=Path.home()/"mouher/runtimes/v9-t4"

def runtime_bundle(verify=True):
    try:
        m=json.loads((ROOT/"manifest.json").read_text())
        h=m["sha256"]
        if m["schema"]!=1 or m["runtime"]!="v9-t4" or not re.fullmatch("[0-9a-f]{64}",h):raise ValueError("Invalid manifest")
        p=ROOT/(h+".tar.zst")
        if not p.is_file() or p.is_symlink() or p.stat().st_size!=m["bytes"]:raise ValueError("Missing or incomplete runtime bundle")
        if verify:
            with p.open("rb") as f:
                if hashlib.file_digest(f,"sha256").hexdigest()!=h:raise ValueError("Runtime checksum mismatch")
        return p,m
    except (OSError,ValueError,KeyError,TypeError) as e:
        raise ValueError("Build a valid V9 runtime in Runtime Manager first: "+str(e)) from e
