#!/usr/bin/env python3
"""One-entrypoint raw Gaussian route; foreground V4 remains unchanged."""
from pathlib import Path
import sys

# Make repo-local mouher3d importable even when invoked as scripts/run_raw.py.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mouher3d.raw_gaussian import main

if __name__ == "__main__":
    raise SystemExit(main())
