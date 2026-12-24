"""Regression tests for foreground RGB privacy."""
import sys
from pathlib import Path
import unittest
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mouher-dashboard"))
from backend import install
install()
from capture_export import foreground_pixels, _output_options

class ForegroundExportTests(unittest.TestCase):
    def test_transparent_clears_hidden_rgb(self):
        image = np.array([[[12, 34, 56], [78, 90, 123]]], dtype=np.uint8)
        mask = np.array([[255, 0]], dtype=np.uint8)
        result = foreground_pixels(image, mask)
        self.assertEqual(result.tolist(), [[[12, 34, 56, 255], [0, 0, 0, 0]]])
        self.assertEqual(image[0, 1].tolist(), [78, 90, 123])

    def test_background_treatments(self):
        image = np.full((2, 2, 3), 33, dtype=np.uint8)
        mask = np.array([[255, 0], [0, 255]], dtype=np.uint8)
        for treatment, expected in (("white", 255), ("black", 0), ("original", 33)):
            result = foreground_pixels(image, mask, treatment)
            self.assertTrue(np.all(result[0, 0] == 33))
            self.assertTrue(np.all(result[0, 1] == expected))

    def test_private_defaults(self):
        options = _output_options({})
        self.assertFalse(options["includeOriginalImages"])
        self.assertFalse(options["exportBackground"])
        self.assertEqual(options["backgroundTreatment"], "transparent")

    def test_invalid_options(self):
        with self.assertRaises(ValueError):
            _output_options({"includeOriginalImages": "false"})
        with self.assertRaises(ValueError):
            _output_options({"exportForeground": False, "exportCrops": False})
