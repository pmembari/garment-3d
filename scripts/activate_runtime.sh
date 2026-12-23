#!/usr/bin/env bash
set -euo pipefail
cd /content/mouher-job
test -s runtime.tar.zst
test -s runtime.sha256
sha256sum -c runtime.sha256
command -v zstd >/dev/null || { echo "Target lacks zstd; no installation allowed"; exit 1; }
tar --zstd -xf runtime.tar.zst -C /content
export TORCH_HOME=/content/mouher-torch-cache HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 PIP_NO_INDEX=1
test -s /content/mouher-model-path
test -d "$(cat /content/mouher-model-path)"
/content/mouher-v9-segment/bin/python - <<'PY'
import torch
from sam2.build_sam import build_sam2_video_predictor
assert torch.cuda.is_available() and torch.cuda.get_device_capability()==(7,5)
assert torch.cuda.get_device_properties(0).total_memory >= 14*1024**3
print("SAM2 CUDA runtime validated")
PY
/content/mouher-lhmpp-env/bin/python - <<'PY'
import torch,pytorch3d,torch_scatter,spconv,diff_gaussian_rasterization,simple_knn
from gsplat import rasterization
assert torch.cuda.is_available()
a=torch.ones(1,device="cuda");assert a.item()==1
print("LHM++ CUDA runtime imports validated")
PY
touch /content/mouher-runtime-ready
echo "PREBUILT RUNTIME ACTIVATED"
