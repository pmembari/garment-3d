"""V4 incremental reuse and CPU/GPU phase safety tests (no CUDA required)."""
import argparse
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from mouher3d.core import atomic_json, file_sha256, fingerprint, read_json
from mouher3d.v4_sampling import map_fps, prepare
from mouher3d.v4_geometry import choose_frames
from mouher3d.runtime_v4 import plan_valid, run


class V4IncrementalTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "v2"
        self.dest = self.root / "v4"
        for folder in ("00_source", "01_frames", "03_masks", "checkpoints/mouher3d"):
            (self.source/folder).mkdir(parents=True,exist_ok=True)
        video=self.source/"00_source/input.mp4"
        video.write_bytes(b"fixture video bytes kept unchanged")
        self.video_hash=file_sha256(video)
        names=[f"{i:06d}.jpg" for i in range(1,4)]
        atomic_json(self.source/"checkpoints/mouher3d/frames.json",{
            "files":names,"fps":5.0,"source_sha256":self.video_hash})
        for i,name in enumerate(names,1):
            Image.new("RGB",(128,96),(20*i,80,40)).save(self.source/"01_frames"/name)
            Image.new("L",(128,96),255).save(self.source/"03_masks"/f"{i:06d}.png")
        self.args = argparse.Namespace(root=self.root,source="v2",product="v4",
                                       foreground="v4-fg",source_fps=5.0,
                                       dense_fps=10.0,target=4,new_budget=1,
                                       neighbors=10,chunk=8,iterations=7000,max_jobs=2)

    @staticmethod
    def ffmpeg_stub(argv):
        template = Path(argv[-1])
        template.parent.mkdir(parents=True,exist_ok=True)
        for i in range(1,6):
            Image.new("RGB",(128,96),(10*i,100,70)).save(template.parent/f"{i:06d}.jpg")

    def build_plan(self):
        with patch("mouher3d.v4_sampling._run",side_effect=self.ffmpeg_stub), patch(
             "mouher3d.v4_sampling.shutil.which",return_value="/usr/bin/ffmpeg"):
            result=prepare(self.root,"v2","v4",source_fps=5,dense_fps=10,
                           target=4,new_budget=1)
        return result

    def test_exact_timestamp_mapping(self):
        result=map_fps(5.0,10.0,205,103)
        self.assertEqual(len(result),103)
        self.assertEqual(result[1],1)
        self.assertEqual(result[3],2)
        self.assertEqual(result[205],103)
        self.assertNotIn(2,result)

    def test_reuses_existing_source_masks_without_touching_source(self):
        before=(self.source/"03_masks/000001.png").read_bytes()
        plan=self.build_plan()
        self.assertEqual(len(plan["reused"]),3)
        self.assertEqual(len(plan["new_candidates"]),2)
        self.assertEqual(len(plan["new_selected"]),1)
        self.assertEqual(len(plan["pending_masks"]),1)
        self.assertTrue(plan_valid(self.root,"v2","v4",5.0,10.0,4,1))
        self.assertEqual((self.dest/"03_masks/000001.png").read_bytes(),before)
        self.assertEqual((self.source/"03_masks/000001.png").read_bytes(),before)

    def test_new_mask_not_required_for_cpu_sampling_phase(self):
        self.build_plan()
        with patch("mouher3d.runtime_v4.runtime_kind") as detect, patch(
             "mouher3d.runtime_v4._run") as process:
            detect.return_value.gpu=False
            detect.return_value.name="CPU"
            self.assertEqual(run(self.args),0)
            process.assert_not_called()
        status=read_json(self.dest/"checkpoints/mouher3d/runtime_v4.json")
        self.assertEqual(status["status"],"waiting_for_gpu")

    def test_gpu_runs_only_missing_segmentation_then_requests_cpu(self):
        plan=self.build_plan()
        new_name=plan["new_selected"][0]
        def simulator(command,repo):
            if "mouher3d.v4_segment" in " ".join(map(str,command)):
                Image.new("L",(128,96),255).save(
                    self.dest/"03_masks"/(Path(new_name).stem+".png"))
        with patch("mouher3d.runtime_v4.runtime_kind") as detect, patch(
             "mouher3d.runtime_v4._gpu_ready",return_value=True), patch(
             "mouher3d.runtime_v4._run",side_effect=simulator) as shell:
            detect.return_value.gpu=True
            detect.return_value.name="Tesla T4"
            self.assertEqual(run(self.args),0)
            self.assertEqual(shell.call_count,2)
        self.assertEqual(read_json(self.dest/"checkpoints/mouher3d/runtime_v4.json")["stage"],
                         "segment")
        self.assertFalse((self.dest/"06_geometry/approval.json").exists())

    def test_selection_and_geometry_fail_closed_before_approval(self):
        plan=self.build_plan()
        new_name=plan["new_selected"][0]
        Image.new("L",(128,96),255).save(
            self.dest/"03_masks"/(Path(new_name).stem+".png"))
        selection_names=sorted(plan["eligible"])
        selection_key=fingerprint(plan["config_key"],selection_names,"v4-selection-1")
        (self.dest/"04_selection").mkdir(parents=True)
        atomic_json(self.dest/"04_selection/selected.json",{
            "selected":selection_names,"key":selection_key,
            "method":"real_video_temporal_quality_v4"})
        for name in selection_names:
            (self.dest/"05_export/input").mkdir(parents=True,exist_ok=True)
            (self.dest/"05_export/masks").mkdir(parents=True,exist_ok=True)
            (self.dest/"05_export/input"/name).write_bytes((self.dest/"01_frames"/name).read_bytes())
            (self.dest/"05_export/masks"/(name+".png")).write_bytes(
                (self.dest/"03_masks"/(Path(name).stem+".png")).read_bytes())
        key=fingerprint(selection_key,10,.9,2.0,"v4-colmap-sequential-1")
        (self.dest/"06_geometry").mkdir()
        atomic_json(self.dest/"06_geometry/validation.json",{
            "key":key,"passes_numeric_gate":True,"registered":4,"expected":4,"point_count":650})
        with patch("mouher3d.runtime_v4.runtime_kind") as detect, patch(
             "mouher3d.runtime_v4._run") as shell:
            detect.return_value.gpu=False
            detect.return_value.name="CPU"
            self.assertEqual(run(self.args),0)
            shell.assert_not_called()
        state=read_json(self.dest/"checkpoints/mouher3d/runtime_v4.json")
        self.assertEqual(state["status"],"waiting_for_approval")
        self.assertFalse((self.dest/"06_geometry/approval.json").exists())

    def test_selection_diversity_and_quality(self):
        plan={"eligible":[f"{i:06d}.jpg" for i in range(1,9)]}
        scores={name:0 for name in plan["eligible"]}
        scores["000002.jpg"]=20
        scores["000008.jpg"]=20
        self.assertEqual(choose_frames(plan,scores,4),
            ["000002.jpg","000003.jpg","000005.jpg","000008.jpg"])

    def test_changed_source_refuses_prior_plan(self):
        self.build_plan()
        (self.source/"00_source/input.mp4").write_bytes(b"tampered input")
        with self.assertRaises(RuntimeError):
            plan_valid(self.root,"v2","v4",5.0,10.0,4,1)


if __name__=="__main__":
    unittest.main()
