#!/usr/bin/env bash
# Keep MediaPipe/protobuf 4 in a separate CPU venv; Nerfstudio needs protobuf 3.
set -euo pipefail
export PYTHONUNBUFFERED=1
cd "$(dirname "$0")/.."
ENV=/content/mouher-face-py310
if [ ! -x "$ENV/bin/python" ]; then
  command -v uv >/dev/null || python -m pip install -q uv
  uv python install 3.10
  uv venv --python 3.10 --seed "$ENV"
fi
if ! "$ENV/bin/python" -c 'import mediapipe as mp; assert hasattr(mp, "solutions"); import cv2' >/dev/null 2>&1; then
  echo "Installing isolated CPU Face Mesh (no changes to training CUDA environment)"
  "$ENV/bin/python" -m pip install --only-binary=:all: \
    'mediapipe==0.10.21' 'numpy==1.26.4' \
    'opencv-contrib-python==4.10.0.84' 'protobuf>=4.25.3,<5'
fi
"$ENV/bin/python" -u -m mouher3d.face_landmarks "$@"
