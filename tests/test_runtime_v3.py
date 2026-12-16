"""CPU-only tests for safe Colab runtime phase transitions (no CUDA required)."""
import argparse
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mouher3d.core import atomic_json, read_json
from mouher3d.runtime_v3 import Runtime, _source_signature, runtime_kind, run


class RuntimePhaseTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.src = self.root / "v2"
        self.dst = self.root / "v3"
        self.args = argparse.Namespace(root=self.root, source="v2", product="v3",
                                       iterations=7000, max_jobs=2, heartbeat=15)
        for folder in ("04_selection", "05_export/input", "05_export/masks",
                       "06_geometry",):
            (self.src / folder).mkdir(parents=True, exist_ok=True)
        self.name = "000001.jpg"
        (self.src / "05_export/input" / self.name).write_bytes(b"untouched source")
        (self.src / "05_export/masks" / (self.name + ".png")).write_bytes(b"source mask")
        atomic_json(self.src / "04_selection/selected.json",
                    {"selected": [self.name], "key": "V2-selection"})
        atomic_json(self.src / "06_geometry/validation.json",
                    {"key": "approved-COLMAP", "passes_numeric_gate": True})
        atomic_json(self.src / "06_geometry/approval.json",
                    {"geometry_key": "approved-COLMAP", "approved": True})

    def create_face(self):
        atomic_json(self.dst / "08_evaluation/face_landmarks.json", {
            "schema": "face-qa-v3.1", "source": str(self.src),
            "selected": [self.name], "frames": {self.name: {"face_visible": False}}
        })

    def create_dataset(self):
        base = self.dst / "07_training/dataset"
        for folder in ("images", "masks", "sparse/0"):
            (base / folder).mkdir(parents=True, exist_ok=True)
        (base / "images" / self.name).write_bytes(b"new foreground")
        (base / "masks/000001.png").write_bytes(b"new mask")
        for file in ("cameras.bin", "images.bin", "points3D.bin"):
            (base / "sparse/0" / file).write_bytes(b"camera")
        atomic_json(self.dst / "07_training/v3_manifest.json", {
            "source_product": "v2", "selected": [self.name],
            "geometry_key": "approved-COLMAP", "mask_count": 1
        })

    def create_export(self):
        ply = self.dst / "09_web_export/run-001/splat.ply"
        ply.parent.mkdir(parents=True, exist_ok=True)
        ply.write_bytes(b"Gaussian PLY data")
        return ply

    def test_missing_gpu_waits_without_fake_success(self):
        self.create_face()
        self.create_dataset()
        with patch("mouher3d.runtime_v3.runtime_kind",
                   return_value=Runtime(False, "CPU")), patch(
                       "mouher3d.runtime_v3._run") as shell:
            self.assertEqual(run(self.args), 0)
            shell.assert_not_called()
        state = read_json(self.dst / "checkpoints/mouher3d/runtime_v3.json")
        self.assertEqual(state["status"], "waiting_for_gpu")
        self.assertEqual(state["stage"], "train")
        self.assertEqual(state["source_signature"], _source_signature(self.src)[0])

    def test_gpu_export_waits_cpu_and_does_not_clean(self):
        self.create_face()
        self.create_dataset()
        calls = []
        def command(cmd, cwd):
            calls.append([str(x) for x in cmd])
            if "mouher3d.training" in map(str, cmd):
                self.create_export()
        with patch("mouher3d.runtime_v3.runtime_kind",
                   return_value=Runtime(True, "Tesla T4")), patch(
                       "mouher3d.runtime_v3._run", side_effect=command):
            self.assertEqual(run(self.args), 0)
        self.assertTrue(any("mouher3d.training" in line for line in calls))
        self.assertFalse(any("mouher3d.refinement" in line for line in calls))
        state = read_json(self.dst / "checkpoints/mouher3d/runtime_v3.json")
        self.assertEqual(state["status"], "waiting_for_cpu")
        self.assertEqual(state["stage"], "cleanup")

    def test_cpu_finalization_skips_completed_training(self):
        self.create_face()
        self.create_dataset()
        ply = self.create_export()
        calls = []
        def command(cmd, cwd):
            calls.append([str(x) for x in cmd])
            if "mouher3d.refinement" in map(str, cmd):
                cleaned = ply.with_name("splat_clean.ply")
                cleaned.write_bytes(b"cleaned Gaussian")
                atomic_json(self.dst / "08_evaluation" / (ply.parent.name + "_ply_qa.json"),
                            {"original": str(ply), "cleaned": str(cleaned),
                             "gaussians_input": 100})
        with patch("mouher3d.runtime_v3.runtime_kind",
                   return_value=Runtime(False, "CPU")), patch(
                       "mouher3d.runtime_v3._run", side_effect=command):
            self.assertEqual(run(self.args), 0)
        self.assertTrue(any("mouher3d.refinement" in x for x in calls))
        self.assertFalse(any("mouher3d.training" in x for x in calls))
        self.assertEqual(read_json(self.dst / "checkpoints/mouher3d/runtime_v3.json")["status"],
                         "completed")
        self.assertEqual((self.src / "05_export/input" / self.name).read_bytes(),
                         b"untouched source")

    def test_gpu_before_cpu_preparation_waits_without_running_anything(self):
        with patch("mouher3d.runtime_v3.runtime_kind",
                   return_value=Runtime(True, "Tesla T4")), patch(
                       "mouher3d.runtime_v3._run") as shell:
            self.assertEqual(run(self.args), 0)
            shell.assert_not_called()
        state = read_json(self.dst / "checkpoints/mouher3d/runtime_v3.json")
        self.assertEqual(state["status"], "waiting_for_cpu")
        self.assertEqual(state["stage"], "cpu_preparation")

    def test_invalid_source_fails_before_creating_output(self):
        atomic_json(self.src / "06_geometry/approval.json",
                    {"geometry_key": "incorrect", "approved": True})
        with self.assertRaises(RuntimeError):
            run(self.args)
        self.assertFalse(self.dst.exists())

    def test_runtime_detection_requires_working_nvidia_smi(self):
        with patch("mouher3d.runtime_v3.shutil.which", return_value=None):
            self.assertFalse(runtime_kind().gpu)


if __name__ == "__main__":
    unittest.main()
