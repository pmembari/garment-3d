"""V3 CPU tests: pixel coordinates, face-safe quality, selection and dataset shape."""
import tempfile
import unittest
from pathlib import Path

from mouher3d.v3 import padded_box, select_temporal, refine_alpha, face_quality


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
