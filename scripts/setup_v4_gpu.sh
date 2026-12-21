#!/usr/bin/env bash
# The new-only SAM2 stage runs with Colab's GPU Python, not Nerfstudio's
# pinned Python 3.10 environment. Existing V2 SAM2 masks are never recomputed.
set -euo pipefail
export PYTHONUNBUFFERED=1
cd "$(dirname "$0")/.."
python - <<'PY'
import torch
if not torch.cuda.is_available():
    raise SystemExit("V4 SAM2 requires Colab GPU")
print("V4 SAM2 GPU READY:", torch.cuda.get_device_name(0), flush=True)
PY
python -m pip install -r requirements-preprocess.txt
if ! python -c "from sam2.build_sam import build_sam2_video_predictor" >/dev/null 2>&1; then
  mkdir -p /content/mouher-deps
  if [ ! -f /content/mouher-deps/sam2-src/setup.py ]; then
    git clone --depth 1 https://github.com/facebookresearch/sam2.git /content/mouher-deps/sam2-src
  fi
  # The CUDA custom hole-filling extension is optional; inference still uses GPU.
  SAM2_BUILD_CUDA=0 python -m pip install --no-build-isolation -e /content/mouher-deps/sam2-src
fi
python -c "import torch, sam2; from sam2.build_sam import build_sam2_video_predictor; assert torch.cuda.is_available(); print('V4 SAM2 INSTALLED', flush=True)"
