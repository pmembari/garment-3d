"""Dashboard capture review routes."""
import base64, json, os, re, secrets, subprocess, threading, time, shutil, sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from flask import Flask, render_template, request, jsonify, abort, send_file
from app import app, BASE, jobs, token, lock, pool, busy, ROOT, maintenance, capture_tasks, capture_qa_lock, dataset_records, record_path, paths_for, write_record, dataset_copy, migrate_dataset, dataset_summary, record_files
import app as context

@app.post("/api/capture/eco/review")
def eco_review():
    import base64

    d = request.get_json() or {}
    try:
        root = context.eco_path(d.get("session"))
        step = d.get("step", "")
        if not re.fullmatch(r"(middle|upper|lower)_photo_[0-9]{3}", step):
            raise ValueError("Invalid photo step")
        with capture_qa_lock:
            migrate_dataset(root)
            row = json.loads(record_path(root, step).read_text())
            from subject_quality import validate_light_adjustments
            payload = dict(
                record=row,
                image=base64.b64encode((root / row["file"]).read_bytes()).decode(
                    "ascii"
                ),
                mask=base64.b64encode((root / row["mask"]).read_bytes()).decode(
                    "ascii"
                ),
            )
            for key in (
                "foreground",
                "binaryMask",
                "subjectMask",
                "semanticMask",
                "instanceMask",
                "baseMask",
            ):
                relative = row.get(key)
                if relative and (root / relative).is_file():
                    payload[key] = base64.b64encode(
                        (root / relative).read_bytes()
                    ).decode("ascii")
            if row.get("source") and (root / row["source"]).is_file():
                payload["sourceImage"] = base64.b64encode(
                    (root / row["source"]).read_bytes()
                ).decode("ascii")
            if row.get("light") and (root / row["light"]).is_file():
                try:
                    light_doc = json.loads((root / row["light"]).read_text())
                    payload["lightAdjustments"] = validate_light_adjustments(
                        light_doc.get("adjustments")
                    )
                except (ValueError, json.JSONDecodeError):
                    payload["lightAdjustments"] = None
            if row.get("annotations") and (root / row["annotations"]).is_file():
                from annotation_model import DEFAULT_CLASSES

                annotation_file = json.loads(
                    (root / row["annotations"]).read_text()
                )
                class_file = (
                    json.loads((root / row["classes"]).read_text())
                    if row.get("classes") and (root / row["classes"]).is_file()
                    else {}
                )
                object_file = (
                    json.loads((root / row["objects"]).read_text())
                    if row.get("objects") and (root / row["objects"]).is_file()
                    else {}
                )
                payload["annotationState"] = {
                    "version": annotation_file.get("version", 2),
                    "coordinateSystem": "normalized",
                    "classes": class_file.get("classes", DEFAULT_CLASSES),
                    "objects": object_file.get("objects", []),
                    "annotations": annotation_file.get("annotations", []),
                    "activeClassId": annotation_file.get("activeClassId", 3),
                    "activeObjectId": annotation_file.get("activeObjectId"),
                }
            return jsonify(payload)
    except Exception as e:
        return jsonify(error=str(e)), 400


@app.post("/api/capture/eco/temporal")
def eco_temporal():
    import cv2
    import numpy as np
    from backend.capture.temporal import propagate
    d = request.get_json() or {}
    try:
        root = context.eco_path(d.get("session"))
        step, parent = d.get("step"), d.get("parent")
        with capture_qa_lock:
            manifest = json.loads((root / "video/manifest.json").read_text())
            ids = [r["step"] for r in sorted(manifest["frames"],key=lambda f:f["sourceIndex"])]
            if step not in ids or parent not in ids or abs(ids.index(step)-ids.index(parent)) != 1:
                raise ValueError("Temporal propagation requires adjacent sampled frames")
            row = json.loads(record_path(root, parent).read_text())
            if row.get("temporal", {}).get("stale"):
                raise ValueError("Parent mask is stale")
            previous = cv2.imread(str(root / row["file"]))
            current = cv2.imread(str(root / "video/frames" / (step+".jpg")))
            labels = cv2.imread(str(root / row["semanticMask"]), cv2.IMREAD_GRAYSCALE)
            fresh = cv2.imdecode(np.frombuffer(base64.b64decode(d["fresh"], validate=True),np.uint8),cv2.IMREAD_GRAYSCALE)
            if any(a is None for a in (previous,current,labels,fresh)):
                raise ValueError("Missing temporal image or mask")
            edge = int(d.get("edge",8))
            if not 0 <= edge <= 30:
                raise ValueError("Edge tolerance must be 0–30 pixels")
            state = json.loads((root / row["classes"]).read_text())
            result, confidence = propagate(previous,current,labels,fresh,edge)
            ok, png = cv2.imencode(".png",result)
            if not ok:
                raise ValueError("Cannot encode propagated mask")
            return jsonify(mask=base64.b64encode(png.tobytes()).decode("ascii"),
                           classes=state["classes"], confidence=confidence,
                           parent=parent, parentRevision=row.get("temporal",{}).get("revision",0))
    except Exception as e:
        return jsonify(error=str(e)),400


