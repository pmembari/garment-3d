#!/usr/bin/env bash
# Optional dense real-frame candidate experiment. Creates new V3 source product;
# V2 remains read-only. Stops at geometry gate, never auto-approves new poses.
set -euo pipefail
export PYTHONUNBUFFERED=1
cd "$(dirname "$0")/.."
ROOT=/content/drive/MyDrive/3Ds
BASE="${SOURCE_PRODUCT:-mouher-shirt-001-test-v2}"
DENSE="${DENSE_PRODUCT:-mouher-shirt-001-test-v3-dense}"
FPS="${FPS:-10}"
TARGET="${TARGET:-96}"
CHUNK="${CHUNK:-16}"
SOURCE="$ROOT/$BASE"
DEST="$ROOT/$DENSE"
[ "$BASE" != "$DENSE" ] || { echo "Refusing same source/destination product" >&2; exit 1; }
[ -f "$SOURCE/00_source/input.mp4" ] || { echo "Missing real V2 source video" >&2; exit 1; }
mkdir -p "$DEST/00_source" "$DEST/checkpoints"
if [ ! -e "$DEST/00_source/input.mp4" ]; then
  cp "$SOURCE/00_source/input.mp4" "$DEST/00_source/input.mp4"
elif ! cmp -s "$SOURCE/00_source/input.mp4" "$DEST/00_source/input.mp4"; then
  echo "Source video differs from existing dense experiment. Refusing overwrite." >&2
  exit 1
fi
if [ ! -e "$DEST/checkpoints/sam2.1_hiera_small.pt" ]; then
  cp "$SOURCE/checkpoints/sam2.1_hiera_small.pt" "$DEST/checkpoints/sam2.1_hiera_small.pt"
fi
echo "[DENSE 1/4] Extract actual video frames at ${FPS}fps (never synthetic angles)"
python -u -m mouher3d.cli frames --product "$DENSE" --fps "$FPS" --target "$TARGET" --chunk "$CHUNK"
echo "[DENSE 2/4] YOLO padded detection + SAM2 segmentation (GPU)"
python -u -m mouher3d.cli masks --product "$DENSE" --fps "$FPS" --target "$TARGET" --chunk "$CHUNK" --box-padding 0.08
echo "[DENSE 3/4] Select ${TARGET} real high-quality frames with temporal coverage"
python -u -m mouher3d.cli select --product "$DENSE" --fps "$FPS" --target "$TARGET" --chunk "$CHUNK" --smart-select
echo "[DENSE 4/4] Fresh masked COLMAP camera poses (CPU)"
python -u -m mouher3d.cli geometry --product "$DENSE" --fps "$FPS" --target "$TARGET" --chunk "$CHUNK"
echo "DENSE GEOMETRY BUILT. Review 06_geometry/sparse and validation.json."
echo "Do NOT run training until numeric gate passes AND approval.json matches the NEW geometry key."
echo "After geometry approval: SOURCE_PRODUCT=$DENSE V3_PRODUCT=${DENSE}-fg bash scripts/train_v3.sh"
