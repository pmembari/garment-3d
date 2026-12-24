import sys
import unittest
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"mouher-dashboard"))
from backend import install
install()
from subject_quality import apply_strokes

class AnnotationTests(unittest.TestCase):
    def test_brush_then_erase(self):
        mask=np.zeros((100,100),np.uint8)
        out=apply_strokes(mask,[{"operation":"include","size":.1,"points":[[.2,.5],[.8,.5]]},{"operation":"exclude","size":.05,"points":[[.5,.5]]}])
        self.assertEqual(out[50,25],1)
        self.assertEqual(out[50,50],0)
        self.assertEqual(mask.sum(),0)
    def test_invalid_point(self):
        with self.assertRaises(ValueError):
            apply_strokes(np.zeros((10,10),np.uint8),[{"operation":"include","size":.1,"points":[[2,0]]}])
