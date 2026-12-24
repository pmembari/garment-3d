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


class AnnotationModelTests(unittest.TestCase):
    def test_default_classes_preserve_mediapipe_ids_0_through_7(self):
        self.assertEqual([c["id"] for c in annotations.DEFAULT_CLASSES], list(range(8)))
        self.assertEqual(annotations.DEFAULT_CLASSES[0]["role"], "background")
        self.assertEqual(annotations.DEFAULT_CLASSES[6]["name"], "Chair")
        self.assertEqual(annotations.DEFAULT_CLASSES[6]["role"], "context")
        self.assertEqual(annotations.DEFAULT_CLASSES[7]["name"], "Person")
        self.assertEqual(annotations.DEFAULT_CLASSES[7]["role"], "subject")

    def test_state_preserves_stable_ids_normalized_geometry_and_brush_size(self):
        state = annotations.validate_annotation_state(
            {
                "version": 2,
                "classes": [
                    {"id": 0, "name": "Background", "color": "#000000", "role": "background"},
                    {"id": 4, "name": "Clothes", "color": "#14b8a6", "role": "subject"},
                    {"id": 8, "name": "Bag", "color": "#f97316", "role": "context", "visible": False},
                ],
                "objects": [
                    {"id": "person-001", "name": "Person", "classId": 4},
                    {"id": "bag-001", "name": "Bag", "classId": 8},
                ],
                "annotations": [
                    {
                        "id": "polygon-1",
                        "type": "polygon",
                        "operation": "include",
                        "classId": 4,
                        "objectId": "person-001",
                        "points": [[0.1, 0.2], [0.4, 0.2], [0.4, 0.8], [0.1, 0.8]],
                        "enabled": False,
                    },
                    {
                        "id": "brush-1",
                        "type": "brush",
                        "operation": "exclude",
                        "classId": 0,
                        "objectId": "bag-001",
                        "points": [[0.5, 0.5]],
                        "size": 0.035,
                        "enabled": True,
                    },
                ],
                "activeClassId": 8,
                "activeObjectId": "bag-001",
            }
        )
        self.assertEqual(state["version"], 2)
        self.assertEqual(state["classes"][2]["visible"], False)
        poly, brush = state["annotations"]
        self.assertEqual(poly["id"], "polygon-1")
        self.assertEqual(poly["objectId"], "person-001")
        self.assertFalse(poly["enabled"])
        self.assertEqual(brush["operation"], "exclude")
        self.assertEqual(brush["classId"], 0)
        self.assertIsNone(brush["objectId"], "exclude annotations clear object assignment")
        self.assertEqual(brush["size"], 0.035)
        self.assertEqual(state["activeClassId"], 8)
        self.assertEqual(state["activeObjectId"], "bag-001")

    def test_state_validation_rejects_untrusted_malformed_annotations(self):
        base = {
            "version": 2,
            "classes": [
                {"id": 0, "name": "Background", "color": "#000000", "role": "background"},
                {"id": 4, "name": "Clothes", "color": "#14b8a6", "role": "subject"},
            ],
            "annotations": [],
        }
        bad_states = [
            {**base, "version": 3},
            {**base, "classes": base["classes"][1:]},
            {**base, "classes": base["classes"] + [base["classes"][1]]},
            {
                **base,
                "annotations": [
                    {
                        "id": "a",
                        "type": "polygon",
                        "operation": "include",
                        "classId": 4,
                        "points": [[0.1, 0.1], [0.2, 0.2], [1.2, 0.2]],
                    }
                ],
            },
            {
                **base,
                "annotations": [
                    {
                        "id": "a",
                        "type": "polygon",
                        "operation": "exclude",
                        "classId": 4,
                        "points": [[0.1, 0.1], [0.2, 0.2], [0.3, 0.2]],
                    }
                ],
            },
            {
                **base,
                "annotations": [
                    {
                        "id": "a",
                        "type": "brush",
                        "operation": "include",
                        "classId": 4,
                        "points": [[0.1, 0.1]],
                    }
                ],
            },
            {
                **base,
                "annotations": [
                    {
                        "id": "a",
                        "type": "polygon",
                        "operation": "include",
                        "classId": 4,
                        "objectId": "missing",
                        "points": [[0.1, 0.1], [0.2, 0.2], [0.3, 0.2]],
                    }
                ],
            },
        ]
        for bad in bad_states:
            with self.assertRaises(ValueError):
                annotations.validate_annotation_state(bad)
        with self.assertRaises(ValueError):
            annotations.validate_annotation_state(123, schema_version=2)

    def test_compose_masks_matches_ordered_semantics_and_validates_against_state(self):
        state = annotations.validate_annotation_state(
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
                        "id": "person-poly",
                        "type": "polygon",
                        "operation": "include",
                        "classId": 4,
                        "objectId": "person-001",
                        "points": [[0.2, 0.2], [0.6, 0.2], [0.6, 0.6], [0.2, 0.6]],
                        "enabled": True,
                    },
                    {
                        "id": "chair-poly",
                        "type": "polygon",
                        "operation": "include",
                        "classId": 6,
                        "objectId": "chair-001",
                        "points": [[0.4, 0.4], [0.8, 0.4], [0.8, 0.8], [0.4, 0.8]],
                        "enabled": True,
                    },
                    {
                        "id": "disabled-top",
                        "type": "polygon",
                        "operation": "include",
                        "classId": 4,
                        "objectId": "person-001",
                        "points": [[0.4, 0.4], [0.5, 0.4], [0.5, 0.5], [0.4, 0.5]],
                        "enabled": False,
                    },
                ],
            }
        )
        shape = (10, 10)
        base = np.zeros(shape, np.uint8)
        base[0, 0] = 4
        base_before = base.copy()
        composed = annotations.compose_masks(state, shape, base)
        labels = composed["labels"]
        self.assertEqual(labels[0, 0], 4)
        self.assertEqual(labels[3, 3], 4)
        self.assertEqual(labels[4, 4], 6, "latest enabled class wins in overlap")
        self.assertEqual(labels[6, 6], 6)
        self.assertEqual(labels[1, 1], 0)
        instances = composed["instances"]
        self.assertEqual(instances[0, 0], 255, "base foreground begins unassigned")
        self.assertEqual(instances[3, 3], 1)
        self.assertEqual(instances[4, 4], 2)
        self.assertEqual(composed["subject"][6, 6], 0)
        self.assertEqual(composed["binary"][6, 6], 255)
        np.testing.assert_array_equal(base, base_before)

        validated = annotations.validate_final_masks(
            shape,
            state,
            png(labels),
            binary_mask=png(composed["binary"]),
            subject_mask=png(composed["subject"]),
            instance_mask=png(instances),
            base_semantic_mask=png(base),
        )
        np.testing.assert_array_equal(validated["semantic"], labels)
        np.testing.assert_array_equal(validated["instances"], instances)

        bad_semantic = labels.copy()
        bad_semantic[4, 4] = 4
        with self.assertRaises(ValueError):
            annotations.validate_final_masks(
                shape, state, png(bad_semantic), base_semantic_mask=png(base)
            )
        bad_instances = instances.copy()
        bad_instances[3, 3] = 255
        with self.assertRaises(ValueError):
            annotations.validate_final_masks(
                shape,
                state,
                png(labels),
                instance_mask=png(bad_instances),
                base_semantic_mask=png(base),
            )

        enabled_state = annotations.validate_annotation_state(
            {
                **state,
                "annotations": [
                    {**state["annotations"][0]},
                    {**state["annotations"][1]},
                    {**state["annotations"][2], "enabled": True},
                ],
            }
        )
        enabled = annotations.compose_masks(enabled_state, shape, base)
        self.assertEqual(enabled["labels"][4, 4], 4, "latest enabled overrides earlier")
        remaining_state = annotations.validate_annotation_state(
            {**state, "annotations": [state["annotations"][0]]}
        )
        remaining = annotations.compose_masks(remaining_state, shape, base)
        self.assertEqual(remaining["labels"][4, 4], 4, "deletion reveals lower layer")
        self.assertEqual(remaining["labels"][6, 6], 0, "deletion reveals base/background")

    def test_light_adjustments_validation_normalizes_and_rejects_untrusted_values(self):
        self.assertIsNone(validate_light_adjustments(None))
        self.assertEqual(
            validate_light_adjustments({"exposure": 12.345, "shadows": -4}),
            {"exposure": 12.35, "contrast": 0, "shadows": -4.0, "highlights": 0.0},
        )
        for bad in (
            123,
            {"exposure": "12"},
            {"exposure": True},
            {"exposure": float("nan")},
            {"exposure": 101},
            {"shadows": -101},
            {"brightness": 5},
        ):
            with self.assertRaises(ValueError):
                validate_light_adjustments(bad)

    def test_final_mask_validation_enforces_binary_subject_instance_consistency(self):
        state = annotations.validate_annotation_state(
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
            }
        )
        shape = (40, 60)
        sem = np.zeros(shape, np.uint8)
        sem[5:30, 5:25] = 4
        sem[10:25, 35:50] = 6
        binary = annotations.derive_binary(sem)
        subject = annotations.derive_subject(sem, state["classes"])
        instance = np.zeros(shape, np.uint8)
        instance[sem == 4] = 1
        instance[sem == 6] = 2
        result = annotations.validate_final_masks(
            shape,
            state,
            png(sem),
            binary_mask=png(binary),
            subject_mask=png(subject),
            instance_mask=png(instance),
        )
        np.testing.assert_array_equal(result["semantic"], sem)
        np.testing.assert_array_equal(result["binary"], binary)
        np.testing.assert_array_equal(result["subject"], subject)
        np.testing.assert_array_equal(result["instances"], instance)
        self.assertTrue(np.all(result["subject"][sem == 6] == 0))
        self.assertTrue(np.all(result["binary"][sem == 6] == 255))

        with self.assertRaises(ValueError):
            annotations.validate_final_masks(shape, state, png(sem), binary_mask=png(subject))
        bad_subject = subject.copy()
        bad_subject[sem == 6] = 255
        with self.assertRaises(ValueError):
            annotations.validate_final_masks(shape, state, png(sem), subject_mask=png(bad_subject))
        bad_bg_instance = instance.copy()
        bad_bg_instance[0, 0] = 1
        with self.assertRaises(ValueError):
            annotations.validate_final_masks(
                shape, state, png(sem), instance_mask=png(bad_bg_instance)
            )
        bad_fg_instance = instance.copy()
        bad_fg_instance[sem == 4] = 0
        bad_fg_instance[0, 0] = 0
        with self.assertRaises(ValueError):
            annotations.validate_final_masks(
                shape, state, png(sem), instance_mask=png(bad_fg_instance)
            )
        bad_range = instance.copy()
        bad_range[sem == 4] = 3
        with self.assertRaises(ValueError):
            annotations.validate_final_masks(
                shape, state, png(sem), instance_mask=png(bad_range)
            )
        bad_class = sem.copy()
        bad_class[sem == 4] = 9
        with self.assertRaises(ValueError):
            annotations.validate_final_masks(shape, state, png(bad_class))
        with self.assertRaises(ValueError):
            annotations.validate_final_masks(shape, state, cv2.imencode(".jpg", sem)[1].tobytes())
        with self.assertRaises(ValueError):
            annotations.validate_final_masks((20, 20), state, png(sem))


