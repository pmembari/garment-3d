"""Dashboard runtime routes."""
import base64, json, os, re, secrets, subprocess, threading, time, shutil, sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from flask import Flask, render_template, request, jsonify, abort, send_file
from app import app, BASE, jobs, token, lock, pool, busy, ROOT, maintenance, capture_tasks, capture_qa_lock, dataset_records, record_path, paths_for, write_record, dataset_copy, migrate_dataset, dataset_summary, record_files


from runtime_registry import runtime_bundle, disk_preflight, SETUP as RUNTIME_SETUP

RUNTIME_LOG = BASE / "logs/runtime-build.log"
RUNTIME_STATE = BASE / "logs/runtime-build.json"


def load_runtime_build():
    try:
        saved = json.loads(RUNTIME_STATE.read_text())
        if saved.get("status") == "Running":
            saved.update(
                status="Interrupted",
                message="Dashboard restarted; Docker may still be active. Check daemon before retrying.",
            )
        saved["log"] = (
            RUNTIME_LOG.read_text(errors="replace")[-100000:]
            if RUNTIME_LOG.exists()
            else ""
        )
        return saved
    except (OSError, ValueError):
        return {"status": "Idle", "log": ""}


runtime_build = load_runtime_build()


def persist_runtime_build():
    RUNTIME_STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = RUNTIME_STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps({k: v for k, v in runtime_build.items() if k != "log"}))
    tmp.replace(RUNTIME_STATE)


def build_local_runtime():
    try:
        RUNTIME_LOG.parent.mkdir(parents=True, exist_ok=True)
        with RUNTIME_LOG.open("w") as logfile, subprocess.Popen(
            ["bash", str(ROOT / "scripts/build_runtime.sh")],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            stdin=subprocess.DEVNULL,
        ) as proc:
            for line in proc.stdout:
                logfile.write(line)
                logfile.flush()
                runtime_build["log"] = (runtime_build["log"] + line)[-100000:]
            if proc.wait():
                raise RuntimeError("Local build failed; see log")
        runtime_bundle()
        runtime_build["status"] = "Completed"
    except Exception as e:
        runtime_build.update(status="Failed", log=runtime_build["log"] + "\n" + str(e))
        with RUNTIME_LOG.open("a") as logfile:
            logfile.write("\n" + str(e))
    finally:
        runtime_build["finished_at"] = time.time()
        persist_runtime_build()


@app.get("/api/docker/inventory")
def docker_inventory():
    from docker_inventory import inventory

    return jsonify(inventory())


@app.post("/api/docker/remove")
def docker_remove():
    from docker_inventory import remove_resource

    d = request.get_json() or {}
    kind, ident = d.get("kind"), d.get("id")
    if (
        not isinstance(ident, str)
        or not isinstance(kind, str)
        or d.get("confirm") != ident
    ):
        return jsonify(error="Exact confirmation required"), 400
    with lock:
        if (
            runtime_build["status"] in ("Running", "Interrupted")
            or jobs.active
            or maintenance["status"] in ("Running", "Restarting")
        ):
            return (
                jsonify(error="Stop active work and verify interrupted builds first"),
                409,
            )
        try:
            result = remove_resource(kind, ident)
            return jsonify(message=result or "Docker operation completed")
        except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as e:
            return jsonify(error=str(e)), 400


@app.get("/api/storage")
def storage_inventory():
    from runtime_registry import ROOT as runtime_root

    mounts = []
    for path in (Path("/"), Path.home(), runtime_root):
        if path.exists():
            usage = shutil.disk_usage(path)
            mounts.append(
                dict(
                    path=str(path), total=usage.total, used=usage.used, free=usage.free
                )
            )
    bundles = []
    if runtime_root.exists():
        for p in runtime_root.glob("*.tar.zst"):
            if p.is_file() and not p.is_symlink():
                bundles.append(dict(name=p.name, bytes=p.stat().st_size))
    return jsonify(mounts=mounts, bundles=bundles)


@app.post("/api/storage/bundle/remove")
def bundle_remove():
    from runtime_registry import ROOT as runtime_root

    d = request.get_json() or {}
    name = d.get("name")
    if (
        not isinstance(name, str)
        or not re.fullmatch(r"[0-9a-f]{64}\.tar\.zst", name)
        or d.get("confirm") != name
    ):
        return jsonify(error="Exact bundle confirmation required"), 400
    with lock:
        if (
            jobs.active
            or runtime_build["status"] in ("Running", "Interrupted")
            or maintenance["status"] in ("Running", "Restarting")
        ):
            return jsonify(error="Active or interrupted work"), 409
        p = runtime_root / name
        if not p.is_file() or p.is_symlink():
            return jsonify(error="Bundle not found"), 404
        try:
            manifest = runtime_root / "manifest.json"
            if (
                manifest.exists()
                and json.loads(manifest.read_text()).get("sha256") == name.split(".")[0]
            ):
                manifest.unlink()
            p.unlink()
            return jsonify(ok=True)
        except (OSError, ValueError) as e:
            return jsonify(error=str(e)), 400


@app.get("/runtimes")
def runtimes_page():
    return render_template("runtimes.html", token=token)


@app.get("/api/runtimes")
def runtime_status():
    try:
        _, meta = runtime_bundle(False)
    except ValueError:
        meta = None
    return jsonify(
        build=runtime_build,
        manifest=meta,
        docker=bool(shutil.which("docker")),
        disk=disk_preflight(),
    )


@app.post("/api/runtimes/build")
def runtime_build_start():
    with lock:
        if (
            runtime_build["status"] == "Running"
            or jobs.active
            or maintenance["status"] in ("Running", "Restarting")
        ):
            return (
                jsonify(error="Another build, job or maintenance operation is active"),
                409,
            )
        disk = disk_preflight()
        if not disk["ready"]:
            try:
                runtime_bundle(False)
            except ValueError:
                return jsonify(error=disk["reason"]), 400
        runtime_build.update(
            status="Running", log="", started_at=time.time(), message=""
        )
        persist_runtime_build()
        pool.submit(build_local_runtime)
    return jsonify(ok=True), 202
