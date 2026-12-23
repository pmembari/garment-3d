import sys
import tempfile
import unittest
from pathlib import Path
import numpy as np
import cv2

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"mouher-dashboard"))
import studio

class StudioTests(unittest.TestCase):
    def test_regions_are_deterministic(self):
        im=np.random.default_rng(42).integers(0,256,(80,120,3),dtype=np.uint8)
        a=studio.regions_for(im)
        self.assertEqual(a.shape,im.shape[:2])
        self.assertLessEqual(int(a.max()),9)
        np.testing.assert_array_equal(a,studio.regions_for(im))

    def test_empty_mask_rejected(self):
        im=np.full((720,960,3),100,np.uint8)
        self.assertFalse(studio.assess(im,np.zeros(im.shape[:2],np.uint8))["passed"])

    def test_polygon_include_exclude(self):
        mask=np.zeros((100,100),np.uint8)
        out=studio.apply_regions(mask,[dict(operation="include",points=[[.1,.1],[.9,.1],[.9,.9],[.1,.9]]),dict(operation="exclude",points=[[.4,.4],[.6,.4],[.6,.6],[.4,.6]])])
        self.assertEqual(int(out[20,20]),1)
        self.assertEqual(int(out[50,50]),0)
        self.assertEqual(int(out[0,0]),0)

    def test_dataset_copies_approved_media(self):
        old=studio.HOME
        with tempfile.TemporaryDirectory() as tmp:
            try:
                studio.HOME=Path(tmp)
                image=Path(tmp)/"source.jpg";mask=Path(tmp)/"mask.png"
                image.write_bytes(b"image");mask.write_bytes(b"mask")
                d=studio.build_dataset([(image,mask,str(i)) for i in range(3)],"test","orbit")
                root=studio.HOME/"datasets"/d["id"]
                self.assertEqual((root/"images/00000.jpg").read_bytes(),b"image")
                self.assertEqual((root/"masks/00000.jpg.png").read_bytes(),b"mask")
                with self.assertRaises(ValueError):studio.folder("datasets","../")
            finally:studio.HOME=old

if __name__=="__main__":unittest.main()
