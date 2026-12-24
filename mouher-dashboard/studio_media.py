"""Media import, editing, mask assessment and review routes."""
import json, os, re, shutil, subprocess, sys, threading, uuid
from pathlib import Path
import cv2
import numpy as np
from flask import jsonify, request, send_file
from subject_quality import analyze, apply_regions
import studio as context
from studio import bp, LOCK, RUNNING, ROOT, folder, read, write, error, command, frame_path, image_at, regions_for, png_bytes, resources

@bp.post("/api/studio/import")
def import_media():
    p = None
    try:
        f = request.files["media"]
        suffix = Path(f.filename or "").suffix.lower()
        if suffix not in (".mov", ".mp4", ".m4v", ".webm", ".jpg", ".jpeg", ".png"):
            raise ValueError("Choose MOV, MP4, M4V, WebM, JPEG or PNG")
        n = int(request.form.get("count", 48))
        if not 3 <= n <= 120:
            raise ValueError("Choose 3–120 candidate frames")
        method = request.form.get("method", "orbit")
        if method not in ("orbit", "turntable"):
            raise ValueError("Invalid capture method")
        if request.content_length is None or request.content_length > 2 * 1024**3:
            raise ValueError("Maximum upload is 2 GiB")
        if resources()["disk_free"] < request.content_length * 2 + 512 * 1024**2:
            raise ValueError("Insufficient free disk space")
        ident = uuid.uuid4().hex
        p = context.HOME / "media" / ident
        (p / "frames").mkdir(parents=True)
        (p / "masks").mkdir()
        source = p / ("original" + suffix)
        f.save(source)
        if suffix in (".jpg", ".jpeg", ".png"):
            im = cv2.imread(str(source))
            if im is None or im.shape[0] * im.shape[1] > 20_000_000:
                raise ValueError("Invalid or oversized image")
            if not cv2.imwrite(str(p / "frames/00000.jpg"), im):
                raise ValueError("Cannot save image")
        else:
            if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
                raise ValueError("Install FFmpeg and ffprobe")
            meta = json.loads(
                command(
                    ["ffprobe", "-v", "error", "-show_format", "-of", "json", source],
                    capture_output=True,
                    text=True,
                    timeout=30,
                ).stdout
            )
            duration = float(meta["format"]["duration"])
            if not 0 < duration <= 600:
                raise ValueError("Use video under 10 minutes")
            command(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-i",
                    source,
                    "-an",
                    "-vf",
                    "fps="
                    + str(n / duration)
                    + ",scale=2048:2048:force_original_aspect_ratio=decrease",
                    "-frames:v",
                    n,
                    "-start_number",
                    "0",
                    "-q:v",
                    "2",
                    p / "frames/%05d.jpg",
                ],
                timeout=600,
            )
        count = len(list((p / "frames").glob("*.jpg")))
        if count < (1 if suffix in (".jpg", ".jpeg", ".png") else 3):
            raise ValueError("Too few readable frames")
        m = dict(
            id=ident,
            name=Path(f.filename).name,
            count=count,
            method=method,
            source=source.name,
            approved=[],
        )
        write(p / "media.json", m)
        return jsonify(m)
    except Exception as e:
        if p:
            shutil.rmtree(p, ignore_errors=True)
        return error(e)


@bp.get("/api/studio/media")
def media_list():
    return jsonify([read(p) for p in sorted((context.HOME / "media").glob("*/media.json"))])


@bp.get("/api/studio/media/<ident>/<int:i>/<kind>")
def media_frame(ident, i, kind):
    try:
        p = folder("media", ident)
        frame = frame_path(p, i)
        if kind == "image":
            return send_file(frame, mimetype="image/jpeg")
        if kind == "mask":
            return send_file(
                p / "masks" / (frame.name + ".png"), mimetype="image/png", max_age=0
            )
        if kind == "foreground":
            im = image_at(p, i)
            mask = cv2.imread(str(p / "masks" / (frame.name + ".png")), 0)
            if mask is None:
                raise ValueError("Apply mask first")
            rgba = cv2.cvtColor(im, cv2.COLOR_BGR2BGRA)
            rgba[:, :, 3] = mask
            return send_file(
                __import__("io").BytesIO(png_bytes(rgba)),
                mimetype="image/png",
                as_attachment=True,
                download_name=frame.stem + "-foreground.png",
            )
        if kind == "regions":
            return send_file(
                __import__("io").BytesIO(png_bytes(regions_for(image_at(p, i)))),
                mimetype="image/png",
                max_age=0,
            )
        raise ValueError("Unknown image type")
    except Exception as e:
        return error(e)


