from semantic_test_helpers import *

class CaptureEndpointTests(CaptureEndpointFixture):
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
