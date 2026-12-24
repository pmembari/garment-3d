"""Install pinned browser MediaPipe assets locally, with verified npm integrity."""

import base64
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import tarfile
import tempfile
import urllib.request

VERSION = "0.10.21"
ROOT = Path(__file__).resolve().parent / "static" / "vendor"
DEST = ROOT / ("mediapipe-" + VERSION)
REGISTRY = "https://registry.npmjs.org/@mediapipe%2ftasks-vision/" + VERSION
MODELS = {
    "selfie.tflite": "https://storage.googleapis.com/mediapipe-models/image_segmenter/selfie_segmenter/float16/1/selfie_segmenter.tflite",
    "human.tflite": "https://storage.googleapis.com/mediapipe-models/image_segmenter/selfie_multiclass_256x256/float32/1/selfie_multiclass_256x256.tflite",
}
MODELS["efficientdet_lite0.tflite"] = (
    "https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite0/float16/1/efficientdet_lite0.tflite"
)
MODELS["face_landmarker.task"] = (
    "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task"
)
REQUIRED = [
    "vision_bundle.mjs",
    "wasm/vision_wasm_internal.js",
    "wasm/vision_wasm_internal.wasm",
    "wasm/vision_wasm_nosimd_internal.js",
    "wasm/vision_wasm_nosimd_internal.wasm",
    *MODELS,
]


def download(url, limit=100 * 1024 * 1024):
    print("Downloading " + url, flush=True)
    with urllib.request.urlopen(url, timeout=60) as response:
        data = response.read(limit + 1)
    if not data or len(data) > limit:
        raise ValueError("Invalid download size: " + url)
    return data


def digest(data):
    return hashlib.sha256(data).hexdigest()


def validate_file(name, data):
    if name.endswith(".task") and (len(data) < 1024 or b"PK\x03\x04" not in data[:16]):
        raise ValueError("Invalid MediaPipe task bundle: " + name)
    if name.endswith(".wasm") and not data.startswith(b"\x00asm"):
        raise ValueError("Invalid WASM: " + name)
    if name.endswith(".tflite") and data[4:8] != b"TFL3":
        raise ValueError("Invalid TFLite: " + name)
    if name.endswith((".js", ".mjs")) and (
        len(data) < 1000 or data.lstrip().startswith(b"<")
    ):
        raise ValueError("Invalid JavaScript: " + name)


def ready(path):
    try:
        manifest = json.loads((path / "manifest.json").read_text())
        if manifest["version"] != VERSION:
            return False
        for name in REQUIRED:
            data = (path / name).read_bytes()
            validate_file(name, data)
            if digest(data) != manifest["sha256"][name]:
                return False
        return True
    except (OSError, ValueError, KeyError, TypeError):
        return False


def install():
    if ready(DEST):
        print("MediaPipe local assets verified", flush=True)
        return
    ROOT.mkdir(parents=True, exist_ok=True)
    meta = json.loads(download(REGISTRY, 2 * 1024 * 1024))
    if meta["version"] != VERSION:
        raise ValueError("Unexpected npm version")
    dist = meta["dist"]
    archive = download(dist["tarball"])
    expected = "sha512-" + base64.b64encode(hashlib.sha512(archive).digest()).decode()
    if expected not in dist["integrity"].split():
        raise ValueError("npm integrity mismatch")
    with tempfile.TemporaryDirectory(dir=ROOT) as td:
        stage = Path(td) / "assets"
        stage.mkdir()
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
            for name in REQUIRED:
                if name in MODELS:
                    continue
                member = tar.getmember("package/" + name)
                if not member.isfile() or member.size > 100 * 1024 * 1024:
                    raise ValueError("Invalid npm member " + name)
                data = tar.extractfile(member).read()
                validate_file(name, data)
                target = stage / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            for name in ("LICENSE", "LICENSE.txt", "README.md"):
                try:
                    member = tar.getmember("package/" + name)
                except KeyError:
                    continue
                if member.isfile() and member.size < 1024 * 1024:
                    (stage / name).write_bytes(tar.extractfile(member).read())
        for name, url in MODELS.items():
            data = download(url)
            validate_file(name, data)
            (stage / name).write_bytes(data)
        (stage / "manifest.json").write_text(
            json.dumps(
                {
                    "version": VERSION,
                    "sha256": {n: digest((stage / n).read_bytes()) for n in REQUIRED},
                },
                indent=2,
            )
        )
        if not ready(stage):
            raise ValueError("Asset verification failed")
        if DEST.exists():
            shutil.rmtree(DEST)
        os.replace(stage, DEST)
    print("MediaPipe local assets installed and verified", flush=True)


if __name__ == "__main__":
    install()
