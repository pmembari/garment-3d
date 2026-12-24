import sys
import tempfile
import unittest
import json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"mouher-dashboard"))
from backend import install
install()
from dataset_storage import migrate,records,frame_id,record_path,summary
class DatasetStorageTests(unittest.TestCase):
    def test_migration_preserves_bytes_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);step="middle_photo_001"
            row=dict(step=step,kind="photo",state="accepted",file=step+".jpg",mask=step+".jpg.png",quality={},maskLayers={"alpha":step+".alpha.png"})
            for name in (row["file"],row["mask"],row["maskLayers"]["alpha"]):(root/name).write_bytes(name.encode())
            (root/(step+".json")).write_text(json.dumps(row))
            migrate(root);migrate(root)
            new=records(root)[0]
            self.assertEqual(new["file"],"images/0002.jpg")
            self.assertEqual((root/new["file"]).read_bytes(),row["file"].encode())
            self.assertTrue((root/"history/legacy-layout"/row["file"]).exists())
            self.assertFalse((root/row["file"]).exists())
            self.assertEqual(summary(root)["missing"],[])
    def test_frame_ids_stable(self):
        self.assertNotEqual(frame_id("upper_photo_000"),frame_id("middle_photo_000"))
