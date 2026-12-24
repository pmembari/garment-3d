import sys
import unittest
from pathlib import Path
import base64
import cv2
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"mouher-dashboard"))
from backend import install
install()
from subject_quality import analyze

class MobileROITests(unittest.TestCase):
    def run_mask(self,mask):
        im=np.full((1080,1920,3),120,np.uint8)
        return analyze(cv2.imencode(".jpg",im)[1].tobytes(),[.25,.25,.5,.5],compact=True,mobile_mask=cv2.imencode(".png",mask)[1].tobytes(),mobile_model="human",mobile_roi=[.25,.25,.5,.5])
    def test_remap_and_clearance(self):
        mask=np.zeros((100,100),np.uint8);mask[20:80,20:80]=255
        q=self.run_mask(mask)
        full=cv2.imdecode(np.frombuffer(base64.b64decode(q["mask"]),np.uint8),0)
        self.assertEqual(full.shape,(1080,1920))
        self.assertEqual(full[0,0],0)
        self.assertEqual(full[540,960],255)
        self.assertTrue(q["checks"]["roi_clearance"])
        self.assertAlmostEqual(q["area"],.09,places=2)
    def test_clipped_crop_fails(self):
        mask=np.zeros((100,100),np.uint8);mask[20:80,:60]=255
        q=self.run_mask(mask)
        self.assertFalse(q["checks"]["roi_clearance"])
        self.assertIn("left",q["roi_edges"])
        self.assertFalse(q["passed"])
