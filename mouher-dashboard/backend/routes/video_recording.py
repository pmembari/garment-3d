"""Local video ingest and raw-frame storage; never auto-approve frames."""
import json
import math
import shutil
import tempfile
import uuid
from pathlib import Path
import cv2
from flask import request, jsonify, send_file

MAX_BYTES = 250 * 1024 * 1024
MAX_FRAMES = 999
FULL_HD = (1920, 1080)


def parse_sampling(value):
    if value == "native":
        return value
    if isinstance(value, str) and value.startswith(("stride:", "target:", "interval:")):
        mode, raw = value.split(":", 1)
        n = float(raw)
        if not math.isfinite(n) or n <= 0:
            raise ValueError("Sampling parameter must be positive")
        if mode in ("stride", "target") and (n != int(n) or n > (MAX_FRAMES if mode == "target" else 100000)):
            raise ValueError("Invalid sampling count")
        if mode == "interval" and not 1/240 <= n <= 3600:
            raise ValueError("Interval must be 1/240 to 3600 seconds")
        return mode + ":" + str(n)
    if isinstance(value, bool):
        raise ValueError("Invalid sampling FPS")
    try:
        fps = float(value)
    except (TypeError, ValueError):
        raise ValueError("Sampling FPS must be between 0.1 and 240") from None
    if not math.isfinite(fps) or not 0.1 <= fps <= 240:
        raise ValueError("Sampling FPS must be between 0.1 and 240")
    return fps


def extract_video(source, directory, sampling, expected_size=FULL_HD):
    sampling = parse_sampling(sampling)
    cap = cv2.VideoCapture(str(source))
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS))
        if not cap.isOpened() or not math.isfinite(fps) or fps <= 0 or fps > 240:
            raise ValueError("Video cannot be decoded or source FPS is unavailable")
        mode = sampling.split(":")[0] if isinstance(sampling, str) else "fps"
        parameter = float(sampling.split(":")[1]) if isinstance(sampling, str) and ":" in sampling else None
        targets = None
        if mode == "target":
            count = 0
            while cap.grab():
                count += 1
            cap.release()
            cap = cv2.VideoCapture(str(source))
            n = min(int(parameter), count)
            targets = {round(i * (count - 1) / max(1, n - 1)) for i in range(n)}
        effective = (fps if mode == "native" else fps / parameter if mode == "stride" else
                     min(fps, 1 / parameter) if mode == "interval" else
                     min(fps, fps * parameter / max(1, count)) if mode == "target" else min(float(sampling), fps))
        timestamp_basis = "decoder_pts"
        previous_time = -1.0
        frames = []
        index = 0
        next_time = 0.0
        directory.mkdir()
        while True:
            ok, image = cap.read()
            if not ok:
                break
            height, width = image.shape[:2]
            if (width, height) != expected_size:
                raise ValueError(f"Full HD required: decoded frame {index} is {width}x{height}, expected {expected_size[0]}x{expected_size[1]}. No resizing is performed.")
            timestamp = float(cap.get(cv2.CAP_PROP_POS_MSEC)) / 1000
            if not math.isfinite(timestamp) or timestamp < 0 or timestamp <= previous_time:
                timestamp_basis = "mixed_decoder_and_nominal"
                timestamp = max(index / fps, previous_time + 1 / fps)
            previous_time = timestamp
            selected = (True if mode == "native" else index % int(parameter) == 0 if mode == "stride" else
                        index in targets if mode == "target" else timestamp + 1e-8 >= next_time)
            if selected:
                if len(frames) >= MAX_FRAMES:
                    raise ValueError("Too many sampled frames; shorten clip or reduce sampling FPS")
                step = f"middle_photo_{len(frames):03d}"
                if not cv2.imwrite(str(directory / (step + ".jpg")), image, [cv2.IMWRITE_JPEG_QUALITY, 95]):
                    raise ValueError("Could not save raw frame")
                frames.append(dict(step=step, sourceIndex=index, timestamp=timestamp))
                next_time = (math.floor(timestamp * effective + 1e-8) + 1) / effective
            index += 1
        if not frames:
            raise ValueError("No decodable video frames")
        return dict(width=expected_size[0], height=expected_size[1], sourceFps=fps, requestedSamplingFps=effective if isinstance(sampling,str) else sampling, samplingSpec=sampling, effectiveSamplingFps=effective,
                    decodedFrames=index, frames=frames, durationSeconds=previous_time+1/fps, timestampBasis=timestamp_basis)
    finally:
        cap.release()


