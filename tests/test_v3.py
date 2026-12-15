"""V3 CPU tests: pixel coordinates, face-safe quality, selection and dataset shape."""
import tempfile
import unittest
from pathlib import Path

from mouher3d.v3 import padded_box, select_temporal, refine_alpha, face_quality, prepare
from mouher3d.core import atomic_json


class V3Tests(unittest.TestCase):
    def test_padding_clips_to_frame(self):
        self.assertEqual(padded_box((10, 10, 50, 90), 100, 100, 0.1), (6, 2, 54, 98))
        self.assertEqual(padded_box((0, 0, 99, 99), 100, 100), (0, 0, 100, 100))

    def test_padding_rejects_bad_margin(self):
        with self.assertRaises(ValueError):
            padded_box((0, 0, 1, 1), 2, 2, 1)

    def test_temporal_selection(self):
        rows = [{"index": i, "score": float(i % 3)} for i in range(12)]
        result = select_temporal(rows, 4)
        self.assertEqual(len(result), 4)
        self.assertEqual(sorted(x["index"] for x in result), [2, 5, 8, 11])

    def test_mask_refinement(self):
        try:
            import numpy as np
            import cv2
        except ImportError:
            self.skipTest("OpenCV / numpy optional")
        a = np.zeros((20, 20), dtype="uint8")
        a[5:15, 5:15] = 255
        self.assertEqual(refine_alpha(a).shape, a.shape)
        self.assertEqual(int(refine_alpha(a)[10, 10]), 255)
        self.assertEqual(int(refine_alpha(a)[0, 0]), 0)

    def test_isolated_v3_dataset_preserves_poses_and_masks_blinks(self):
        try:
            import cv2
            import numpy as np
        except ImportError:
            self.skipTest("OpenCV / numpy optional")
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            src, dst = base / "v2", base / "v3"
            for part in ("04_selection", "05_export/input", "05_export/masks",
                         "06_geometry/sparse/0"):
                (src / part).mkdir(parents=True)
            name = "000001.jpg"
            picture = np.full((32, 24, 3), (25, 120, 45), dtype=np.uint8)
            mask = np.zeros((32, 24), dtype=np.uint8)
            mask[4:29, 4:20] = 255
            cv2.imwrite(str(src / "05_export/input" / name), picture)
            cv2.imwrite(str(src / "05_export/masks" / (name + ".png")), mask)
            atomic_json(src / "04_selection/selected.json", {"selected": [name]})
            atomic_json(src / "06_geometry/validation.json",
                        {"key": "approved-poses", "passes_numeric_gate": True})
            atomic_json(src / "06_geometry/approval.json",
                        {"geometry_key": "approved-poses", "approved": True})
            for filename in ("cameras.bin", "images.bin", "points3D.bin"):
                (src / "06_geometry/sparse/0" / filename).write_bytes(b"geometry")
            atomic_json(dst / "08_evaluation/face_landmarks.json", {
                "source": str(src), "selected": [name], "frames": {
                    name: {"face_visible": True, "face_quality": 0.1,
                           "eye_open": 0.08, "face_sharpness": 100.0,
                           "_eye_boxes": [[8, 7, 14, 11]]}
                }
            })
            result = prepare(src, dst, target=1, use_face=True)
            self.assertEqual(result["image_count"], 1)
            self.assertEqual(result["eyes_suppressed_frames"], 1)
            saved_mask = cv2.imread(str(dst / "07_training/dataset/masks/000001.png"), 0)
            saved_rgb = cv2.imread(str(dst / "07_training/dataset/images/000001.jpg"))
            self.assertEqual(saved_rgb.shape, picture.shape)
            self.assertEqual(saved_mask[9, 11], 0)
            self.assertEqual(saved_mask[20, 10], 255)
            self.assertEqual(saved_mask[0, 0], 0)
            self.assertEqual(
                (dst / "07_training/dataset/sparse/0/images.bin").read_bytes(),
                b"geometry")
            self.assertEqual(
                cv2.imread(str(src / "05_export/input" / name)).shape,
                picture.shape)

    def test_ply_cleanup_keeps_original_and_prunes_one_outlier(self):
        try:
            import numpy as np
            import scipy
            from plyfile import PlyData, PlyElement
        except ImportError:
            self.skipTest("PLY cleanup dependencies optional")
        from mouher3d.refinement import review_ply
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            original = base / "splat.ply"
            cleaned = base / "splat_clean.ply"
            points = np.zeros(101, dtype=[("x", "f4"), ("y", "f4"),
                                           ("z", "f4"), ("opacity", "f4")])
            for i in range(100):
                points[i]["x"] = (i % 10)*0.01
                points[i]["y"] = (i // 10)*0.01
            points[-1]["x"] = 500.0
            points[-1]["y"] = 500.0
            PlyData([PlyElement.describe(points, "vertex")]).write(str(original))
            report = review_ply(original, cleaned, base / "quality.json")
            self.assertEqual(report["gaussians_input"], 101)
            self.assertEqual(report["gaussians_output"], 100)
            self.assertEqual(len(PlyData.read(str(original))["vertex"].data), 101)
            self.assertEqual(len(PlyData.read(str(cleaned))["vertex"].data), 100)

    def test_face_no_detector(self):
        try:
            import numpy as np
            import cv2
        except ImportError:
            self.skipTest("OpenCV / numpy optional")
        q = face_quality(np.zeros((10, 10, 3), dtype="uint8"))
        self.assertFalse(q["face_visible"])
        self.assertEqual(q["face_quality"], 1.0)


if __name__ == "__main__":
    unittest.main()