@bp.post("/api/studio/edit")
def edit():
    try:
        d = request.get_json()
        with LOCK:
            p = folder("media", d["id"])
            i = d["index"]
            frame = frame_path(p, i)
            im = image_at(p, i)
            selected = d.get("selected", [])
            if not isinstance(selected, list) or any(
                type(x) is not int or not 0 <= x < 10 for x in selected
            ):
                raise ValueError("Invalid regions")
            import base64

            base = d.get("base")
            if base == "auto":
                q = analyze(
                    frame.read_bytes(),
                    [0.01, 0.01, 0.98, 0.98],
                    compact=True,
                    seed=d.get("seed"),
                )
                mask = (
                    cv2.imdecode(
                        np.frombuffer(base64.b64decode(q["mask"]), np.uint8), 0
                    )
                    // 255
                )
            elif base == "regions":
                mask = np.isin(regions_for(im), selected).astype(np.uint8)
            elif base == "existing":
                mask = cv2.imread(str(p / "masks" / (frame.name + ".png")), 0)
                if mask is None:
                    raise ValueError("No existing mask")
                mask = mask // 255
            elif base == "empty":
                mask = np.zeros(im.shape[:2], np.uint8)
            else:
                raise ValueError("Invalid mask base")
            mask = apply_regions(mask, d.get("polygons", []))
            # Independent measurements use the actual edited mask.
            q = assess(im, mask)
            (p / "masks" / (frame.name + ".png")).write_bytes(png_bytes(mask * 255))
            write(p / "masks" / (frame.name + ".json"), dict(qa=q, edit=d))
            m = read(p / "media.json")
            m["approved"] = [x for x in m["approved"] if x != i]
            write(p / "media.json", m)
            return jsonify(q)
    except Exception as e:
        return error(e)


def assess(im, mask):
    h, w = mask.shape
    y, x = np.where(mask)
    area = float(mask.mean())
    margin = (
        float(
            min(x.min() / w, y.min() / h, (w - 1 - x.max()) / w, (h - 1 - y.max()) / h)
        )
        if len(x)
        else 0
    )
    gray = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    inside = cv2.erode(mask, np.ones((5, 5), np.uint8)).astype(bool)
    pixels = gray[inside]
    sharp = float(cv2.Laplacian(gray, cv2.CV_32F)[inside].var()) if pixels.size else 0
    checks = dict(
        subject=0.02 <= area <= 0.85,
        framing=margin >= 0.015,
        resolution=min(h, w) >= 720,
        sharpness=sharp >= 45,
        lighting=bool(pixels.size and 45 <= pixels.mean() <= 215),
    )
    return dict(checks=checks, passed=all(checks.values()), area=area, sharpness=sharp)


@bp.post("/api/studio/propagate")
def propagate():
    # Optical flow baseline, not a semantic video model; every frame requires review.
    try:
        d = request.get_json()
        with LOCK:
            p = folder("media", d["id"])
            start = d["index"]
            frame = frame_path(p, start)
            m = read(p / "media.json")
            mask = cv2.imread(str(p / "masks" / (frame.name + ".png")), 0)
            if mask is None:
                raise ValueError("Apply a keyframe mask first")
            direction = d.get("direction", 1)
            if direction not in (-1, 1):
                raise ValueError("Invalid direction")
            stop = m["count"] if direction == 1 else -1
            prev = image_at(p, start)
            updated = []
            for i in range(start + direction, stop, direction):
                if i in m["approved"]:
                    break
                cur = image_at(p, i)
                if cur.shape != prev.shape:
                    break
                h, w = cur.shape[:2]
                size = (max(1, w // 4), max(1, h // 4))
                a = cv2.resize(cv2.cvtColor(cur, cv2.COLOR_BGR2GRAY), size)
                b = cv2.resize(cv2.cvtColor(prev, cv2.COLOR_BGR2GRAY), size)
                flow = cv2.calcOpticalFlowFarneback(
                    a, b, None, 0.5, 3, 15, 3, 5, 1.2, 0
                )
                flow = cv2.resize(flow, (w, h))
                flow[:, :, 0] *= w / size[0]
                flow[:, :, 1] *= h / size[1]
                x, y = np.meshgrid(
                    np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32)
                )
                mask = cv2.remap(
                    mask,
                    x + flow[:, :, 0],
                    y + flow[:, :, 1],
                    cv2.INTER_NEAREST,
                    borderMode=cv2.BORDER_CONSTANT,
                )
                f = frame_path(p, i)
                (p / "masks" / (f.name + ".png")).write_bytes(png_bytes(mask))
                write(
                    p / "masks" / (f.name + ".json"),
                    dict(qa=assess(cur, mask // 255), propagated=True),
                )
                updated.append(i)
                prev = cur
            return jsonify(updated=updated)
    except Exception as e:
        return error(e)


@bp.post("/api/studio/approve")
def approve():
    try:
        d = request.get_json()
        with LOCK:
            p = folder("media", d["id"])
            i = d["index"]
            f = frame_path(p, i)
            if d.get("confirmed") is not True:
                raise ValueError("Manual confirmation required")
            q = read(p / "masks" / (f.name + ".json"))["qa"]
            if not q["passed"]:
                raise ValueError("Automatic QA failed")
            m = read(p / "media.json")
            m["approved"] = sorted(set(m["approved"] + [i]))
            write(p / "media.json", m)
            return jsonify(m)
    except Exception as e:
        return error(e)


@bp.get("/api/studio/media/<ident>/<int:i>/review")
def frame_review(ident, i):
    try:
        p = folder("media", ident)
        f = frame_path(p, i)
        q = p / "masks" / (f.name + ".json")
        return jsonify(read(q) if q.exists() else {"qa": None})
    except Exception as e:
        return error(e)