def register(app, eco_path):
    from backend.routes.video_editing import register_editor
    register_editor(app, eco_path, extract_video, parse_sampling)
    from backend.routes.frame_manager import register_manager
    register_manager(app, eco_path)
    from backend.routes.yolo_segmentation import register_yolo
    register_yolo(app, eco_path)
    from backend.routes.fewshot_segmentation import register_fewshot
    register_fewshot(app, eco_path)
    from backend.routes.segmentation_models import register_models
    register_models(app)
    from backend.routes.concept_segmentation import register_concepts
    register_concepts(app, eco_path)
    from backend.routes.local_ai_runtime import register_local_runtime
    register_local_runtime(app, eco_path)

    @app.post("/api/capture/video/upload")
    def video_upload():
        try:
            if request.content_length is None or request.content_length > MAX_BYTES:
                return jsonify(error="Video exceeds 250 MiB request limit"), 413
            root = eco_path(request.form.get("session"))
            sampling = parse_sampling(request.form.get("sampling", "30"))
            item = request.files["video"]
            suffix = Path(item.filename or "").suffix.lower()
            if suffix not in (".webm", ".mp4", ".mov", ".m4v", ".avi"):
                raise ValueError("Unsupported video extension")
            root.mkdir(parents=True, exist_ok=True)
            if (root / "video").exists() or (root / "metadata").exists():
                raise ValueError("Start a new video session to preserve existing frames")
            with tempfile.TemporaryDirectory(dir=root) as temp:
                staging = Path(temp) / "video"
                staging.mkdir()
                original = staging / ("original" + suffix)
                item.save(original)
                manifest = extract_video(original, staging / "frames", sampling)
                manifest["original"] = original.name
                (staging / "manifest.json").write_text(json.dumps(manifest, indent=2))
                staging.rename(root / "video")
            return jsonify(manifest)
        except (ValueError, OSError, KeyError) as exc:
            return jsonify(error=str(exc)), 400

    @app.post("/api/capture/video/resample")
    def video_resample():
        destination = None
        try:
            data = request.get_json() or {}
            source_root = eco_path(data.get("session"))
            sampling = parse_sampling(data.get("sampling"))
            source_dir = source_root / "video"
            old = json.loads((source_dir / "manifest.json").read_text())
            original = old.get("original", "")
            if original not in {"original" + ext for ext in (".webm", ".mp4", ".mov", ".m4v", ".avi")}:
                raise ValueError("Invalid original video reference")
            session = str(uuid.uuid4())
            new_root = eco_path(session)
            new_root.mkdir(parents=True, exist_ok=False)
            destination = new_root
            with tempfile.TemporaryDirectory(dir=new_root) as temp:
                staging = Path(temp) / "video"
                staging.mkdir()
                shutil.copy2(source_dir / original, staging / original)
                edited = old.get("editProject")
                size = (old["width"], old["height"]) if edited else FULL_HD
                manifest = extract_video(staging / original, staging / "frames", sampling, size)
                manifest.update(original=original, parentSession=source_root.name)
                if edited:
                    manifest["editProject"] = edited
                (staging / "manifest.json").write_text(json.dumps(manifest, indent=2))
                staging.rename(new_root / "video")
            from backend.capture.resample_reuse import reuse_records
            reused = reuse_records(source_root, new_root, old, manifest)
            return jsonify(session=session, manifest=manifest, reused=reused)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            if destination is not None:
                shutil.rmtree(destination, ignore_errors=True)
            return jsonify(error=str(exc)), 400

    @app.post("/api/capture/video/session")
    def video_session():
        try:
            root = eco_path((request.get_json() or {}).get("session"))
            path = root / "video" / "manifest.json"
            return jsonify(json.loads(path.read_text()) if path.is_file() else {"frames": []})
        except (ValueError, OSError) as exc:
            return jsonify(error=str(exc)), 400

    @app.post("/api/capture/video/frame")
    def video_frame():
        try:
            data = request.get_json() or {}
            root = eco_path(data.get("session"))
            manifest = json.loads((root / "video" / "manifest.json").read_text())
            step = data.get("step")
            if step not in {row["step"] for row in manifest["frames"]}:
                raise ValueError("Unknown raw frame")
            return send_file(root / "video" / "frames" / (step + ".jpg"), mimetype="image/jpeg")
        except (ValueError, OSError) as exc:
            return jsonify(error=str(exc)), 400
