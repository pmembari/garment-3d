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


# Register routes after shared helpers are defined. Keep the public API stable.
from studio_media import import_media, media_list, media_frame, edit, assess, propagate, approve, frame_review
from studio_reconstruction import job_state, run_job, launch, jobs, model, points