def make_scene_image():
    h, w = 1080, 1920
    image = np.full((h, w, 3), 115, np.uint8)
    y0, y1, x0, x1 = int(0.1 * h), int(0.9 * h), int(0.25 * w), int(0.55 * w)
    yy, xx = np.indices((y1 - y0, x1 - x0))
    checker = (yy // 30 + xx // 30) % 2
    image[y0:y1, x0:x1] = np.where(checker[..., None] == 0, 70, 170).astype(np.uint8)
    raw = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 95])[1].tobytes()
    return h, w, (y0, y1, x0, x1), raw


class SubjectQualityFinalMaskTests(unittest.TestCase):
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

    def run_final(self, **overrides):
        kwargs = dict(
            compact=True,
            annotation_state=self.state,
            final_semantic_mask=png(self.sem),
            binary_mask=png(self.binary),
            subject_mask=png(self.subject),
            instance_mask=png(self.instances),
            base_semantic_mask=png(self.base),
        )
        kwargs.update(overrides)
        return analyze(self.raw, [0.02, 0.02, 0.96, 0.96], **kwargs)

    def test_qa_uses_subject_only_mask_and_returns_subject_sidecars(self):
        q = self.run_final()
        self.assertTrue(q["passed"])
        self.assertEqual(q["method"], "semantic_annotations")
        self.assertEqual(q["mask_schema"], "semantic-v2")
        self.assertTrue(q["subjectOnly"])
        self.assertAlmostEqual(q["area"], 0.24, places=2)
        mask = decode(base64.b64decode(q["mask"]))
        np.testing.assert_array_equal(mask > 0, self.subject > 0)
        sidecars = {k: decode(base64.b64decode(v)) for k, v in q["sidecars"].items()}
        self.assertTrue(np.any(sidecars["semantic"] == 6), "context class stays in semantic mask")
        self.assertTrue(np.any(sidecars["binary_mask"] == 255))
        self.assertTrue(np.all(sidecars["subject_mask"][self.sem == 6] == 0))
        self.assertTrue(np.any(sidecars["instance_mask"] == 2))
        foreground = sidecars["foreground"]
        self.assertEqual(foreground.shape[2], 4)
        np.testing.assert_array_equal(foreground[:, :, 3], self.subject)
        self.assertEqual(q["annotationSchemaVersion"], 2)

    def test_qa_rejects_client_mask_tampering(self):
        with self.assertRaises(ValueError):
            self.run_final(binary_mask=png(np.where(self.sem == 6, 0, self.binary).astype(np.uint8)))
        with self.assertRaises(ValueError):
            self.run_final(subject_mask=png(self.binary))
        bad_instance = self.instances.copy()
        bad_instance[self.sem == 6] = 0
        with self.assertRaises(ValueError):
            self.run_final(instance_mask=png(bad_instance))
        with self.assertRaises(ValueError):
            self.run_final(final_semantic_mask=cv2.imencode(".jpg", self.sem)[1].tobytes())
        with self.assertRaises(ValueError):
            self.run_final(annotation_state={"version": 3})
        with self.assertRaises(ValueError):
            self.run_final(annotation_state={**self.state, "classes": self.state["classes"][:1]})

    def test_legacy_final_fields_without_subject_mask_still_derive_subject_qa(self):
        q = self.run_final(subject_mask=None, binary_mask=None, instance_mask=None)
        self.assertEqual(q["method"], "semantic_annotations")
        self.assertAlmostEqual(q["area"], 0.24, places=2)
        mask = decode(base64.b64decode(q["mask"]))
        np.testing.assert_array_equal(mask > 0, self.subject > 0)


