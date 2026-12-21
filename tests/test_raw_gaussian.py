"""CPU contract tests for optional raw Gaussian path."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mouher3d.raw_gaussian import _parse_registered, _paths, dataset, _geometry_ready
from mouher3d.training import _dataset_validation
from mouher3d.core import atomic_json


class RawGaussianTests(unittest.TestCase):
    def test_isolated_names(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            source, target = _paths(root, "v2", "v5-raw")
            self.assertNotEqual(source, target)
            with self.assertRaises(ValueError):
                _paths(root, "v2", "v2")
            with self.assertRaises(ValueError):
                _paths(root, "v2", "../v2")

    def test_colmap_blank_observation_rows(self):
        with tempfile.TemporaryDirectory() as d:
            file = Path(d) / "images.txt"
            file.write_text("# header\n1 1 0 0 0 0 0 0 1 000001.jpg\n\n"
                            "2 1 0 0 0 0 0 0 1 000002.jpg\n5 6 -1\n")
            self.assertEqual(_parse_registered(file), ["000001.jpg", "000002.jpg"])

    def test_raw_dataset_registered_only(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            dst = root / "raw"
            (dst / "01_frames").mkdir(parents=True)
            (dst / "06_geometry/sparse/0").mkdir(parents=True)
            for name in ("000001.jpg", "000002.jpg", "000003.jpg"):
                (dst / "01_frames" / name).write_bytes(b"a" * 150)
            for name in ("cameras.bin", "images.bin", "points3D.bin"):
                (dst / "06_geometry/sparse/0" / name).write_bytes(b"COLMAP")
            report = {"key": "xyz", "registered_images": ["000002.jpg", "000001.jpg"]}
            result = dataset(root, "raw", report)
            self.assertEqual(result, ["000001.jpg", "000002.jpg"])
            self.assertFalse((dst / "07_training/dataset/images/000003.jpg").exists())
            self.assertEqual(dataset(root, "raw", report), result)

    def test_raw_training_dataset_validation(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            dataset_path = root / "07_training/dataset"
            (dataset_path / "images").mkdir(parents=True)
            (dataset_path / "sparse/0").mkdir(parents=True)
            names = ["000001.jpg", "000002.jpg"]
            for name in names:
                (dataset_path / "images" / name).write_bytes(b"image")
            for name in ("cameras.bin", "images.bin", "points3D.bin"):
                (dataset_path / "sparse/0" / name).write_bytes(b"model")
            atomic_json(root / "06_geometry/validation.json",
                        {"schema": "raw-gaussian-v1", "key": "xyz", "passes_numeric_gate": True,
                         "registered_images": names, "registered": 2, "expected": 2})
            atomic_json(root / "checkpoints/mouher3d/raw_dataset.json",
                        {"key": "abc", "registered_images": names})
            report, selected = _dataset_validation(root, dataset_path)
            self.assertEqual(selected, names)
            self.assertEqual(report["key"], "xyz")

    def test_geometry_ready_requires_persistent_model(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(_geometry_ready(Path(d), ["000001.jpg"], "anything"))


if __name__ == "__main__":
    unittest.main()
