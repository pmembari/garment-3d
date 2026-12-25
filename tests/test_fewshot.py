import sys
import unittest
from pathlib import Path
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"mouher-dashboard"))
from backend.capture.fewshot import match


class FewShotTest(unittest.TestCase):
    def test_recover_custom_class_at_new_position(self):
        image=np.zeros((80,100,3),np.uint8)
        image[10:35,10:35]=(20,40,230)
        mask=np.zeros((80,100),np.uint8)
        mask[10:35,10:35]=12
        target=np.zeros_like(image)
        target[40:65,60:85]=(20,40,230)
        out,coverage=match(target,np.zeros_like(mask),[(image,mask)],.8,2)
        self.assertEqual(out[52,72],12)
        self.assertEqual(out[20,20],0)
        self.assertGreater(coverage,0)

    def test_empty_reference_preserves_prediction(self):
        image=np.zeros((20,30,3),np.uint8)
        mask=np.full((20,30),7,np.uint8)
        out,_=match(image,mask,[])
        np.testing.assert_array_equal(out,mask)