class CaptureEndpointTests(unittest.TestCase):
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

    def test_endpoint_rejects_tampered_final_masks_and_accepts_valid_state(self):
        for tamper in ("semantic", "binary", "subject", "instance"):
            response = self.upload(tamper=tamper)
            self.assertEqual(response.status_code, 400, tamper)
            self.assertIn("error", response.get_json())
        response = self.upload()
        self.assertEqual(response.status_code, 200, response.get_json())
        body = response.get_json()
        self.assertTrue(body["report"]["passed"])
        self.assertTrue(body["attempt"])
        folder = self.root / "attempts" / body["attempt"]
        for name in (
            "original.jpg",
            "mask.png",
            "semantic.png",
            "semantic_mask.png",
            "binary_mask.png",
            "subject_mask.png",
            "instance_mask.png",
            "base_mask.png",
            "foreground.png",
            "annotations.json",
            "classes.json",
            "objects.json",
            "quality.json",
        ):
            self.assertTrue((folder / name).is_file(), name)
        saved_state = json.loads((folder / "annotations.json").read_text())
        self.assertEqual(saved_state["annotations"][0]["id"], "polygon-1")
        self.assertEqual(json.loads((folder / "objects.json").read_text())["objects"][1]["id"], "chair-001")
        self.assertEqual(body["report"]["sceneObjects"][0]["label"], "chair")

    def test_accept_persists_lossless_masks_json_and_context_metadata(self):
        response = self.upload()
        attempt = response.get_json()["attempt"]
        accepted = self.accept(attempt)
        self.assertEqual(accepted.status_code, 200, accepted.get_json())
        record = accepted.get_json()["record"]
        self.assertEqual(record["state"], "accepted")
        self.assertEqual(record["workflowState"], "accepted")
        self.assertEqual(summary(self.root)["missing"], [])
        saved = records(self.root)[0]
        mask = decode((self.root / record["mask"]).read_bytes())
        subject = decode((self.root / record["subjectMask"]).read_bytes())
        binary = decode((self.root / record["binaryMask"]).read_bytes())
        semantic = decode((self.root / record["semanticMask"]).read_bytes())
        instances = decode((self.root / record["instanceMask"]).read_bytes())
        foreground = decode((self.root / record["foreground"]).read_bytes())
        base = decode((self.root / record["baseMask"]).read_bytes())
        np.testing.assert_array_equal(mask, subject)
        np.testing.assert_array_equal(mask > 0, self.subject > 0)
        self.assertTrue(np.any(binary[self.sem == 6] == 255))
        self.assertTrue(np.all(subject[self.sem == 6] == 0))
        self.assertTrue(np.any(semantic == 6))
        self.assertTrue(np.any(instances == 2))
        self.assertEqual(foreground.shape[2], 4)
        np.testing.assert_array_equal(foreground[:, :, 3], self.subject)
        np.testing.assert_array_equal(base, self.base)
        annotation_file = json.loads((self.root / record["annotations"]).read_text())
        self.assertEqual(annotation_file["annotations"][0]["objectId"], "person-001")
        class_file = json.loads((self.root / record["classes"]).read_text())
        self.assertEqual(len(class_file["classes"]), 3)
        object_file = json.loads((self.root / record["objects"]).read_text())
        self.assertEqual(len(object_file["objects"]), 2)
        self.assertEqual(saved["quality"]["method"], "semantic_annotations")

    def test_review_returns_editable_state_and_all_masks(self):
        response = self.upload()
        attempt = response.get_json()["attempt"]
        self.assertEqual(self.accept(attempt).status_code, 200)
        reviewed = self.client.post(
            "/api/capture/eco/review",
            json={"session": self.session, "step": "middle_photo_000"},
            headers=self.headers,
            base_url="http://localhost:8765",
        )
        self.assertEqual(reviewed.status_code, 200, reviewed.get_json())
        body = reviewed.get_json()
        for key in (
            "image",
            "mask",
            "foreground",
            "binaryMask",
            "subjectMask",
            "semanticMask",
            "instanceMask",
            "baseMask",
        ):
            self.assertTrue(body[key], key)
            self.assertTrue(base64.b64decode(body[key]))
        state = annotations.validate_annotation_state(body["annotationState"])
        self.assertEqual(state["annotations"][0]["id"], "polygon-1")
        self.assertEqual(state["objects"][1]["name"], "Chair")
        self.assertEqual(state["classes"][2]["id"], 6)
        np.testing.assert_array_equal(
            decode(base64.b64decode(body["baseMask"])), self.base
        )
        np.testing.assert_array_equal(
            decode(base64.b64decode(body["instanceMask"])), self.instances
        )

    def test_accept_metadata_update_is_validated_and_stale_state_rejected(self):
        response = self.upload()
        attempt = response.get_json()["attempt"]
        updated = self.state.copy()
        updated["classes"] = [dict(c) for c in self.state["classes"]]
        updated["classes"][1]["name"] = "T-shirt"
        updated["classes"][2]["color"] = "#123456"
        updated["objects"] = [dict(o) for o in self.state["objects"]]
        updated["objects"][1]["name"] = "Chair left"
        accepted = self.accept(attempt, annotationState=updated)
        self.assertEqual(accepted.status_code, 200, accepted.get_json())
        record = accepted.get_json()["record"]
        classes = json.loads((self.root / record["classes"]).read_text())["classes"]
        objects = json.loads((self.root / record["objects"]).read_text())["objects"]
        self.assertEqual(classes[1]["name"], "T-shirt")
        self.assertEqual(classes[2]["color"], "#123456")
        self.assertEqual(objects[1]["name"], "Chair left")

        # Reject a stale revision and a mismatched mask payload.
        response2 = self.upload(step="middle_photo_001")
        attempt2 = response2.get_json()["attempt"]
        stale = self.accept(attempt2, annotationRevision=99)
        self.assertEqual(stale.status_code, 400)
        bad_mask = self.accept(attempt2, binaryMask=png64(self.subject))
        self.assertEqual(bad_mask.status_code, 400)
        missing_class = self.state.copy()
        missing_class["classes"] = [self.state["classes"][0]]
        invalid = self.accept(attempt2, annotationState=missing_class)
        self.assertEqual(invalid.status_code, 400)
        # The failed attempts on the second step did not install another photo.
        self.assertEqual([r["step"] for r in records(self.root)], ["middle_photo_000"])

    def test_deferred_review_and_approval_preserve_state(self):
        # Darken slightly for a warning (not failure) so capture can be deferred.
        h, w, (y0, y1, x0, x1), _ = make_scene_image()
        image = np.full((h, w, 3), 42, np.uint8)
        yy, xx = np.indices((y1 - y0, x1 - x0))
        checker = (yy // 30 + xx // 30) % 2
        image[y0:y1, x0:x1] = np.where(checker[..., None] == 0, 28, 76).astype(np.uint8)
        raw = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 95])[1].tobytes()
        payload = self.payload()
        payload["data"]["image"] = (io.BytesIO(raw), "capture.jpg")
        response = self.client.post(
            "/api/capture/subject-quality",
            content_type="multipart/form-data",
            **payload,
        )
        body = response.get_json()
        self.assertEqual(response.status_code, 200, body)
        report = body["report"]
        self.assertTrue(report["passed"], report)
        self.assertTrue(report["warnings"])
        deferred = self.accept(
            body["attempt"],
            manualApproved=False,
            warningsApproved=True,
            deferReview=True,
        )
        self.assertEqual(deferred.status_code, 200, deferred.get_json())
        record = deferred.get_json()["record"]
        self.assertEqual(record["state"], "review_pending")
        approved = self.client.post(
            "/api/capture/eco/approve-review",
            json={
                "session": self.session,
                "step": "middle_photo_000",
                "manualApproved": True,
                "warningsApproved": True,
            },
            headers=self.headers,
            base_url="http://localhost:8765",
        )
        self.assertEqual(approved.status_code, 200, approved.get_json())
        self.assertEqual(approved.get_json()["record"]["state"], "accepted")
        self.assertEqual(approved.get_json()["record"]["workflowState"], "accepted")

    def test_schema_version_mismatch_and_class_visibility_roundtrip(self):
        payload = self.payload()
        payload["data"]["annotation_schema_version"] = "1"
        mismatch = self.client.post(
            "/api/capture/subject-quality",
            content_type="multipart/form-data",
            **payload,
        )
        self.assertEqual(mismatch.status_code, 400)
        self.assertIn("version", mismatch.get_json()["error"].lower())

        state = json.loads(json.dumps(self.state))
        state["classes"][2]["visible"] = False
        response = self.upload(state=state)
        self.assertEqual(response.status_code, 200, response.get_json())
        attempt = response.get_json()["attempt"]
        accepted = self.accept(attempt, annotationState=state)
        self.assertEqual(accepted.status_code, 200, accepted.get_json())
        classes = json.loads(
            (self.root / accepted.get_json()["record"]["classes"]).read_text()
        )["classes"]
        self.assertFalse(classes[2]["visible"])
        reviewed = self.client.post(
            "/api/capture/eco/review",
            json={"session": self.session, "step": "middle_photo_000"},
            headers=self.headers,
            base_url="http://localhost:8765",
        )
        self.assertEqual(reviewed.status_code, 200, reviewed.get_json())
        restored = annotations.validate_annotation_state(
            reviewed.get_json()["annotationState"]
        )
        self.assertFalse(restored["classes"][2]["visible"])
        self.assertEqual(restored["classes"][2]["role"], "context")

        role_changed = json.loads(json.dumps(self.state))
        role_changed["classes"][2]["role"] = "subject"
        stale_masks = self.upload(state=role_changed)
        self.assertEqual(stale_masks.status_code, 400)
        self.assertIn("subject", stale_masks.get_json()["error"].lower())

    def test_light_adjustments_roundtrip_and_source_artifacts(self):
        payload = self.payload()
        payload["data"]["source_image"] = (io.BytesIO(self.raw), "source.jpg")
        payload["data"]["light_adjustments"] = json.dumps(
            {"exposure": 25, "contrast": -10, "shadows": 12, "highlights": -5}
        )
        response = self.client.post(
            "/api/capture/subject-quality",
            content_type="multipart/form-data",
            **payload,
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        body = response.get_json()
        report = body["report"]
        self.assertEqual(
            report["lightAdjustments"],
            {"exposure": 25.0, "contrast": -10.0, "shadows": 12.0, "highlights": -5.0},
        )
        folder = self.root / "attempts" / body["attempt"]
        self.assertTrue((folder / "source.jpg").is_file())
        light_doc = json.loads((folder / "light.json").read_text())
        self.assertEqual(light_doc["adjustments"], report["lightAdjustments"])

        accepted = self.accept(body["attempt"])
        self.assertEqual(accepted.status_code, 200, accepted.get_json())
        record = accepted.get_json()["record"]
        self.assertEqual(record["source"], "images/source/0001.jpg")
        self.assertEqual(record["light"], "light/0001.json")
        self.assertEqual((self.root / record["source"]).read_bytes(), self.raw)
        self.assertEqual(summary(self.root)["missing"], [])

        reviewed = self.client.post(
            "/api/capture/eco/review",
            json={"session": self.session, "step": "middle_photo_000"},
            headers=self.headers,
            base_url="http://localhost:8765",
        )
        self.assertEqual(reviewed.status_code, 200, reviewed.get_json())
        reviewed_body = reviewed.get_json()
        self.assertEqual(base64.b64decode(reviewed_body["sourceImage"]), self.raw)
        self.assertEqual(reviewed_body["lightAdjustments"], report["lightAdjustments"])

    def test_accept_next_frame_with_existing_records_does_not_shadow_geometry_key(self):
        from unittest import mock

        import capture_geometry

        first = self.upload(step="middle_photo_000")
        self.assertEqual(first.status_code, 200, first.get_json())
        first_accept = self.accept(first.get_json()["attempt"], step="middle_photo_000")
        self.assertEqual(first_accept.status_code, 200, first_accept.get_json())
        with mock.patch.object(
            capture_geometry,
            "evaluate",
            return_value={"passed": True, "duplicate_suspected": False},
        ):
            second = self.upload(step="middle_photo_001")
            self.assertEqual(second.status_code, 200, second.get_json())
            second_accept = self.accept(
                second.get_json()["attempt"], step="middle_photo_001"
            )
        self.assertEqual(second_accept.status_code, 200, second_accept.get_json())
        self.assertEqual(
            sorted(r["step"] for r in records(self.root)),
            ["middle_photo_000", "middle_photo_001"],
        )
        self.assertEqual(summary(self.root)["missing"], [])

    def extract(self, **extra):
        data = {"session": self.session, "mode": "annotations", "margin": 0.02}
        data.update(extra)
        return self.client.post(
            "/api/capture/eco/extract",
            json=data,
            headers=self.headers,
            base_url="http://localhost:8765",
        )

    def test_extract_annotations_only_masks_and_crops_locally(self):
        uploaded = self.upload(step="middle_photo_000")
        self.assertEqual(uploaded.status_code, 200, uploaded.get_json())
        accepted = self.accept(
            uploaded.get_json()["attempt"], step="middle_photo_000"
        )
        self.assertEqual(accepted.status_code, 200, accepted.get_json())
        response = self.extract(mode="annotations", margin=0.02)
        self.assertEqual(response.status_code, 200, response.get_json())
        body = response.get_json()
        folder = Path(body["path"])
        self.assertEqual(folder.parent, self.root / "exports")
        self.assertTrue(folder.is_dir())
        self.assertEqual(len(body["frames"]), 1)
        self.assertEqual(body["skipped"], [])
        frame = body["frames"][0]
        self.assertEqual(frame["step"], "middle_photo_000")
        expected = (
            annotations.compose_masks(self.state, (self.h, self.w), None)["labels"]
            > 0
        ).astype(np.uint8) * 255
        self.assertFalse(np.array_equal(expected > 0, self.subject > 0))
        full_mask = decode((folder / frame["fullMask"]).read_bytes())
        np.testing.assert_array_equal(full_mask, expected)
        ys, xs = np.nonzero(expected)
        pad = round(0.02 * min(self.h, self.w))
        x0 = max(0, int(xs.min()) - pad)
        y0 = max(0, int(ys.min()) - pad)
        x1 = min(self.w, int(xs.max()) + 1 + pad)
        y1 = min(self.h, int(ys.max()) + 1 + pad)
        self.assertEqual(
            frame["cropRect"],
            {
                "x": x0,
                "y": y0,
                "width": x1 - x0,
                "height": y1 - y0,
                "normalized": [
                    x0 / self.w,
                    y0 / self.h,
                    (x1 - x0) / self.w,
                    (y1 - y0) / self.h,
                ],
            },
        )
        crop_mask = decode((folder / frame["mask"]).read_bytes())
        np.testing.assert_array_equal(crop_mask, expected[y0:y1, x0:x1])
        crop_image = decode((folder / frame["crop"]).read_bytes())
        self.assertEqual(crop_image.shape[:2], crop_mask.shape)
        foreground = decode((folder / frame["foreground"]).read_bytes())
        self.assertEqual(foreground.shape[2], 4)
        np.testing.assert_array_equal(foreground[:, :, 3], crop_mask)
        saved = json.loads((folder / frame["annotations"]).read_text())
        self.assertEqual(len(saved["annotations"]), 2)
        manifest = json.loads((folder / "manifest.json").read_text())
        self.assertEqual(manifest["mode"], "annotations")
        self.assertEqual(manifest["frames"], body["frames"])

        selected = self.extract(
            mode="annotations", annotationIds=["chair-polygon-1"], margin=0
        )
        self.assertEqual(selected.status_code, 200, selected.get_json())
        selected_body = selected.get_json()
        selected_mask = decode(
            (Path(selected_body["path"]) / selected_body["frames"][0]["fullMask"]).read_bytes()
        )
        chair_only = (
            annotations.compose_masks(
                {
                    **self.state,
                    "annotations": [
                        a
                        for a in self.state["annotations"]
                        if a["id"] == "chair-polygon-1"
                    ],
                },
                (self.h, self.w),
                None,
            )["labels"]
            > 0
        ).astype(np.uint8) * 255
        np.testing.assert_array_equal(selected_mask, chair_only)
        self.assertFalse(np.array_equal(selected_mask, expected))

        class_only = self.extract(mode="class", classIds=[6], margin=0)
        self.assertEqual(class_only.status_code, 200, class_only.get_json())
        class_body = class_only.get_json()
        class_mask = decode(
            (Path(class_body["path"]) / class_body["frames"][0]["fullMask"]).read_bytes()
        )
        np.testing.assert_array_equal(class_mask, (self.sem == 6).astype(np.uint8) * 255)

        missing = self.extract(annotationIds=["ann-not-found"])
        self.assertEqual(missing.status_code, 400)
        self.assertIn("No foreground", missing.get_json()["error"])

    def test_extract_rejects_invalid_options_and_empty_selection(self):
        uploaded = self.upload(step="middle_photo_000")
        self.accept(uploaded.get_json()["attempt"], step="middle_photo_000")
        for bad in (
            {"mode": "invalid"},
            {"margin": -0.1},
            {"margin": 0.3},
            {"mode": "class"},
            {"mode": "class", "classIds": [0]},
            {"mode": "class", "classIds": [999]},
            {"annotationIds": "not-a-list"},
            {"steps": []},
            {"steps": ["bad_step"]},
        ):
            response = self.extract(**bad)
            self.assertEqual(response.status_code, 400, (bad, response.get_json()))
        response = self.extract(steps=["middle_photo_001"])
        self.assertEqual(response.status_code, 400)
        self.assertIn("No accepted frames", response.get_json()["error"])

    def test_light_adjustments_reject_invalid_values_and_mismatched_source(self):
        for value in (
            json.dumps([1, 2]),
            json.dumps({"exposure": 500}),
            json.dumps({"unknown": 1}),
            "{bad json",
        ):
            payload = self.payload()
            payload["data"]["light_adjustments"] = value
            response = self.client.post(
                "/api/capture/subject-quality",
                content_type="multipart/form-data",
                **payload,
            )
            self.assertEqual(response.status_code, 400, value)
        wrong = cv2.imencode(".jpg", np.full((10, 12, 3), 100, np.uint8))[1].tobytes()
        payload = self.payload()
        payload["data"]["source_image"] = (io.BytesIO(wrong), "source.jpg")
        payload["data"]["light_adjustments"] = json.dumps({"exposure": 10})
        mismatched = self.client.post(
            "/api/capture/subject-quality",
            content_type="multipart/form-data",
            **payload,
        )
        self.assertEqual(mismatched.status_code, 400)
        self.assertIn("dimensions", mismatched.get_json()["error"].lower())

    def test_capture_qa_lock_returns_conflict(self):
        self.assertTrue(appmod.capture_qa_lock.acquire(blocking=False))
        try:
            response = self.upload()
            self.assertEqual(response.status_code, 409)
        finally:
            appmod.capture_qa_lock.release()

    def test_dataset_storage_maps_and_validates_new_artifacts(self):
        row = {
            "step": "middle_photo_000",
            "kind": "photo",
            "file": "middle_photo_000.jpg",
            "mask": "middle_photo_000.jpg.png",
            "foreground": "foreground.png",
            "binaryMask": "binary_mask.png",
            "subjectMask": "subject_mask.png",
            "semanticMask": "semantic_mask.png",
            "instanceMask": "instance_mask.png",
            "baseMask": "base_mask.png",
            "annotations": "annotations.json",
            "classes": "classes.json",
            "objects": "objects.json",
            "quality": {},
        }
        mapped = paths_for(row)
        self.assertEqual(mapped["frameId"], "0001")
        self.assertEqual(mapped["binaryMask"], "masks/all-foreground/0001.png")
        self.assertEqual(mapped["subjectMask"], "masks/subject/0001.png")
        self.assertEqual(mapped["annotations"], "annotations/0001.json")
        files = record_files(mapped)
        self.assertIn("masks/all-foreground/0001.png", files)
        self.assertIn("annotations/0001.json", files)
        self.assertEqual(len(files), len(set(files)))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy_row = dict(
                step="upper_photo_001",
                kind="photo",
                state="accepted",
                file="upper_photo_001.jpg",
                mask="upper_photo_001.jpg.png",
                quality={},
                maskLayers={"alpha": "upper_photo_001.alpha.png"},
            )
            for name in (
                legacy_row["file"],
                legacy_row["mask"],
                legacy_row["maskLayers"]["alpha"],
            ):
                (root / name).write_bytes(name.encode())
            (root / "upper_photo_001.json").write_text(json.dumps(legacy_row))
            migrate(root)
            migrate(root)
            new = records(root)[0]
            self.assertEqual(new["file"], "images/1002.jpg")
            self.assertTrue((root / new["file"]).is_file())
            self.assertEqual(summary(root)["missing"], [])


if __name__ == "__main__":
    unittest.main()
