import sys
import unittest
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"mouher-dashboard"))
from backend.capture.interpolation import bracket,fuse

class InterpolationTest(unittest.TestCase):
    def test_bracketing_source_order(self):
        rows=[{"step":"c"},{"step":"a"},{"step":"d"}]
        rank={"a":0,"b":5,"c":10,"d":20}
        self.assertEqual([r["step"] for r in bracket(rows,rank,"b")],["a","c"])
        with self.assertRaises(ValueError):bracket(rows,rank,"d")

    def test_agreement_conflict_and_background(self):
        fresh=np.array([[7,7,7,7]],np.uint8)
        left=np.array([[4,4,0,4]],np.uint8)
        right=np.array([[4,2,0,2]],np.uint8)
        lv=np.array([[True,True,True,False]])
        rv=np.ones_like(lv)
        out,u=fuse(fresh,left,right,lv,rv,.5)
        np.testing.assert_array_equal(out,[[4,7,0,2]])
        self.assertEqual(u,.25)
        out,_=fuse(fresh,left,right,lv,rv,.1)
        self.assertEqual(out[0,1],4)