@app.post("/api/capture/eco/projects")
def eco_projects():
    base = Path.home() / "mouher/captures/eco"
    projects = []
    with capture_qa_lock:
        for folder in sorted(base.glob("*")):
            if folder.is_symlink() or not folder.is_dir() or not re.fullmatch(r"[a-f0-9-]{36}", folder.name):
                continue
            try:
                manifest = json.loads((folder / "video/manifest.json").read_text())
                projects.append(dict(id=folder.name, frames=len(manifest["frames"]),
                                     saved=len(dataset_records(folder)), modified=folder.stat().st_mtime))
            except (OSError, ValueError, KeyError):
                continue
    return jsonify(projects=sorted(projects,key=lambda p:p["modified"],reverse=True),build=context.BUILD_REVISION)


@app.post("/api/capture/eco/diagnostics")
def eco_diagnostics():
    try:
        root = context.eco_path((request.get_json() or {}).get("session"))
        with capture_qa_lock:
            exists = root.is_dir()
            manifest = root / "video/manifest.json"
            frames = json.loads(manifest.read_text())["frames"] if manifest.is_file() else []
            rows = dataset_records(root) if exists else []
            return jsonify(session=root.name,path=str(root),exists=exists,frames=len(frames),
                           saved=len(rows),build=context.BUILD_REVISION)
    except Exception as e:
        return jsonify(error=str(e)),400


@app.post("/api/capture/eco/export-preview")
def eco_export_preview():
    try:
        from capture_export import preview_frame
        d = request.get_json() or {}
        root = context.eco_path(d.get("session"))
        if not root.is_dir():
            raise ValueError("Capture session not found: " + root.name)
        with capture_qa_lock:
            return jsonify(preview_frame(root,d))
    except Exception as e:
        return jsonify(error=str(e)),400


@app.post("/api/capture/eco/extract")
def eco_extract():
    d = request.get_json() or {}
    try:
        root = context.eco_path(d.get("session"))
        if not root.is_dir():
            raise ValueError("Capture session not found: " + root.name + " at " + str(root))
        from capture_export import extract_session

        with capture_qa_lock:
            migrate_dataset(root)
            if d.get("prepareGaussian") is True:
                from backend.capture.gaussian_export import prepare_gaussian
                result = prepare_gaussian(root, d)
            else:
                result = extract_session(root, d)
        return jsonify(result)
    except Exception as e:
        return jsonify(error=str(e)), 400


@app.post("/api/capture/eco/approve-review")
def eco_approve_review():
    d = request.get_json() or {}
    try:
        root = context.eco_path(d.get("session"))
        with capture_qa_lock:
            row = json.loads(record_path(root, d.get("step", "")).read_text())
            if (
                row.get("state") != "review_pending"
                or d.get("manualApproved") is not True
                or d.get("warningsApproved") is not True
            ):
                raise ValueError("Explicit review approval required")
            row["state"] = "accepted"
            row["workflowState"] = "accepted"
            row["manualApproved"] = True
            row["quality"]["warningsApproved"] = True
            write_record(root, row)
            (root / "manifest.json").unlink(missing_ok=True)
        return jsonify(record=row)
    except Exception as e:
        return jsonify(error=str(e)), 400


@app.post("/api/capture/eco/discard")
def eco_discard():
    d = request.get_json() or {}
    try:
        root = context.eco_path(d.get("session"))
        attempt = d.get("attempt", "")
        if not re.fullmatch(r"[a-f0-9]{32}", attempt):
            raise ValueError("Invalid attempt")
        with capture_qa_lock:
            folder = root / "attempts" / attempt
            if folder.is_dir():
                shutil.rmtree(folder)
        return jsonify(ok=True)
    except Exception as e:
        return jsonify(error=str(e)), 400


@app.post("/api/capture/eco/session")
def eco_session():
    try:
        root = context.eco_path((request.get_json() or {}).get("session"))
        with capture_qa_lock:
            migrate_dataset(root)
            return jsonify(records=dataset_records(root), path=str(root))
    except Exception as e:
        return jsonify(error=str(e)), 400


@app.post("/api/capture/eco/manifest")
def eco_manifest():
    d = request.get_json() or {}
    try:
        root = context.eco_path(d.get("session"))
        root.mkdir(parents=True, exist_ok=True)
        with capture_qa_lock:
            migrate_dataset(root)
            d["steps"] = dataset_records(root)
            if any(r.get("state") == "review_pending" for r in d["steps"]):
                raise ValueError("Resolve all deferred reviews before exporting")
            d["storageVersion"] = 2
            (root / "manifest.json").write_text(json.dumps(d, indent=2))
        return jsonify(path=str(root / "manifest.json"))
    except Exception as e:
        return jsonify(error=str(e)), 400


@app.get("/api/capture/datasets")
def capture_datasets():
    base = Path.home() / "mouher/captures/eco"
    with capture_qa_lock:
        return jsonify(
            datasets=[
                dataset_summary(p)
                for p in sorted(base.glob("*"))
                if p.is_dir()
                and not p.is_symlink()
                and re.fullmatch(r"[a-f0-9-]{36}", p.name)
            ]
        )
