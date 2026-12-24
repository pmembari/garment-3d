from semantic_test_helpers import *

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
