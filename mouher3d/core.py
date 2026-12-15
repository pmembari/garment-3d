"""Persistent product workspace, atomic outputs, and safe stage decisions."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


@dataclass(frozen=True)
class Settings:
    root: Path
    product: str = "mouher-shirt-001"
    fps: float = 10.0
    target: int = 64
    chunk: int = 32
    run_mode: str = "auto"
    trust_legacy: bool = True

    @property
    def path(self) -> Path:
        return self.root / self.product

    def initialize(self) -> None:
        if self.run_mode not in ("auto", "ask", "force"):
            raise ValueError("run_mode must be auto, ask or force")
        if not self.product or "/" in self.product or ".." in self.product:
            raise ValueError("Invalid product identifier")
        if self.fps <= 0 or self.target <= 0 or self.chunk <= 0:
            raise ValueError("fps, target and chunk must be positive")
        for name in (
            "00_source", "01_frames", "02_detection", "03_masks",
            "04_selection", "05_export", "06_geometry", "07_training",
            "08_evaluation", "09_web_export", "checkpoints/mouher3d", "previews"
        ):
            (self.path / name).mkdir(parents=True, exist_ok=True)

    def directory(self, name: str) -> Path:
        return self.path / name


def fingerprint(*values) -> str:
    payload = json.dumps(values, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def file_sha256(path: Path, block_size: int = 4 * 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while block := stream.read(block_size):
            digest.update(block)
    return digest.hexdigest()


def read_json(path: Path, default=None):
    if not Path(path).is_file():
        return default
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return default


def atomic_bytes(path: Path, data: bytes) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".mouher-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def atomic_json(path: Path, value) -> None:
    atomic_bytes(path, (json.dumps(value, indent=2, sort_keys=True) + "\n").encode("utf-8"))


def atomic_image(path: Path, image, format: str | None = None) -> None:
    from io import BytesIO
    buffer = BytesIO()
    image.save(buffer, format=format or ("PNG" if path.suffix.lower() == ".png" else "JPEG"))
    atomic_bytes(path, buffer.getvalue())


def valid_image(path: Path, expected_size: tuple[int, int] | None = None) -> bool:
    if not Path(path).is_file() or Path(path).stat().st_size < 100:
        return False
    try:
        from PIL import Image
        with Image.open(path) as image:
            if expected_size is not None and image.size != expected_size:
                return False
            image.verify()
        return True
    except (OSError, ValueError):
        return False


class Workspace:
    """Manifests are separate from legacy Colab checkpoints; never overwrite old state."""

    def __init__(self, settings: Settings):
        self.settings = settings
        settings.initialize()
        self.root = settings.path
        self.checkpoint_dir = self.root / "checkpoints" / "mouher3d"

    def manifest(self, stage: str) -> Path:
        return self.checkpoint_dir / (stage + ".json")

    def completed(self, stage: str, key: str, verify: Callable[[], bool]) -> bool:
        saved = read_json(self.manifest(stage), {})
        return bool(saved.get("key") == key and saved.get("status") == "completed" and verify())

    def decision(self, stage: str, key: str, verify: Callable[[], bool]) -> bool:
        """Return True to execute stage. Never silently skip incomplete stages."""
        ready = self.completed(stage, key, verify)
        mode = self.settings.run_mode
        if mode == "force":
            print(f"[REBUILD] {stage}")
            return True
        if mode == "auto":
            print(f"[SKIP] {stage}: validated checkpoint" if ready else f"[RUN] {stage}")
            return not ready
        if ready:
            answer = input(f"{stage} is complete. [s]kip (default), [r]erun, [q]uit: ").strip().lower()
            if answer in ("", "s"):
                print(f"[SKIP] {stage}")
                return False
            if answer == "q":
                raise SystemExit("Stopped by user")
            if answer != "r":
                raise ValueError("Answer s, r, or q")
            return True
        answer = input(f"{stage} is incomplete. [r]un (default), [q]uit: ").strip().lower()
        if answer == "q":
            raise SystemExit("Stopped by user")
        if answer not in ("", "r"):
            raise ValueError("Cannot skip a required incomplete stage")
        return True

    def mark(self, stage: str, key: str, **details) -> None:
        atomic_json(self.manifest(stage), {
            "stage": stage, "status": "completed", "key": key, **details
        })

    def require(self, stage: str, key: str, verify: Callable[[], bool]) -> None:
        if not self.completed(stage, key, verify):
            raise RuntimeError(f"Missing or invalid stage: {stage}; run it first")


def image_names(folder: Path) -> list[str]:
    return sorted(p.name for p in Path(folder).glob("*.jpg") if p.is_file())


def video_file(workspace: Workspace) -> Path:
    source = workspace.root / "00_source" / "input.mp4"
    if not source.is_file():
        raise FileNotFoundError(f"Put the product video at {source}")
    return source
