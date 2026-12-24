"""Local V9 bundle manifest and checksum validation."""

import hashlib
import json
import re
from pathlib import Path

SETUP = "bash scripts/activate_runtime.sh v9-t4"
ROOT = Path.home() / "mouher/runtimes/v9-t4"


def runtime_bundle(verify=True):
    try:
        m = json.loads((ROOT / "manifest.json").read_text())
        h = m["sha256"]
        if (
            m["schema"] != 1
            or m["runtime"] != "v9-t4"
            or not re.fullmatch("[0-9a-f]{64}", h)
        ):
            raise ValueError("Invalid manifest")
        p = ROOT / (h + ".tar.zst")
        if not p.is_file() or p.is_symlink() or p.stat().st_size != m["bytes"]:
            raise ValueError("Missing or incomplete runtime bundle")
        if verify:
            with p.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != h:
                    raise ValueError("Runtime checksum mismatch")
        return p, m
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise ValueError(
            "Build a valid V9 runtime in Runtime Manager first: " + str(e)
        ) from e


def disk_preflight():
    import os
    import shutil
    import subprocess

    ROOT.mkdir(parents=True, exist_ok=True)
    result = {
        "bundle_free_gib": round(shutil.disk_usage(ROOT).free / 1024**3, 2),
        "docker_free_gib": None,
        "ready": False,
        "reason": "",
    }
    try:
        p = Path(
            subprocess.check_output(
                ["docker", "info", "--format", "{{.DockerRootDir}}"],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=8,
            ).strip()
        )
        free = shutil.disk_usage(p).free / 1024**3
        same = os.stat(p).st_dev == os.stat(ROOT).st_dev
        result.update(
            docker_free_gib=round(free, 2),
            docker_root=str(p),
            shared_filesystem=same,
            ready=(
                free >= 35 if same else free >= 25 and result["bundle_free_gib"] >= 10
            ),
        )
        result["reason"] = (
            "Estimated minimum: 35 GiB shared, or 25 GiB Docker + 10 GiB bundle. Actual build may require more."
        )
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        result["reason"] = "Cannot inspect local Docker storage: " + str(e)
    return result
