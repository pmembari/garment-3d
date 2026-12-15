import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mouher3d.core import Settings, Workspace, atomic_json, read_json, fingerprint


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Workspace(Settings(Path(self.temp.name), "shirt"))
        self.addCleanup(self.temp.cleanup)

    def test_completed_requires_key_and_valid_file(self):
        w = self.workspace
        key = fingerprint("video", 10)
        w.mark("frames", key, files=["000001.jpg"])
        self.assertTrue(w.completed("frames", key, lambda: True))
        self.assertFalse(w.completed("frames", "different", lambda: True))
        self.assertFalse(w.completed("frames", key, lambda: False))
        self.assertFalse(w.decision("frames", key, lambda: True))
        self.assertTrue(w.decision("frames", key, lambda: False))

    def test_ask_mode_prompts(self):
        w = Workspace(Settings(Path(self.temp.name), "shirt", run_mode="ask"))
        with patch("builtins.input", return_value=""):
            self.assertTrue(w.decision("missing", "key", lambda: False))
        with patch("builtins.input", return_value="s"):
            with self.assertRaises(ValueError):
                w.decision("missing", "key", lambda: False)

    def test_atomic_json(self):
        location = self.workspace.root / "test.json"
        atomic_json(location, {"a": 1})
        self.assertEqual(read_json(location), {"a": 1})


if __name__ == "__main__":
    unittest.main()
