import base64
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1] / "mouher-dashboard"
sys.path.insert(0, str(ROOT))
from backend import install
install()

import annotation_model as annotations
import app as appmod
from dataset_storage import (
    migrate,
    paths_for,
    record_files,
    records,
    summary,
)
from subject_quality import analyze, validate_light_adjustments


def png(array):
    ok, encoded = cv2.imencode(".png", array)
    if not ok:
        raise RuntimeError("PNG encoding failed")
    return encoded.tobytes()


def png64(array):
    return base64.b64encode(png(array)).decode("ascii")


def decode(data):
    return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)


def make_scene_image():
    h, w = 1080, 1920
    image = np.full((h, w, 3), 115, np.uint8)
    y0, y1, x0, x1 = int(0.1 * h), int(0.9 * h), int(0.25 * w), int(0.55 * w)
    yy, xx = np.indices((y1 - y0, x1 - x0))
    checker = (yy // 30 + xx // 30) % 2
    image[y0:y1, x0:x1] = np.where(checker[..., None] == 0, 70, 170).astype(np.uint8)
    raw = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 95])[1].tobytes()
    return h, w, (y0, y1, x0, x1), raw


class CaptureEndpointFixture(unittest.TestCase):
    session = "11111111-1111-1111-1111-111111111111"

    @classmethod
    def setUpClass(cls):
        cls.h, cls.w, cls.box_coords, cls.raw = make_scene_image()
        y0, y1, x0, x1 = cls.box_coords
        cls.state = annotations.validate_annotation_state(
            {
                "version": 2,
                "classes": [
                    {"id": 0, "name": "Background", "color": "#000000", "role": "background"},
                    {"id": 4, "name": "Clothes", "color": "#14b8a6", "role": "subject"},
                    {"id": 6, "name": "Chair", "color": "#3b82f6", "role": "context"},
                ],
                "objects": [
                    {"id": "person-001", "name": "Person", "classId": 4},
                    {"id": "chair-001", "name": "Chair", "classId": 6},
                ],
                "annotations": [
                    {
                        "id": "polygon-1",
                        "type": "polygon",
                        "operation": "include",
                        "classId": 4,
                        "objectId": "person-001",
                        "points": [[0.25, 0.1], [0.55, 0.1], [0.55, 0.9], [0.25, 0.9]],
                        "enabled": True,
                    },
                    {
                        "id": "chair-polygon-1",
                        "type": "polygon",
                        "operation": "include",
                        "classId": 6,
                        "objectId": "chair-001",
                        "points": [[0.7, 0.2], [0.85, 0.2], [0.85, 0.4], [0.7, 0.4]],
                        "enabled": True,
                    }
                ],
                "activeClassId": 4,
                "activeObjectId": "person-001",
            }
        )
        cls.sem = np.zeros((cls.h, cls.w), np.uint8)
        cls.sem[y0:y1, x0:x1] = 4
        cls.sem[int(0.2 * cls.h) : int(0.4 * cls.h), int(0.7 * cls.w) : int(0.85 * cls.w)] = 6
        cls.binary = annotations.derive_binary(cls.sem)
        cls.subject = annotations.derive_subject(cls.sem, cls.state["classes"])
        cls.instances = np.zeros((cls.h, cls.w), np.uint8)
        cls.instances[cls.sem == 4] = 1
        cls.instances[cls.sem == 6] = 2
        cls.base = np.zeros((cls.h, cls.w), np.uint8)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "session"
        self.old_eco_path = appmod.eco_path
        appmod.eco_path = lambda session: self.root
        self.client = appmod.app.test_client()
        self.headers = {"X-Control-Token": appmod.token}

    def tearDown(self):
        appmod.eco_path = self.old_eco_path
        self.tmp.cleanup()

    def payload(self, step="middle_photo_000", state=None, *, tamper=None):
        state = state or self.state
        semantic = self.sem if tamper != "semantic" else np.where(self.sem == 6, 4, self.sem).astype(np.uint8)
        binary = self.binary if tamper != "binary" else self.subject
        subject = self.subject if tamper != "subject" else self.binary
        instances = self.instances if tamper != "instance" else np.zeros_like(self.instances)
        files = {
            "image": (io.BytesIO(self.raw), "capture.jpg"),
            "final_semantic_mask": (io.BytesIO(png(semantic)), "semantic_mask.png"),
            "binary_mask": (io.BytesIO(png(binary)), "binary_mask.png"),
            "subject_mask": (io.BytesIO(png(subject)), "subject_mask.png"),
            "instance_mask": (io.BytesIO(png(instances)), "instance_mask.png"),
            "base_semantic_mask": (io.BytesIO(png(self.base)), "base_mask.png"),
        }
        form = {
            "session": self.session,
            "step": step,
            "eco": "1",
            "capture_target": "body",
            "box": json.dumps([0.02, 0.02, 0.96, 0.96]),
            "scene_objects": json.dumps(
                [
                    {
                        "id": "scene-000001",
                        "label": "chair",
                        "box": [0.7, 0.2, 0.15, 0.2],
                        "score": 0.91,
                    }
                ]
            ),
            "annotation_schema_version": "2",
            "semantic_annotations": json.dumps(state),
            "annotation_revision": "0",
        }
        return {"data": {**form, **files}, "headers": self.headers, "base_url": "http://localhost:8765"}

    def upload(self, step="middle_photo_000", state=None, tamper=None):
        return self.client.post(
            "/api/capture/subject-quality",
            content_type="multipart/form-data",
            **self.payload(step, state, tamper=tamper),
        )

    def accept(self, attempt, step="middle_photo_000", **extra):
        data = {
            "session": self.session,
            "step": step,
            "attempt": attempt,
            "manualApproved": True,
            "warningsApproved": False,
            "targetAngle": 0,
            "elevation": "Middle",
        }
        data.update(extra)
        return self.client.post(
            "/api/capture/eco/accept",
            json=data,
            headers=self.headers,
            base_url="http://localhost:8765",
        )
