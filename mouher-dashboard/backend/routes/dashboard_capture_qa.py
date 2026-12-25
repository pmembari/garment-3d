"""Dashboard capture qa routes."""
import base64, json, os, re, secrets, subprocess, threading, time, shutil, sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from flask import Flask, render_template, request, jsonify, abort, send_file
from app import app, BASE, jobs, token, lock, pool, busy, ROOT, maintenance, capture_tasks, capture_qa_lock, dataset_records, record_path, paths_for, write_record, dataset_copy, migrate_dataset, dataset_summary, record_files
import app as context

@app.post("/api/capture/annotation-regions")
def annotation_regions():
    try:
        if request.content_length is None or request.content_length > 20 * 1024 * 1024:
            return jsonify(error="Image request too large"), 413
        import cv2, numpy as np, base64
        from studio import regions_for

        image = cv2.imdecode(
            np.frombuffer(request.files["image"].read(), np.uint8), cv2.IMREAD_COLOR
        )
        if image is None or image.shape[0] * image.shape[1] > 20000000:
            raise ValueError("Invalid or oversized image")
        labels = regions_for(image)
        ok, png = cv2.imencode(".png", labels)
        if not ok:
            raise ValueError("Region encoding failed")
        return jsonify(labels=base64.b64encode(png).decode("ascii"))
    except Exception as e:
        return jsonify(error=str(e)), 400


