import sys
import unittest
from pathlib import Path
import cv2
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"mouher-dashboard"))
from backend import install
install()
from subject_quality import analyze

class MobileMaskTests(unittest.TestCase):
    def test_mobile_mask_used(self):
        image=np.full((1080,1200,3),120,np.uint8)
        m=np.zeros((100,100),np.uint8);m[20:80,30:70]=255
        raw=cv2.imencode(".jpg",image)[1].tobytes()
        mask=cv2.imencode(".png",m)[1].tobytes()
        q=analyze(raw,[.02,.02,.96,.96],compact=True,mobile_mask=mask,mobile_model="human")
        self.assertEqual(q["method"],"browser_mediapipe_human")
        self.assertAlmostEqual(q["area"],.24,places=2)
    def test_nonbinary_rejected(self):
        raw=cv2.imencode(".jpg",np.zeros((100,100,3),np.uint8))[1].tobytes()
        mask=cv2.imencode(".png",np.full((10,10),127,np.uint8))[1].tobytes()
        with self.assertRaises(ValueError):
            analyze(raw,[.02,.02,.96,.96],mobile_mask=mask,mobile_model="human")
