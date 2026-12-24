"""Dashboard system routes."""
import base64, json, os, re, secrets, subprocess, threading, time, shutil, sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from flask import Flask, render_template, request, jsonify, abort, send_file
from app import app, BASE, jobs, token, lock, pool, busy, ROOT, maintenance, capture_tasks, capture_qa_lock, dataset_records, record_path, paths_for, write_record, dataset_copy, migrate_dataset, dataset_summary, record_files
from dashboard_runtime import runtime_build

def maintenance_task(action):
    try:
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}

        def run_local(args, timeout=180):
            r = subprocess.run(
                args,
                cwd=ROOT,
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            if r.returncode:
                raise RuntimeError("Operation failed: " + args[0] + " " + args[1])
            return r.stdout.strip()

        if action == "repair":
            for executable, package in [
                ("colab", "google-colab-cli"),
                ("kaggle", "kaggle"),
            ]:
                if not shutil.which(executable):
                    run_local(["uv", "tool", "install", package], 600)
            maintenance.update(
                status="Completed",
                message="CLI installation finished. Refresh system health.",
            )
        else:
            if run_local(["git", "branch", "--show-current"]) != "main":
                raise RuntimeError("Updates require the main branch.")
            if run_local(["git", "status", "--porcelain", "--untracked-files=no"]):
                raise RuntimeError(
                    "Local tracked changes exist; update stopped without overwriting them."
                )
            run_local(
                ["git", "fetch", "https://github.com/pmembari/garment-3d.git", "main"]
            )
            run_local(["git", "merge", "--ff-only", "FETCH_HEAD"])
            run_local(
                [
                    "uv",
                    "pip",
                    "install",
                    "--python",
                    sys.executable,
                    "-r",
                    str(ROOT / "mouher-dashboard/requirements.txt"),
                ],
                600,
            )
            maintenance.update(
                status="Restarting", message="Update installed; reconnecting."
            )
            time.sleep(2)
            os.execv(
                sys.executable, [sys.executable, str(ROOT / "mouher-dashboard/app.py")]
            )
    except Exception as e:
        maintenance.update(status="Failed", message=str(e))


@app.get("/api/maintenance")
def maintenance_status():
    return jsonify(maintenance)


@app.post("/api/maintenance")
def maintenance_start():
    action = (request.get_json() or {}).get("action")
    if action not in ("repair", "update"):
        abort(400)
    with lock:
        if (
            maintenance["status"] in ("Running", "Restarting")
            or busy
            or jobs.active
            or runtime_build["status"] == "Running"
        ):
            return (
                jsonify(error="Wait for active jobs and account checks to finish."),
                409,
            )
        maintenance.update(status="Running", message="Working…")
        pool.submit(maintenance_task, action)
    return jsonify(ok=True), 202


@app.get("/api/health")
def health():
    checks = [
        {"name": name, "ready": bool(shutil.which(name))}
        for name in ("ssh-keygen", "ssh", "git", "uv", "colab", "kaggle")
    ]
    checks.append(
        {
            "name": "Account controller",
            "ready": os.access(BASE / "bin/gpu-account", os.X_OK),
        }
    )
    checks.append(
        {"name": "Account configuration", "ready": (BASE / "accounts.json").is_file()}
    )
    return jsonify(
        checks=checks,
        disk_free_gb=round(shutil.disk_usage(Path.home()).free / 1024**3, 1),
    )


@app.post("/api/directories")
def directories():
    d = request.get_json() or {}
    home = Path.home().resolve()
    try:
        root = Path(d.get("path") or home).expanduser().resolve()
        if not root.is_relative_to(home) or not root.is_dir():
            raise ValueError("Choose an existing directory inside your home folder.")
        children = sorted(
            (
                p
                for p in root.iterdir()
                if not p.name.startswith(".") and not p.is_symlink() and p.is_dir()
            ),
            key=lambda p: p.name.casefold(),
        )
        return jsonify(
            path=str(root),
            parent=str(root.parent) if root != home else None,
            children=[{"name": p.name, "path": str(p)} for p in children[:1000]],
        )
    except (OSError, ValueError, TypeError) as e:
        return jsonify(error=str(e)), 400
