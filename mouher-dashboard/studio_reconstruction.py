"""Local sparse reconstruction and model routes."""
import json, os, re, shutil, subprocess, sys, threading, uuid
from pathlib import Path
import cv2
import numpy as np
from flask import jsonify, request, send_file
from subject_quality import analyze, apply_regions
import studio as context
from studio import bp, LOCK, RUNNING, ROOT, folder, read, write, error, command, frame_path, image_at, regions_for, png_bytes, resources

def job_state(p, **kw):
    with LOCK:
        d = read(p / "job.json")
        d.update(kw)
        write(p / "job.json", d)


def run_job(p, dataset, dense):
    try:
        work = p / "work"
        shutil.copytree(dataset, work)
        job_state(p, status="Running", stage="Sparse reconstruction")
        with (p / "job.log").open("w") as log:
            args = [
                sys.executable,
                ROOT / "scripts/universal_reconstruction.py",
                "reconstruct",
                work,
            ]
            proc = subprocess.Popen(
                [str(x) for x in args],
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            with LOCK:
                RUNNING[p.name] = proc
            if proc.wait():
                raise RuntimeError("COLMAP failed; see log")
            models = sorted((work / "sparse").glob("*/points3D.bin"))
            if not models:
                raise RuntimeError("No sparse model")
            model = max(models, key=lambda x: x.stat().st_size).parent
            job_state(p, stage="Export point cloud")
            command(
                [
                    "colmap",
                    "model_converter",
                    "--input_path",
                    model,
                    "--output_path",
                    p / "model.ply",
                    "--output_type",
                    "PLY",
                ],
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            if dense:
                job_state(p, stage="Dense mesh")
                undist = work / "undistorted"
                command(
                    [
                        "colmap",
                        "image_undistorter",
                        "--image_path",
                        work / "images",
                        "--input_path",
                        model,
                        "--output_path",
                        undist,
                        "--output_type",
                        "COLMAP",
                    ],
                    stdout=log,
                    stderr=subprocess.STDOUT,
                )
                # Dense pipeline intentionally not published until foreground-mask support is verified.
                raise RuntimeError("Dense masked mesh adapter is not yet validated")
        job_state(p, status="Completed", stage="Manual model review")
    except Exception as e:
        job_state(p, status="Failed", error=str(e))
    finally:
        with LOCK:
            RUNNING.pop(p.name, None)


@bp.post("/api/studio/jobs")
def launch():
    try:
        d = request.get_json()
        dataset = folder("datasets", d["dataset"])
        r = resources()
        if d.get("engine", "sparse") != "sparse":
            raise ValueError("Only validated adapter: local CPU COLMAP sparse")
        if not r["colmap"]:
            raise ValueError("COLMAP executable not found")
        if r["disk_free"] < max(
            2 * 1024**3,
            5 * sum(f.stat().st_size for f in dataset.rglob("*") if f.is_file()),
        ):
            raise ValueError("Insufficient free disk")
        if r["ram_free"] is not None and r["ram_free"] < 1024**3:
            raise ValueError("Insufficient available RAM")
        with LOCK:
            if RUNNING or any(
                read(f)["status"] in ("Queued", "Running")
                for f in (context.HOME / "jobs").glob("*/job.json")
            ):
                raise ValueError("A local job is active")
            ident = uuid.uuid4().hex
            p = context.HOME / "jobs" / ident
            p.mkdir(parents=True)
            write(
                p / "job.json",
                dict(
                    id=ident,
                    dataset=d["dataset"],
                    status="Queued",
                    stage="Preflight",
                    engine="COLMAP CPU",
                ),
            )
            threading.Thread(
                target=run_job, args=(p, dataset, False), daemon=True
            ).start()
        return jsonify(id=ident)
    except Exception as e:
        return error(e)


@bp.get("/api/studio/jobs")
def jobs():
    with LOCK:
        out = []
        for f in sorted((context.HOME / "jobs").glob("*/job.json")):
            d = read(f)
            log = f.parent / "job.log"
            if log.exists():
                with log.open("rb") as stream:
                    stream.seek(max(0, log.stat().st_size - 16000))
                    d["log"] = stream.read().decode(errors="replace")
            d["model"] = (f.parent / "model.ply").is_file()
            out.append(d)
        return jsonify(out)


@bp.get("/api/studio/model/<ident>")
def model(ident):
    try:
        return send_file(folder("jobs", ident) / "model.ply", as_attachment=True)
    except Exception as e:
        return error(e)


@bp.get("/api/studio/points/<ident>")
def points(ident):
    try:
        from plyfile import PlyData

        v = PlyData.read(str(folder("jobs", ident) / "model.ply"))["vertex"].data
        step = max(1, len(v) // 30000)
        return jsonify(
            np.column_stack([v[k][::step] for k in ("x", "y", "z")]).tolist()
        )
    except Exception as e:
        return error(e)
