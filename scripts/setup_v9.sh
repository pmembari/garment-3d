#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONUNBUFFERED=1
command -v uv >/dev/null || python -m pip install uv
export PATH="$HOME/.local/bin:$PATH"
E=/content/mouher-v9-segment
if [ ! -x "$E/bin/python" ]; then uv venv --seed --python 3.10 "$E"; fi
P="$E/bin/python"
"$P" -m pip install torch==2.5.1 torchvision==0.20.1 --index-url https://download.pytorch.org/whl/cu124
SAM2_BUILD_CUDA=0 "$P" -m pip install 'git+https://github.com/facebookresearch/sam2.git@c2ec8e14a185632b0a5d8b161928ceb50197eddc' 'numpy<2' pillow
mkdir -p /content/mouher-v9-weights
curl --fail --location --retry 3 https://dl.fbaipublicfiles.com/segment_anything_2/092824/sam2.1_hiera_large.pt -o /content/mouher-v9-weights/sam2.1_hiera_large.pt
"$P" - <<'PY'
import torch
from sam2.build_sam import build_sam2_video_predictor
from torchvision.models.detection import retinanet_resnet50_fpn_v2, RetinaNet_ResNet50_FPN_V2_Weights
import os
build_only=os.environ.get("MOUHER_BUILD_ONLY")=="1"
if not build_only:
    assert torch.cuda.is_available()
    print("V9 GPU", torch.cuda.get_device_name(0), torch.cuda.get_device_properties(0).total_memory//2**20, "MiB")
det=retinanet_resnet50_fpn_v2(weights=RetinaNet_ResNet50_FPN_V2_Weights.DEFAULT)
del det
model=build_sam2_video_predictor("configs/sam2.1/sam2.1_hiera_l.yaml","/content/mouher-v9-weights/sam2.1_hiera_large.pt",device="cpu" if build_only else "cuda")
print("V9 SEGMENTATION READY",flush=True)
PY
# LHM++ has its own environment, with CUDA 12.1 extension compatibility.
B=/content/mouher-lhmpp
if [ ! -d "$B/.git" ]; then git clone https://github.com/aigc3d/LHM-plusplus.git "$B"; fi
git -C "$B" checkout --detach 906b5d9fb967ab42efb92f6fa55bf22cac86b653
git -C "$B" submodule update --init --recursive
bash scripts/setup_v8.sh "$B" /content/mouher-lhmpp-env
echo "V9 SETUP READY"
