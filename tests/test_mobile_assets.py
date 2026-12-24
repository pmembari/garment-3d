import sys
import tempfile
import unittest
from pathlib import Path
import json
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"mouher-dashboard"))
import install_mobile_assets as assets

class MobileAssetTests(unittest.TestCase):
    def test_bad_binary_rejected(self):
        for name in ("test.wasm","test.tflite","test.mjs"):
            with self.assertRaises(ValueError):assets.validate_file(name,b"<html>not found</html>")
    def test_cache_integrity(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); hashes={}
            for name in assets.REQUIRED:
                p=root/name;p.parent.mkdir(parents=True,exist_ok=True)
                data=b"\x00asm"+b"0"*100 if name.endswith(".wasm") else b"\x00\x00\x00\x00TFL3"+b"0"*100 if name.endswith(".tflite") else b"PK\x03\x04"+b"x"*1200 if name.endswith(".task") else b"x"*1200
                p.write_bytes(data);hashes[name]=assets.digest(data)
            (root/"manifest.json").write_text(json.dumps({"version":assets.VERSION,"sha256":hashes}))
            self.assertTrue(assets.ready(root))
            (root/"human.tflite").write_bytes(b"corrupt")
            self.assertFalse(assets.ready(root))
