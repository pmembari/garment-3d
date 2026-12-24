import sys
import unittest
from pathlib import Path
import cv2
import numpy as np
import base64
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"mouher-dashboard"))
from backend import install
install()
from subject_quality import analyze

class ThreeZoneTests(unittest.TestCase):
    def run_case(self,target="head",clip_head=False):
        im=np.random.default_rng(42).integers(70,180,(1080,1920,3),dtype=np.uint8)
        sem=np.zeros((100,100),np.uint8)
        sem[20:40,40:60]=1
        sem[40:60,40:60]=3
        sem[60:100,35:65]=4
        if clip_head:sem[:25,40:60]=1
        enc=lambda a:cv2.imencode(".png",a)[1].tobytes()
        return analyze(cv2.imencode(".jpg",im)[1].tobytes(),[.2,.2,.6,.6],compact=True,mobile_mask=enc((sem>0).astype(np.uint8)*255),mobile_model="human",mobile_roi=[.1,.1,.8,.8],semantic_raw=enc(sem),mobile_classes=[1,3,4],capture_target=target)
    def test_head_bottom_clothing_allowed(self):
        q=self.run_case()
        self.assertTrue(q["checks"]["roi_clearance"])
        self.assertTrue(q["checks"]["framing"])
        mask=cv2.imdecode(np.frombuffer(base64.b64decode(q["mask"]),np.uint8),0)
        self.assertEqual(mask[1000,960],0)
        self.assertEqual(mask[750,960],255)
        trimap=cv2.imdecode(np.frombuffer(base64.b64decode(q["sidecars"]["trimap"]),np.uint8),0)
        self.assertEqual(trimap[1000,960],128)
    def test_head_top_crop_rejected(self):
        self.assertFalse(self.run_case(clip_head=True)["checks"]["roi_clearance"])
    def test_full_body_crop_rejected(self):
        self.assertFalse(self.run_case(target="body")["checks"]["roi_clearance"])
