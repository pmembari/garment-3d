from semantic_test_helpers import *

class CaptureExtractionTests(CaptureEndpointFixture):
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
        self.assertEqual(foreground.shape, (self.h, self.w, 4))
        np.testing.assert_array_equal(foreground[:, :, 3], full_mask)
        self.assertEqual(crop_image.shape[2], 4)
        np.testing.assert_array_equal(crop_image[:, :, 3], crop_mask)
        np.testing.assert_array_equal(crop_image, foreground[y0:y1, x0:x1])
        self.assertTrue(np.all(foreground[full_mask == 0] == 0))
        self.assertFalse((folder / "originals").exists())
        self.assertFalse((folder / "background").exists())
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
