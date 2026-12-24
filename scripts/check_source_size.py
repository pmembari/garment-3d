"""Check tracked handwritten source files against the 500-line limit."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SUFFIXES = {".py", ".js", ".cjs", ".mjs", ".ts", ".tsx", ".jsx", ".html", ".css", ".sh", ".yml", ".yaml"}
EXCLUDED_PARTS = {"vendor", "vendored", "third_party", "node_modules", "generated", "dist"}
LIMIT = 500


def main():
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
    root_entries = {name.split("/")[1] for name in tracked.decode("utf-8").split("\0") if name.startswith("mouher-dashboard/")}
    root_violation = len(root_entries) > 10
    print(f"Dashboard root: {len(root_entries)} tracked entries (maximum 10).")
    violations = []
    checked = 0
    for name in tracked.decode("utf-8").split("\0"):
        if not name:
            continue
        path = Path(name)
        if path.suffix not in SUFFIXES or EXCLUDED_PARTS.intersection(path.parts):
            continue
        source = ROOT / path
        if not source.is_file() or source.is_symlink():
            continue
        lines = len(source.read_bytes().splitlines())
        checked += 1
        if lines > LIMIT:
            violations.append((lines, name))
    for lines, name in sorted(violations, reverse=True):
        print(f"{lines:5d}  {name}")
    print(f"Checked {checked} files; {len(violations)} exceed {LIMIT} lines.")
    return int(bool(violations) or root_violation)


if __name__ == "__main__":
    sys.exit(main())
