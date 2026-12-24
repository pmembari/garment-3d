import sys,unittest
from pathlib import Path
import cv2,numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"mouher-dashboard"))
from capture_geometry import head_mask
class HeadGeometryTests(unittest.TestCase):
    def test_clothes_excluded(self):
        m=np.full((2,3),255,np.uint8)
        s=np.array([[1,3,5],[4,2,0]],np.uint8)
        encode=lambda x:cv2.imencode(".png",x)[1].tobytes()
        out=cv2.imdecode(np.frombuffer(head_mask(encode(m),encode(s)),np.uint8),0)
        self.assertEqual(out.tolist(),[[255,255,255],[0,0,0]])
