import sys
import unittest
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"mouher-dashboard"))
from subject_quality import exposure_quality

class ExposureTests(unittest.TestCase):
    def test_normal(self):
        self.assertEqual(exposure_quality(np.full(100,100))["state"],"pass")
    def test_dim_warning(self):
        self.assertEqual(exposure_quality(np.full(100,40))["state"],"warning")
    def test_clipped_failure(self):
        self.assertEqual(exposure_quality(np.zeros(100))["state"],"fail")
    def test_dark_texture_not_failure(self):
        self.assertEqual(exposure_quality(np.array([8]*20+[100]*80))["state"],"warning")
    def test_missing_samples(self):
        self.assertEqual(exposure_quality(np.array([]))["state"],"fail")
