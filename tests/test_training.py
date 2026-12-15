"""CPU-only tests for long-running training telemetry and local input caching."""
import json
import tempfile
import unittest
from pathlib import Path

from mouher3d.training import (
    checkpoint_step, latest_checkpoint, parse_build, parse_step, stage_dataset, compiler_progress
)


class TrainingTests(unittest.TestCase):
    def test_build_counter(self):
        self.assertEqual(parse_build("[3/26] nvcc foo.cu"), (3, 26))
        self.assertEqual(parse_build("[26/26] completed"), (26, 26))
        self.assertIsNone(parse_build("HEARTBEAT 900 seconds elapsed"))
        self.assertIsNone(parse_build("[99/26] bad"))
        self.assertIsNone(parse_build("[0/0] bad"))

    def test_training_counter(self):
        self.assertEqual(parse_step("100 (1.43%) 12.0 it/s", 7000), 100)
        self.assertEqual(parse_step("step: 250 loss: 0.1", 7000), 250)
        self.assertIsNone(parse_step("compile step: 9000", 7000))
        self.assertIsNone(parse_step("nothing to report", 7000))

    def test_checkpoint_selection(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            for name in ("step-000004999.ckpt", "step-000000500.ckpt", "step-000005000.ckpt"):
                (base / name).write_bytes(b"checkpoint")
            (base / "step-000006000.ckpt").touch()  # incomplete
            last = latest_checkpoint(base)
            self.assertEqual(checkpoint_step(last), 5000)

    def test_ninja_artifact_progress(self):
        with tempfile.TemporaryDirectory() as d:
            build = Path(d)
            (build / "build.ninja").write_text(
                "build first.cuda.o: compile source.cu\n"
                "build second.cuda.o: compile second.cu\n"
                "build gsplat_cuda.so: link first.cuda.o second.cuda.o\n"
            )
            self.assertEqual(compiler_progress(build), (0, 3))
            (build / "first.cuda.o").write_bytes(b"ok")
            self.assertEqual(compiler_progress(build), (1, 3))
            (build / ".ninja_log").write_text(
                "# ninja log v5\n1\t2\t3\tsecond.cuda.o\tsha\n"
            )
            self.assertEqual(compiler_progress(build), (2, 3))

    def test_drive_dataset_local_cache(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            drive = tmp / "drive"
            (drive / "images").mkdir(parents=True)
            (drive / "sparse/0").mkdir(parents=True)
            (drive / "images/test.jpg").write_bytes(b"aaa")
            (drive / "sparse/0/cameras.bin").write_bytes(b"bb")
            cache = tmp / "cache"
            staged = stage_dataset(drive, "product", cache_root=cache)
            self.assertEqual((staged / "images/test.jpg").read_bytes(), b"aaa")
            # A second call reuses the same cache.
            self.assertEqual(stage_dataset(drive, "product", cache_root=cache), staged)
            (drive / "images/test.jpg").write_bytes(b"changed")
            staged = stage_dataset(drive, "product", cache_root=cache)
            self.assertEqual((staged / "images/test.jpg").read_bytes(), b"changed")
            self.assertEqual((drive / "images/test.jpg").read_bytes(), b"changed")
            meta = json.loads((cache / "product/dataset-manifest.json").read_text())
            self.assertIn("images/test.jpg", meta["signature"])


if __name__ == "__main__":
    unittest.main()
