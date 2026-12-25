"""Dashboard capture accept routes."""
import base64, json, os, re, secrets, subprocess, threading, time, shutil, sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from flask import Flask, render_template, request, jsonify, abort, send_file
from app import app, BASE, jobs, token, lock, pool, busy, ROOT, maintenance, capture_tasks, capture_qa_lock, dataset_records, record_path, paths_for, write_record, dataset_copy, migrate_dataset, dataset_summary, record_files
import app as context

@app.post("/api/capture/eco/accept")
def eco_accept():
    import base64

    d = request.get_json() or {}
    try:
        root = context.eco_path(d.get("session"))
        step = d.get("step", "")
        attempt = d.get("attempt", "")
        if not re.fullmatch(r"[a-z0-9_]{1,60}", step):
            raise ValueError("Invalid step")
        root.mkdir(parents=True, exist_ok=True)
        with capture_qa_lock:
            migrate_dataset(root)
            if step in ("calibration", "environment"):
                record = {"step": step, "state": "accepted", "kind": "setup"}
            else:
                if not re.fullmatch(r"[a-f0-9]{32}", attempt):
                    raise ValueError("No valid analyzed capture")
                folder = root / "attempts" / attempt
                q = json.loads((folder / "quality.json").read_text())
                optional_video = (d.get("deferReview") is True and
                                  q.get("geometry", {}).get("stage") == "video_annotation" and
                                  (root / "video/manifest.json").is_file())
                if (not q["passed"] and not optional_video) or q.get("step") != step:
                    raise ValueError(
                        "Photo or geometric quality failed; capture this view again"
                    )
                deferred = d.get("deferReview") is True
                if (
                    d.get("manualApproved") is not True
                    and d.get("autoApproved") is not True
                    and not deferred
                ):
                    raise ValueError("Final manual approval required")
                from capture_geometry import evaluate, prior_steps

                # Re-evaluate against current references under the same lock.
                image = (folder / "original.jpg").read_bytes()
                mask = (folder / "mask.png").read_bytes()
                revision = d.get(
                    "annotationRevision", d.get("annotation_revision")
                )
                if revision is not None:
                    try:
                        revision = int(revision)
                    except (TypeError, ValueError) as exc:
                        raise ValueError("Invalid annotation revision") from exc
                    recorded_revision = q.get("annotationRevision")
                    if (
                        recorded_revision is not None
                        and int(recorded_revision) != revision
                    ):
                        raise ValueError(
                            "Annotations changed since quality check; run quality checks again"
                        )
                    q["annotationRevision"] = revision
                state_raw = d.get("annotationState", d.get("annotation_state"))
                if state_raw is not None:
                    from annotation_model import (
                        validate_annotation_state,
                        validate_final_masks,
                    )

                    normalized_state = validate_annotation_state(state_raw)

                    def artifact_bytes(*names):
                        for filename in names:
                            path = folder / filename
                            if path.is_file():
                                return path.read_bytes()
                        return None

                    semantic_data = artifact_bytes(
                        "semantic_mask.png", "semantic.png"
                    )
                    if semantic_data is None:
                        raise ValueError(
                            "Capture has no final semantic mask; run quality checks again"
                        )
                    binary_data = artifact_bytes(
                        "binary_mask.png", "mask.png"
                    )
                    subject_data = artifact_bytes(
                        "subject_mask.png", "mask.png"
                    )
                    instance_data = artifact_bytes("instance_mask.png")
                    base_data = artifact_bytes("base_mask.png")
                    provided = {
                        "finalSemanticMask.png": d.get(
                            "finalSemanticMask", d.get("final_semantic_mask")
                        ),
                        "binary_mask.png": d.get(
                            "binaryMask", d.get("binary_mask")
                        ),
                        "subject_mask.png": d.get(
                            "subjectMask", d.get("subject_mask")
                        ),
                        "instance_mask.png": d.get(
                            "instanceMask", d.get("instance_mask")
                        ),
                        "base_mask.png": d.get(
                            "baseMask", d.get("base_semantic_mask")
                        ),
                    }
                    stored = {
                        "finalSemanticMask.png": semantic_data,
                        "binary_mask.png": artifact_bytes("binary_mask.png"),
                        "subject_mask.png": artifact_bytes("subject_mask.png"),
                        "instance_mask.png": instance_data,
                        "base_mask.png": base_data,
                    }
                    for name, value in provided.items():
                        if value is None:
                            continue
                        if isinstance(value, str):
                            try:
                                # Tolerate raw base64 and data: URLs.
                                if value.startswith("data:"):
                                    value = value.split(",", 1)[1]
                                supplied_mask = base64.b64decode(value, validate=True)
                            except Exception as exc:
                                raise ValueError("Invalid mask encoding") from exc
                        elif isinstance(value, (bytes, bytearray)):
                            supplied_mask = bytes(value)
                        else:
                            raise ValueError("Invalid mask payload")
                        if stored.get(name) != supplied_mask:
                            raise ValueError(
                                "Mask changed since quality check; run quality checks again"
                            )
                    import cv2
                    import numpy as np

                    decoded = cv2.imdecode(
                        np.frombuffer(image, np.uint8), cv2.IMREAD_COLOR
                    )
                    if decoded is None:
                        raise ValueError("Unreadable capture image")
                    validate_final_masks(
                        decoded.shape[:2],
                        normalized_state,
                        semantic_data,
                        binary_mask=binary_data,
                        subject_mask=subject_data,
                        instance_mask=instance_data,
                        base_semantic_mask=base_data,
                    )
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
                    q["annotationCount"] = len(normalized_state["annotations"])
                    q["objectCount"] = len(normalized_state["objects"])
                    q["classCount"] = len(normalized_state["classes"])
                    (folder / "quality.json").write_text(json.dumps(q))
                geometry_mask = (
                    (folder / "subject_mask.png").read_bytes()
                    if (folder / "subject_mask.png").is_file()
                    else mask
                )
                q["geometry"] = evaluate(
                    root,
                    step,
                    image,
                    geometry_mask,
                    (
                        (folder / "semantic.png").read_bytes()
                        if q.get("capture_target") == "head"
                        and (folder / "semantic.png").exists()
                        else None
                    ),
                )
                if not q["geometry"]["passed"]:
                    if q["geometry"].get("duplicate_suspected") is not False:
                        raise ValueError(
                            "Duplicate or unverified geometry; retake this view"
                        )
                    if "geometry" not in q.setdefault("warnings", []):
                        q["warnings"].append("geometry")
                video_frame = q["geometry"].get("stage") == "video_annotation"
                if video_frame:
                    q["warnings"] = [w for w in q.get("warnings", []) if w != "geometry"]
                    q["geometryVerified"] = False
                if d.get("autoApproved") is True and (
                    q.get("warnings")
                    or (not video_frame and not q.get("geometry", {}).get("passed"))
                    or q.get("mask_schema") not in ("roi-v2", "semantic-v2")
                ):
                    raise ValueError(
                        "Automatic acceptance requires clean semantic QA and geometry"
                    )
                if deferred and (
                    (not video_frame and not q.get("warnings"))
                    or d.get("autoApproved")
                    or d.get("manualApproved")
                ):
                    raise ValueError("Deferred review requires unresolved warnings")
                if (
                    q.get("warnings")
                    and d.get("warningsApproved") is not True
                    and not deferred
                ):
                    raise ValueError("Explicit warning approval required")
                q["warningsApproved"] = bool(
                    q.get("warnings") and d.get("warningsApproved")
                )
                old_path = record_path(root, step)
                old = json.loads(old_path.read_text()) if old_path.exists() else None
                record = {
                    "step": step,
                    "state": "review_pending" if deferred else "accepted",
                    "kind": "photo",
                    "group": "static_subject",
                    "quality": q,
                    "file": step + ".jpg",
                    "mask": step + ".jpg.png",
                    "targetAngle": d.get("targetAngle"),
                    "elevation": d.get("elevation"),
                    "manualApproved": d.get("manualApproved") is True,
                    "autoApproved": d.get("autoApproved") is True,
                }
                record["maskLayers"] = {
                    name: step + "." + name + ".png"
                    for name in ("semantic", "ignore", "trimap", "alpha")
                    if (folder / (name + ".png")).is_file()
                }
                artifact_specs = (
                    ("foreground", "foreground.png"),
                    ("binaryMask", "binary_mask.png"),
                    ("subjectMask", "subject_mask.png"),
                    ("semanticMask", "semantic_mask.png"),
                    ("instanceMask", "instance_mask.png"),
                    ("baseMask", "base_mask.png"),
                    ("annotations", "annotations.json"),
                    ("classes", "classes.json"),
                    ("objects", "objects.json"),
                    ("source", "source.jpg"),
                    ("light", "light.json"),
                )
                artifact_sources = {}
                for key, filename in artifact_specs:
                    path = folder / filename
                    if path.is_file():
                        record[key] = filename
                        artifact_sources[key] = path
                if video_frame:
                    temporal = d.get("temporal") or {}
                    keyframe = temporal.get("keyframe") is True or (old or {}).get("temporal", {}).get("keyframe") is True
                    for reference in temporal.get("references", []):
                        ref_step = reference.get("step", "")
                        if not re.fullmatch(r"middle_photo_[0-9]{3}", ref_step):
                            raise ValueError("Invalid learning reference")
                        ref_row = json.loads(record_path(root, ref_step).read_text())
                        if ref_row.get("temporal", {}).get("revision") != reference.get("revision"):
                            raise ValueError("Learning reference changed; reprocess frame")
                    parent = temporal.get("parent")
                    if parent and not keyframe:
                        parent_row = json.loads(record_path(root, parent).read_text()) if re.fullmatch(r"middle_photo_[0-9]{3}", parent) else {}
                        if not parent_row or parent_row.get("temporal", {}).get("stale") or parent_row.get("temporal", {}).get("revision",0) != temporal.get("parentRevision"):
                            raise ValueError("Temporal parent changed; reprocess frame")
                    record["temporal"] = {"keyframe": keyframe, "revision": (old or {}).get("temporal", {}).get("revision",0)+1,
                                          "parent": None if keyframe else parent, "parentRevision": temporal.get("parentRevision"),
                                          "confidence": temporal.get("confidence"), "stale": False,
                                          "references": temporal.get("references", []), "learningMode": temporal.get("learningMode"),
                                          "featureCoverage": temporal.get("featureCoverage"), "changedPixels": temporal.get("changedPixels"), "correctionPixels": temporal.get("correctionPixels"), "uncertainty": temporal.get("uncertainty"), "interpolationFraction": temporal.get("interpolationFraction")}
                record["workflowState"] = record["state"]
                pose = d.get("estimatedPose")
                if (
                    isinstance(pose, dict)
                    and pose.get("profile") in ("relaxed", "balanced", "precision")
                    and all(
                        type(pose.get(k)) in (int, float) and -180 <= pose[k] <= 180
                        for k in ("yaw", "pitch", "roll")
                    )
                ):
                    record["estimatedPose"] = {
                        k: pose[k] for k in ("yaw", "pitch", "roll", "profile")
                    }
                    record["estimatedPose"]["source"] = "browser_face_landmarker"
                if (
                    isinstance(pose, dict)
                    and pose.get("source") == "calibrated_turntable_pointer"
                    and type(pose.get("yaw")) in (int, float)
                    and -180 <= pose["yaw"] <= 180
                    and pose.get("profile") in ("relaxed", "balanced", "precision")
                ):
                    record["estimatedPose"] = {
                        "yaw": pose["yaw"],
                        "pitch": None,
                        "roll": None,
                        "profile": pose["profile"],
                        "source": "calibrated_turntable_pointer",
                    }
                record = paths_for(record)
                # Stage a candidate using a temporary copy of metadata and hard links.
                # Validate the two dependent views before touching the accepted files.
                import tempfile

                order = {"middle": 0, "upper": 1, "lower": 2}

                def key(s):
                    h, _, i = s.split("_")
                    return order[h], int(i)

                updates = []
                with tempfile.TemporaryDirectory(dir=root) as td:
                    stage = Path(td)
                    rows = [
                        r for r in dataset_records(root) if r.get("kind") == "photo"
                    ]
                    for r in rows:
                        if r["step"] == step:
                            continue
                        for name in record_files(r):
                            (stage / name).parent.mkdir(parents=True, exist_ok=True)
                            (stage / name).hardlink_to(root / name)
                        write_record(stage, r)
                    dataset_copy(folder / "original.jpg", stage / record["file"])
                    dataset_copy(folder / "mask.png", stage / record["mask"])
                    for name, dest in record["maskLayers"].items():
                        dataset_copy(folder / (name + ".png"), stage / dest)
                    for artifact_key, source in artifact_sources.items():
                        dataset_copy(source, stage / record[artifact_key])
                    write_record(stage, record)
                    following = sorted(
                        (r for r in rows if key(r["step"]) > key(step)),
                        key=lambda r: key(r["step"]),
                    )[:2]
                    for r in ([] if q["geometry"].get("stage") == "video_annotation" else following):
                        sem = r.get("maskLayers", {}).get("semantic")
                        geometry_path = r.get("subjectMask") or r["mask"]
                        g = evaluate(
                            stage,
                            r["step"],
                            (stage / r["file"]).read_bytes(),
                            (stage / geometry_path).read_bytes(),
                            (
                                (stage / sem).read_bytes()
                                if sem
                                and r.get("quality", {}).get("capture_target") == "head"
                                else None
                            ),
                        )
                        if not g["passed"] and (
                            r.get("state") != "review_pending"
                            or g.get("duplicate_suspected") is not False
                        ):
                            raise ValueError(
                                "Replacement conflicts with "
                                + r["step"]
                                + "; original capture preserved. Try a closer matching view."
                            )
                        r["quality"]["geometry"] = g
                        updates.append(r)
                if old:
                    backup = root / "history" / step / attempt
                    backup.mkdir(parents=True, exist_ok=False)
                    for name in (
                        *record_files(old),
                        str(old_path.relative_to(root)),
                    ):
                        source = root / name
                        if source.is_file():
                            dataset_copy(source, backup / name)
                dataset_copy(folder / "original.jpg", root / record["file"])
                dataset_copy(folder / "mask.png", root / record["mask"])
                for name, dest in record["maskLayers"].items():
                    dataset_copy(folder / (name + ".png"), root / dest)
                for key, source in artifact_sources.items():
                    dataset_copy(source, root / record[key])
                for r in updates:
                    write_record(root, r)
                shutil.rmtree(folder)
                (root / "manifest.json").unlink(missing_ok=True)
            write_record(root, record)
            if record.get("temporal", {}).get("keyframe"):
                from backend.capture.temporal import downstream
                for later in downstream(dataset_records(root), step, [f["step"] for f in sorted(json.loads((root / "video/manifest.json").read_text())["frames"], key=lambda f:f["sourceIndex"])]):
                    later.setdefault("temporal", {})["stale"] = True
                    write_record(root, later)
                for dependent in dataset_records(root):
                    if dependent["step"] != step and not dependent.get("temporal", {}).get("keyframe") and any(r.get("step") == step for r in dependent.get("temporal", {}).get("references", [])):
                        dependent["temporal"]["stale"] = True
                        write_record(root, dependent)
        return jsonify(record=record, path=str(root))
    except Exception as e:
        return jsonify(error=str(e)), 400
