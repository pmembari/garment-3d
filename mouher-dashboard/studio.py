"""Local non-destructive media studio and resource-aware sparse reconstruction."""

import json, os, re, shutil, subprocess, sys, threading, uuid
from pathlib import Path
import cv2
import numpy as np
from flask import Blueprint, jsonify, request, render_template, send_file
from subject_quality import analyze, apply_regions
from dataset_storage import (
    records as dataset_records,
    migrate as migrate_dataset,
)

bp = Blueprint("studio", __name__)
HOME = Path.home() / "mouher" / "studio"
CAPTURES = Path.home() / "mouher" / "captures" / "eco"
ROOT = Path(__file__).resolve().parent.parent
LOCK = threading.RLock()
RUNNING = {}
ID = re.compile(r"[0-9a-f]{32}")


def folder(kind, ident):
    if not isinstance(ident, str) or not ID.fullmatch(ident):
        raise ValueError("Invalid identifier")
    p = HOME / kind / ident
    if not p.is_dir():
        raise ValueError("Not found")
    return p


def read(p):
    return json.loads(p.read_text())


def write(p, data):
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(p)


def error(e):
    return jsonify(error=str(e)), 400


def command(args, **kw):
    return subprocess.run([str(x) for x in args], check=True, **kw)


def frame_path(p, index):
    m = read(p / "media.json")
    if type(index) is not int or not 0 <= index < m["count"]:
        raise ValueError("Invalid frame")
    return p / "frames" / ("%05d.jpg" % index)


def image_at(p, i):
    im = cv2.imread(str(frame_path(p, i)))
    if im is None:
        raise ValueError("Cannot read frame")
    return im


def regions_for(im):
    # Appearance clusters, not semantic labels. Deterministic spatial/color clustering.
    h, w = im.shape[:2]
    small = cv2.resize(im, (max(4, min(320, w)), max(4, round(h * min(320, w) / w))))
    lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB).astype(np.float32)
    y, x = np.indices(lab.shape[:2], dtype=np.float32)
    features = np.dstack(
        (lab, x * 24 / max(1, lab.shape[1]), y * 24 / max(1, lab.shape[0]))
    )
    with LOCK:
        cv2.setRNGSeed(7)
        _, labels, centers = cv2.kmeans(
            features.reshape(-1, 5),
            10,
            None,
            (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 25, 0.5),
            1,
            cv2.KMEANS_PP_CENTERS,
        )
    order = np.lexsort((centers[:, 2], centers[:, 1], centers[:, 0]))
    remap = np.empty(10, np.uint8)
    remap[order] = np.arange(10)
    return cv2.resize(
        remap[labels.ravel()].reshape(lab.shape[:2]),
        (w, h),
        interpolation=cv2.INTER_NEAREST,
    )


def png_bytes(a):
    ok, b = cv2.imencode(".png", a)
    if not ok:
        raise ValueError("PNG encoding failed")
    return b.tobytes()


