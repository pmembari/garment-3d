#!/usr/bin/env bash
# Start foreground-only V3 with approved V2 (or separately approved dense) poses.
# This script never modifies V2 images, checkpoints, or reconstruction.
set -euo pipefail
export PYTHONUNBUFFERED=1
cd "$(dirname "$0")/.."
P=/content/mouher-prebuilt-py310/bin/python
SOURCE="${SOURCE_PRODUCT:-mouher-shirt-001-test-v2}"
PRODUCT="${V3_PRODUCT:-mouher-shirt-001-test-v3}"
if [ ! -x "$P" ] || [ ! -f /content/mouher-prebuilt-py310/.mouher-ready-v1 ]; then
  echo "Preparing precompiled CUDA environment (without restarting V2 training)"
  bash scripts/train_prebuilt.sh --setup-only
fi
echo "[V3 1/4] Analyze real eye landmarks and blinking in isolated CPU environment"
bash scripts/face_qa_v3.sh --source "$SOURCE" --product "$PRODUCT"
echo "[V3 2/4] Build foreground-only RGB/mask dataset; preserve original cameras"
"$P" -u -m mouher3d.v3 --source "$SOURCE" --product "$PRODUCT"
echo "[V3 3/4] Verify mask-aware settings and train with existing prebuilt CUDA"
"$P" -u -m mouher3d.training --product "$PRODUCT" --iterations 7000 --max-jobs 2 --heartbeat 15 --export --foreground-v3
echo "[V3 4/4] Preserve original PLY and generate conservative isolated-splat cleanup"
"$P" -u -m mouher3d.refinement --product "$PRODUCT"
echo "V3 DONE: original PLY, cleaned PLY, face-quality CSV and cleanup QA on Drive."
