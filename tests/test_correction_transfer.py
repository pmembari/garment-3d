import sys
import unittest
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"mouher-dashboard"))
from backend.capture.correction_transfer import correction_delta,transfer

class CorrectionTransferTest(unittest.TestCase):
    def test_explicit_background_and_added_class(self):
        image=np.random.default_rng(42).integers(0,255,(100,120,3),dtype=np.uint8)
        base=np.zeros((100,120),np.uint8)
        base[20:40,20:40]=4
        final=base.copy()
        final[20:40,20:40]=0
        final[50:70,50:70]=12
        delta=correction_delta(final,base)
        self.assertEqual(delta[0,0],255)
        out,use=transfer(image,image,delta,base)
        self.assertEqual(out[30,30],0)
        self.assertEqual(out[60,60],12)
        self.assertFalse(use[10,10])