def resources():
    HOME.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(HOME).free
    ram = None
    try:
        ram = os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    except (ValueError, OSError, AttributeError):
        pass
    gpu = []
    if shutil.which("nvidia-smi"):
        try:
            gpu = (
                command(
                    [
                        "nvidia-smi",
                        "--query-gpu=name,memory.free",
                        "--format=csv,noheader,nounits",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                .stdout.strip()
                .splitlines()
            )
        except (OSError, subprocess.SubprocessError):
            pass
    return dict(
        cpu=os.cpu_count(),
        ram_free=ram,
        disk_free=free,
        gpu=gpu,
        colmap=bool(shutil.which("colmap")),
        ffmpeg=bool(shutil.which("ffmpeg")),
        openmvs=all(
            shutil.which(x)
            for x in (
                "InterfaceCOLMAP",
                "DensifyPointCloud",
                "ReconstructMesh",
                "TextureMesh",
            )
        ),
    )


def register(app, token):
    app.register_blueprint(bp)
    app.config["STUDIO_TOKEN"] = token
    for f in (HOME / "jobs").glob("*/job.json"):
        d = read(f)
        if d["status"] in ("Queued", "Running"):
            job_state(
                f.parent,
                status="Interrupted",
                error="Dashboard restarted; retry as a new job",
            )


@bp.get("/studio")
def page():
    from flask import current_app

    return render_template("studio.html", token=current_app.config["STUDIO_TOKEN"])


@bp.get("/api/studio/resources")
def resource_api():
    return jsonify(resources())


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
        p = HOME / "media" / ident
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
    return jsonify([read(p) for p in sorted((HOME / "media").glob("*/media.json"))])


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


def build_dataset(sources, name, method):
    ident = uuid.uuid4().hex
    p = HOME / "datasets" / ident
    (p / "images").mkdir(parents=True)
    (p / "masks").mkdir()
    rows = []
    try:
        for image, mask, provenance in sources:
            if not image.is_file() or not mask.is_file():
                raise ValueError("Missing approved image or mask")
            dst = "%05d.jpg" % len(rows)
            shutil.copyfile(image, p / "images" / dst)
            shutil.copyfile(mask, p / "masks" / (dst + ".png"))
            rows.append(dict(image=dst, source=provenance))
        if len(rows) < 3:
            raise ValueError("At least three approved views required")
        data = dict(
            id=ident,
            name=name,
            method=method,
            mask_required=True,
            images=rows,
            schema="mouher-universal-1",
        )
        write(p / "dataset.json", data)
        return data
    except Exception:
        shutil.rmtree(p, ignore_errors=True)
        raise


@bp.post("/api/studio/dataset")
def dataset_create():
    try:
        d = request.get_json()
        with LOCK:
            sources = []
            methods = set()
            for ident in dict.fromkeys(d.get("media", [])):
                p = folder("media", ident)
                m = read(p / "media.json")
                methods.add(m["method"])
                for i in m["approved"]:
                    f = frame_path(p, i)
                    sources.append(
                        (f, p / "masks" / (f.name + ".png"), ident + ":" + str(i))
                    )
            if len(methods) != 1:
                raise ValueError("Select media with the same capture method")
            return jsonify(
                build_dataset(
                    sources, str(d.get("name", "Dataset"))[:120], methods.pop()
                )
            )
    except Exception as e:
        return error(e)


def capture_dir(ident):
    if not isinstance(ident, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", ident):
        raise ValueError("Invalid session")
    root = CAPTURES / ident
    if not root.is_dir():
        raise ValueError("Capture session not found")
    return root


def capture_records(root):
    try:
        with LOCK:
            migrate_dataset(root)
            return dataset_records(root)
    except Exception:
        return []


@bp.post("/api/studio/eco/<ident>")
def dataset_eco(ident):
    try:
        root = capture_dir(ident)
        m = {}
        if (root / "manifest.json").is_file():
            m = read(root / "manifest.json")
            if m.get("missingRequired"):
                raise ValueError("Finish capture first")
        with LOCK:
            migrate_dataset(root)
            rows = dataset_records(root)
        method = m.get("captureMethod")
        if method is None:
            method = "orbit"
        if method not in ("orbit", "turntable"):
            raise ValueError("Invalid capture method")
        sources = []
        for r in rows:
            if (
                r.get("kind") != "photo"
                or r.get("state") != "accepted"
                or (
                    r.get("manualApproved") is not True
                    and r.get("autoApproved") is not True
                )
                or not r.get("quality", {}).get("passed")
            ):
                continue
            for key in ("file", "mask"):
                rel = r.get(key)
                if not isinstance(rel, str) or not rel or Path(rel).is_absolute():
                    raise ValueError("Invalid filename")
                if ".." in Path(rel).parts:
                    raise ValueError("Invalid filename")
                if not (root / rel).resolve().is_relative_to(root.resolve()):
                    raise ValueError("Invalid filename")
                if not (root / rel).is_file():
                    raise ValueError("Missing capture file: " + rel)
            sources.append((root / r["file"], root / r["mask"], r["step"]))
        if not sources:
            raise ValueError("No approved accepted frames in this capture")
        with LOCK:
            return jsonify(
                build_dataset(sources, "Capture " + ident, method)
            )
    except Exception as e:
        return error(e)


@bp.get("/api/studio/datasets")
def datasets():
    return jsonify(
        [read(p) for p in sorted((HOME / "datasets").glob("*/dataset.json"))]
    )


@bp.get("/api/studio/eco")
def eco_list():
    if not CAPTURES.is_dir():
        return jsonify([])
    listed = []
    for p in sorted(CAPTURES.iterdir()):
        if not p.is_dir():
            continue
        if (p / "manifest.json").is_file() or any(
            r.get("kind") == "photo" and r.get("state") == "accepted"
            for r in capture_records(p)
        ):
            listed.append(p.name)
    return jsonify(listed)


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
                for f in (HOME / "jobs").glob("*/job.json")
            ):
                raise ValueError("A local job is active")
            ident = uuid.uuid4().hex
            p = HOME / "jobs" / ident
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
        for f in sorted((HOME / "jobs").glob("*/job.json")):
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


@bp.get("/api/studio/media/<ident>/<int:i>/review")
def frame_review(ident, i):
    try:
        p = folder("media", ident)
        f = frame_path(p, i)
        q = p / "masks" / (f.name + ".json")
        return jsonify(read(q) if q.exists() else {"qa": None})
    except Exception as e:
        return error(e)