@app.post("/api/capture/subject-quality")
def capture_subject_quality():
    if request.content_length is None or request.content_length > 20 * 1024 * 1024:
        return jsonify(error="Image request too large"), 413
    if not capture_qa_lock.acquire(blocking=False):
        return jsonify(error="Another image is being analyzed"), 409
    try:
        from annotation_model import validate_annotation_state
        from subject_quality import analyze, validate_light_adjustments

        def form_json(name, default=None):
            raw = request.form.get(name)
            if raw is None or raw == "":
                return default
            try:
                return json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ValueError("Invalid JSON in " + name) from exc

        def uploaded(name):
            item = request.files.get(name)
            return item.read() if item is not None else None

        image = request.files["image"].read()
        box = form_json("box")
        if box is None:
            raise ValueError("Subject box is required")

        state_data = form_json("annotation_state")
        if state_data is None:
            state_data = form_json("semantic_annotations")
        if state_data is None:
            classes = form_json("annotation_classes")
            objects = form_json("annotation_objects")
            annotations = form_json("annotations")
            if classes is not None or annotations is not None:
                state_data = {
                    "version": int(request.form.get("annotation_schema_version", 2)),
                    "classes": classes or [],
                    "objects": objects or [],
                    "annotations": annotations or [],
                }
        if state_data is None and request.form.get("annotations"):
            state_data = form_json("annotations")
        normalized_state = (
            validate_annotation_state(
                state_data,
                schema_version=request.form.get("annotation_schema_version"),
            )
            if state_data is not None
            else None
        )

        final_semantic = uploaded("final_semantic_mask") or uploaded(
            "annotated_semantic_mask"
        )
        binary_upload = uploaded("binary_mask")
        subject_upload = uploaded("subject_mask")
        instance_upload = uploaded("instance_mask")
        base_upload = uploaded("base_semantic_mask") or uploaded("base_mask")
        light_adjustments = validate_light_adjustments(
            form_json("light_adjustments")
        )
        source_upload = uploaded("source_image")
        if source_upload is not None:
            import cv2
            import numpy as np

            source_decoded = cv2.imdecode(
                np.frombuffer(source_upload, np.uint8), cv2.IMREAD_COLOR
            )
            adjusted_decoded = cv2.imdecode(
                np.frombuffer(image, np.uint8), cv2.IMREAD_COLOR
            )
            if (
                source_decoded is None
                or adjusted_decoded is None
                or source_decoded.shape[:2] != adjusted_decoded.shape[:2]
            ):
                raise ValueError(
                    "Original source image must match adjusted capture dimensions"
                )

        if request.form.get("eco") != "1":
            if request.form.get("setup_preview") == "1":
                q = analyze(
                    image,
                    box,
                    compact=True,
                    regions=form_json("regions", []),
                    manual=request.form.get("manual") == "1",
                    seed=form_json("seed"),
                    prompts=form_json("prompts", []),
                    strokes=form_json("strokes", []),
                    selected=form_json("selected"),
                    mobile_mask=uploaded("mobile_mask"),
                    mobile_model=request.form.get("mobile_model"),
                    mobile_roi=form_json("mobile_roi"),
                    semantic_raw=uploaded("semantic_mask"),
                    mobile_classes=form_json("mobile_classes"),
                    capture_target=request.form.get("capture_target"),
                    annotation_state=normalized_state,
                    final_semantic_mask=final_semantic,
                    binary_mask=binary_upload,
                    subject_mask=subject_upload,
                    instance_mask=instance_upload,
                    base_semantic_mask=base_upload,
                )
                q.pop("sidecars", None)
                q.pop("foreground", None)
                mask = q.pop("mask")
                return jsonify(report=q, mask=mask, attempt=None)
            q = analyze(
                image,
                box,
                compact=True,
                regions=form_json("regions", []),
                manual=request.form.get("manual") == "1",
                seed=form_json("seed"),
                prompts=form_json("prompts", []),
                strokes=form_json("strokes", []),
                selected=form_json("selected"),
                mobile_mask=uploaded("mobile_mask"),
                mobile_model=request.form.get("mobile_model"),
                mobile_roi=form_json("mobile_roi"),
                semantic_raw=uploaded("semantic_mask"),
                mobile_classes=form_json("mobile_classes"),
                capture_target=request.form.get("capture_target"),
            )
            q.pop("sidecars", None)
            q.pop("foreground", None)
            mask = q.pop("mask")
            return jsonify(report=q, mask=mask, attempt=None)

        root = context.eco_path(request.form["session"])
        migrate_dataset(root)
        attempt = secrets.token_hex(16)
        q = analyze(
            image,
            box,
            compact=True,
            regions=form_json("regions", []),
            manual=request.form.get("manual") == "1",
            seed=form_json("seed"),
            prompts=form_json("prompts", []),
            strokes=form_json("strokes", []),
            selected=form_json("selected"),
            mobile_mask=uploaded("mobile_mask"),
            mobile_model=request.form.get("mobile_model"),
            mobile_roi=form_json("mobile_roi"),
            semantic_raw=uploaded("semantic_mask"),
            mobile_classes=form_json("mobile_classes"),
            capture_target=request.form.get("capture_target"),
            annotation_state=normalized_state,
            final_semantic_mask=final_semantic,
            binary_mask=binary_upload,
            subject_mask=subject_upload,
            instance_mask=instance_upload,
            base_semantic_mask=base_upload,
        )
        from scene_metadata import validate_scene

        q["sceneObjects"] = validate_scene(form_json("scene_objects", []))
        q["workflowState"] = "qa_completed"
        if light_adjustments is not None:
            q["lightAdjustments"] = light_adjustments
        revision = request.form.get("annotation_revision")
        if revision is not None:
            try:
                q["annotationRevision"] = int(revision)
            except ValueError as exc:
                raise ValueError("Invalid annotation revision") from exc
        sidecars = q.pop("sidecars", {})
        q.pop("foreground", None)
        mask = base64.b64decode(q.pop("mask"))
        step = request.form.get("step", "")
        if not re.fullmatch(r"(middle|upper|lower)_photo_[0-9]{3}", step):
            raise ValueError("Invalid photo step")
        video_manifest = root / "video/manifest.json"
        video_frame = video_manifest.is_file() and step in {f["step"] for f in json.loads(video_manifest.read_text())["frames"]}
        if q["passed"] or video_frame:
            from capture_geometry import evaluate

            geometry_mask = (
                base64.b64decode(sidecars["subject_mask"])
                if "subject_mask" in sidecars
                else mask
            )
            q["geometry"] = evaluate(
                root,
                step,
                image,
                geometry_mask,
                (
                    base64.b64decode(sidecars["semantic"])
                    if q.get("capture_target") == "head" and "semantic" in sidecars
                    else None
                ),
            )
            if not q["geometry"]["passed"]:
                if q["geometry"].get("duplicate_suspected") is False:
                    q.setdefault("warnings", []).append("geometry")
                else:
                    q["passed"] = False
        if q["passed"] or video_frame:
            q["step"] = step
            folder = root / "attempts" / attempt
            folder.mkdir(parents=True, exist_ok=False)
            (folder / "original.jpg").write_bytes(image)
            (folder / "mask.png").write_bytes(mask)
            if light_adjustments is not None and any(
                abs(float(v)) > 1e-9 for v in light_adjustments.values()
            ):
                (folder / "light.json").write_text(
                    json.dumps(
                        {"version": 1, "adjustments": light_adjustments},
                        indent=2,
                    )
                )
                if source_upload is not None:
                    (folder / "source.jpg").write_bytes(source_upload)
            for name, data in sidecars.items():
                if not re.fullmatch(r"[a-z_]{1,40}", name):
                    raise ValueError("Invalid mask sidecar name")
                (folder / (name + ".png")).write_bytes(base64.b64decode(data))
            if normalized_state is not None:
                (folder / "annotations.json").write_text(
                    json.dumps(
                        {
                            "version": normalized_state["version"],
                            "coordinateSystem": "normalized",
                            "annotations": normalized_state["annotations"],
                            "activeClassId": normalized_state["activeClassId"],
                            "activeObjectId": normalized_state["activeObjectId"],
                        },
                        indent=2,
                    )
                )
                (folder / "classes.json").write_text(
                    json.dumps(
                        {
                            "version": normalized_state["version"],
                            "classes": normalized_state["classes"],
                        },
                        indent=2,
                    )
                )
                (folder / "objects.json").write_text(
                    json.dumps(
                        {
                            "version": normalized_state["version"],
                            "objects": normalized_state["objects"],
                        },
                        indent=2,
                    )
                )
            (folder / "quality.json").write_text(json.dumps(q))
        return jsonify(
            report=q,
            attempt=attempt if q["passed"] or q.get("geometry", {}).get("stage") == "video_annotation" else None,
            mask=base64.b64encode(mask).decode("ascii"),
        )
    except Exception as e:
        return jsonify(error=str(e)), 400
    finally:
        capture_qa_lock.release()
