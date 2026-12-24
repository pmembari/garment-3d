"""Dashboard models routes."""
import base64, json, os, re, secrets, subprocess, threading, time, shutil, sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from flask import Flask, render_template, request, jsonify, abort, send_file
from app import app, BASE, jobs, token, lock, pool, busy, ROOT, maintenance, capture_tasks, capture_qa_lock, dataset_records, record_path, paths_for, write_record, dataset_copy, migrate_dataset, dataset_summary, record_files


@app.get("/viewer")
def viewer():
    return render_template("viewer.html", token=token)


def model_artifacts():
    for job in jobs.snapshot():
        if not job.get("output_directory"):
            continue
        try:
            root = Path(job["output_directory"]).resolve(strict=True)
            if not root.is_dir():
                continue
        except (OSError, ValueError):
            continue
        for i, artifact in enumerate(job.get("artifacts", [])):
            try:
                path = Path(artifact["path"]).resolve(strict=True)
                if (
                    path.suffix.lower() != ".ply"
                    or not path.is_relative_to(root)
                    or not path.is_file()
                ):
                    continue
                yield job, i, path, path.stat().st_size
            except (OSError, ValueError, KeyError):
                continue


@app.get("/api/models")
def models():
    return jsonify(
        models=[
            dict(
                job=j["id"],
                name=p.name,
                relative=str(p.relative_to(Path(j["output_directory"]).resolve())),
                index=i,
                bytes=n,
            )
            for j, i, p, n in model_artifacts()
        ]
    )


@app.get("/api/models/<job_id>/<int:index>/frame")
def model_frame(job_id, index):
    import numpy as np
    from plyfile import PlyData

    for job, i, path, size in model_artifacts():
        if job["id"] == job_id and i == index:
            if size > 512 * 1024 * 1024:
                return jsonify(error="Model exceeds framing size limit"), 400
            try:
                data = PlyData.read(path)
                v = data["vertex"].data
                xyz = np.column_stack([v[k] for k in ("x", "y", "z")])
                xyz = xyz[np.isfinite(xyz).all(axis=1)]
                if not len(xyz):
                    raise ValueError("No valid points")
                lo, hi = np.quantile(xyz, [0.02, 0.98], axis=0)
                return jsonify(
                    center=((lo + hi) / 2).tolist(),
                    radius=float(max(np.linalg.norm(hi - lo) / 2, 0.001)),
                    up=(
                        [0, 0, 1]
                        if any("Vertical Axis: z" in c for c in data.comments)
                        else [0, -1, 0]
                    ),
                )
            except Exception as e:
                return jsonify(error=str(e)), 400
    abort(404)


@app.get("/api/models/<job_id>/<int:index>")
def model_file(job_id, index):
    from flask import send_file

    for job, i, path, size in model_artifacts():
        if job["id"] == job_id and i == index:
            response = send_file(
                path,
                mimetype="application/octet-stream",
                as_attachment=True,
                conditional=True,
            )
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Cache-Control"] = "no-store"
            return response
    abort(404)


# Separate local CPU task; no remote account or GPU allocation.
clean_state = {"status": "Idle", "message": ""}
clean_lock = threading.Lock()


def clean_worker(job, path, ratio, min_views, quantile, anisotropy, cluster):
    import uuid
    import hashlib

    try:
        sys.path.insert(0, str(ROOT / "scripts"))
        from clean_human_gaussian import clean

        root = Path(job["output_directory"]).resolve()
        product = root / "human_gaussian"
        if not path.is_relative_to(product / "09_web_export"):
            raise ValueError("Choose an original Human Gaussian export")
        out = product / "cleaned" / uuid.uuid4().hex / "splat_clean.ply"

        def progress(msg):
            with clean_lock:
                clean_state["message"] = msg

        report = clean(
            path,
            product,
            out,
            ratio,
            min_views,
            quantile,
            progress,
            anisotropy=anisotropy,
            cluster=cluster,
        )
        (out.parent / "report.json").write_text(json.dumps(report, indent=2))
        with out.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        # Persist new artifact alongside original, never overwrite original.
        current = next(j for j in jobs.snapshot() if j["id"] == job["id"])
        artifacts = current["artifacts"] + [
            dict(path=str(out), bytes=out.stat().st_size, sha256=digest)
        ]
        jobs.update(job["id"], artifacts=artifacts)
        with clean_lock:
            clean_state.update(
                status="Completed", message=json.dumps(report), report=report
            )
    except Exception as e:
        with clean_lock:
            clean_state.update(status="Failed", message=str(e))


@app.get("/api/clean")
def clean_status():
    with clean_lock:
        return jsonify(clean_state)


@app.post("/api/clean")
def clean_start():
    d = request.get_json() or {}
    try:
        ratio = float(d.get("ratio", 0.6))
        minimum = int(d.get("min_views", 5))
        quantile = float(d.get("scale_quantile", 0.99))
        anisotropy = float(d.get("anisotropy", 0))
        cluster = float(d.get("cluster", 0))
        if (
            not 0.1 <= ratio <= 1
            or not 1 <= minimum <= 100
            or not 0.9 <= quantile <= 1
            or not (anisotropy == 0 or 2 <= anisotropy <= 1000)
            or not (cluster == 0 or 1 <= cluster <= 20)
        ):
            raise ValueError()
    except (ValueError, TypeError):
        return jsonify(error="Invalid thresholds"), 400
    for job, i, path, size in model_artifacts():
        if (
            job["id"] == d.get("job")
            and i == d.get("index")
            and job["status"] == "Completed"
        ):
            with clean_lock:
                if clean_state["status"] == "Running":
                    return jsonify(error="Cleanup already running"), 409
                if not path.is_relative_to(
                    Path(job["output_directory"]).resolve()
                    / "human_gaussian/09_web_export"
                ):
                    return jsonify(error="Select an original Human Gaussian model"), 400
                clean_state.clear()
                clean_state.update(status="Running", message="Preparing CPU filter")
                pool.submit(
                    clean_worker,
                    job,
                    path,
                    ratio,
                    minimum,
                    quantile,
                    anisotropy,
                    cluster,
                )
            return jsonify(ok=True), 202
    return jsonify(error="Model not found"), 404


@app.get("/api/jobs")
def job_list():
    return jsonify(jobs=jobs.snapshot())
