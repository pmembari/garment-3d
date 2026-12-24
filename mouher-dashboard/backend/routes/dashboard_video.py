"""Dashboard video routes."""
import base64, json, os, re, secrets, subprocess, threading, time, shutil, sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from flask import Flask, render_template, request, jsonify, abort, send_file
from app import app, BASE, jobs, token, lock, pool, busy, ROOT, maintenance, capture_tasks, capture_qa_lock, dataset_records, record_path, paths_for, write_record, dataset_copy, migrate_dataset, dataset_summary, record_files


@app.post("/api/capture/files")
def capture_files():
    try:
        home = Path.home().resolve()
        p = (
            Path((request.get_json() or {}).get("path") or home)
            .expanduser()
            .resolve(strict=True)
        )
        if not p.is_relative_to(home) or not p.is_dir():
            raise ValueError("Choose a directory inside home")
        children = [
            dict(name=x.name, path=str(x), directory=x.is_dir())
            for x in sorted(p.iterdir(), key=lambda x: x.name.casefold())
            if not x.name.startswith(".")
            and not x.is_symlink()
            and (
                x.is_dir()
                or x.is_file()
                and x.suffix.lower() in (".mp4", ".mov", ".m4v", ".webm", ".avi")
            )
        ]
        return jsonify(
            path=str(p),
            parent=str(p.parent) if p != home else None,
            children=children[:1000],
        )
    except (OSError, ValueError, TypeError) as e:
        return jsonify(error=str(e)), 400


def capture_worker(ident, source, mode, checks, maximum):
    try:
        from capture_quality import process

        def progress(message):
            with lock:
                capture_tasks[ident]["message"] = message

        report = process(
            source,
            Path.home() / "mouher/captures" / ident,
            mode,
            checks,
            maximum,
            progress,
        )
        with lock:
            capture_tasks[ident].update(
                status="Completed" if report["accepted"] else "Review required",
                report=report,
            )
    except Exception as e:
        with lock:
            capture_tasks[ident].update(status="Failed", message=str(e))


@app.post("/api/capture")
def capture_start():
    import uuid

    d = request.get_json() or {}
    try:
        source = Path(d.get("source", "")).expanduser().resolve(strict=True)
        if (
            not source.is_file()
            or not source.is_relative_to(Path.home().resolve())
            or source.suffix.lower() not in (".mp4", ".mov", ".m4v", ".webm", ".avi")
        ):
            raise ValueError("Select a local video inside home")
        checks = d.get("checks", {})
        mode = d.get("mode", "human")
        maximum = int(d.get("maximum", 152))
        if (
            not isinstance(checks, dict)
            or mode not in ("human", "mannequin", "product", "motion")
            or not 3 <= maximum <= 300
        ):
            raise ValueError("Invalid capture settings")
    except (ValueError, OSError, TypeError) as e:
        return jsonify(error=str(e)), 400
    with lock:
        if any(t["status"] == "Running" for t in capture_tasks.values()):
            return jsonify(error="Capture analysis already running"), 409
        ident = uuid.uuid4().hex
        capture_tasks[ident] = {"status": "Running", "message": "Checking video"}
        pool.submit(capture_worker, ident, str(source), mode, checks, maximum)
    return jsonify(id=ident), 202


@app.get("/api/capture/<ident>")
def capture_status(ident):
    with lock:
        if ident not in capture_tasks:
            abort(404)
        return jsonify(capture_tasks[ident])
