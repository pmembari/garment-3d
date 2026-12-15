#!/usr/bin/env bash
# V3 reuses only the explicitly approved V2 80-camera geometry.
# No source frames, SAM2 masks, V2 sparse model or successful checkpoint are changed.
set -euo pipefail
export PYTHONUNBUFFERED=1
cd "$(dirname "$0")/.."
P=/content/mouher-prebuilt-py310/bin/python
if [ ! -x "$P" ]; then
  echo "Missing isolated prebuilt environment. Run scripts/train_prebuilt.sh only if no V2 training is active." >&2
  exit 1
fi
echo "[V3 1/3] Construct foreground and face-quality dataset from approved V2 images"
"$P" -u -m mouher3d.v3 --source mouher-shirt-001-test-v2 --product mouher-shirt-001-test-v3
echo "[V3 2/3] Ensure training honors mask pixels"
"$P" -u -m mouher3d.training --product mouher-shirt-001-test-v3 --iterations 7000 --max-jobs 2 --heartbeat 15 --export --foreground-v3
echo "[V3 3/3] V3 training and PLY export completed."
