#!/usr/bin/env bash
# CPU-only preparer. Separate from CUDA Nerfstudio and safe to rerun.
set -euo pipefail
export PYTHONUNBUFFERED=1
cd "$(dirname "$0")/.."
ENV=/content/mouher-face-py310
if [ ! -x "$ENV/bin/python" ]; then
  command -v uv >/dev/null || python -m pip install -q uv
  uv python install 3.10
  uv venv --python 3.10 --seed "$ENV"
fi
P="$ENV/bin/python"
if ! "$P" -c 'import mediapipe as mp; import cv2, scipy, plyfile; assert hasattr(mp, "solutions")' >/dev/null 2>&1; then
  echo "Installing CPU-only image/face/PLY packages into isolated environment"
  "$P" -m pip install --only-binary=:all: \
    'mediapipe==0.10.21' 'numpy==1.26.4' \
    'opencv-contrib-python==4.10.0.84' 'protobuf>=4.25.3,<5' \
    'scipy>=1.11,<2' 'plyfile>=1,<2'
fi
echo "CPU PREP ENV READY: $P"
