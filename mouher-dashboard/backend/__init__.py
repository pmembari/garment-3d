"""Backend package and transitional flat-module import compatibility.

Keep one module identity for legacy callers while sources live in feature packages.
"""
import importlib.abc
import importlib.util
import sys
from pathlib import Path

MODULE_GROUPS = {
    "annotation_model": "capture",
    "capture_export": "capture",
    "capture_geometry": "capture",
    "capture_quality": "capture",
    "dataset_storage": "capture",
    "scene_metadata": "capture",
    "subject_light_quality": "capture",
    "subject_mask_tools": "capture",
    "subject_quality": "capture",
    "dashboard_capture_accept": "routes",
    "dashboard_capture_qa": "routes",
    "dashboard_capture_review": "routes",
    "dashboard_models": "routes",
    "dashboard_runtime": "routes",
    "dashboard_system": "routes",
    "dashboard_video": "routes",
    "docker_inventory": "runtime",
    "job_package": "runtime",
    "jobs": "runtime",
    "runtime_registry": "runtime",
    "transfers": "runtime",
    "studio": "studio",
    "studio_media": "studio",
    "studio_reconstruction": "studio"
}


class LegacyModuleFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        group = MODULE_GROUPS.get(fullname)
        if group is None:
            return None
        source = Path(__file__).parent / group / (fullname + ".py")
        return importlib.util.spec_from_file_location(fullname, source)


def install():
    if not any(isinstance(finder, LegacyModuleFinder) for finder in sys.meta_path):
        sys.meta_path.insert(0, LegacyModuleFinder())
