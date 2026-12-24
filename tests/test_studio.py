import sys
import tempfile
import unittest
from pathlib import Path
import numpy as np
import cv2

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"mouher-dashboard"))
from backend import install
install()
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

    def test_guided_capture_imports_without_saved_manifest(self):
        from flask import Flask
        old_home, old_captures = studio.HOME, studio.CAPTURES
        with tempfile.TemporaryDirectory() as tmp:
            try:
                studio.HOME = Path(tmp) / "studio"
                studio.CAPTURES = Path(tmp) / "captures" / "eco"
                session = "a" * 36
                root = studio.CAPTURES / session
                (root / "images").mkdir(parents=True)
                (root / "masks" / "binary").mkdir(parents=True)
                (root / "metadata").mkdir()
                for i in range(1, 4):
                    fid = "%04d" % i
                    (root / "images" / (fid + ".jpg")).write_bytes(b"image" + fid.encode())
                    (root / "masks" / "binary" / (fid + ".png")).write_bytes(b"mask" + fid.encode())
                    row = {
                        "step": "middle_photo_%03d" % (i - 1),
                        "frameId": fid,
                        "state": "accepted",
                        "kind": "photo",
                        "file": "images/" + fid + ".jpg",
                        "mask": "masks/binary/" + fid + ".png",
                        "manualApproved": True,
                        "autoApproved": False,
                        "quality": {"passed": True},
                    }
                    (root / "metadata" / (fid + ".json")).write_text(__import__("json").dumps(row))
                empty = studio.CAPTURES / ("b" * 36)
                (empty / "metadata").mkdir(parents=True)
                app = Flask(__name__)
                studio.register(app, "token")
                client = app.test_client()
                listed = client.get("/api/studio/eco")
                self.assertEqual(listed.status_code, 200)
                self.assertEqual(listed.get_json(), [session])
                imported = client.post("/api/studio/eco/" + session, json={})
                self.assertEqual(imported.status_code, 200, imported.get_json())
                data = imported.get_json()
                self.assertEqual(data["method"], "orbit")
                self.assertEqual(len(data["images"]), 3)
                dataset = studio.HOME / "datasets" / data["id"]
                self.assertEqual((dataset / "images/00000.jpg").read_bytes(), b"image0001")
                self.assertEqual((dataset / "masks/00002.jpg.png").read_bytes(), b"mask0003")
            finally:
                studio.HOME, studio.CAPTURES = old_home, old_captures

if __name__=="__main__":unittest.main()
