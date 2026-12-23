#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
bash scripts/train_prebuilt.sh --setup-only
# Isolate SAM2 from the proven Nerfstudio / gsplat environment.
export PATH="/root/.local/bin:$PATH"
E=/content/mouher-sam2
uv venv --python 3.10 --seed "$E"
P="$E/bin/python"
"$P" -m pip install torch==2.5.1 torchvision==0.20.1 --index-url https://download.pytorch.org/whl/cu124
SAM2_BUILD_CUDA=0 "$P" -m pip install 'git+https://github.com/facebookresearch/sam2.git@c2ec8e14a185632b0a5d8b161928ceb50197eddc' 'numpy<2' pillow
mkdir -p /content/mouher-sam2-weights
curl --fail --location --retry 3 https://dl.fbaipublicfiles.com/segment_anything_2/092824/sam2.1_hiera_small.pt -o /content/mouher-sam2-weights/sam2.1_hiera_small.pt
"$P" - <<'PY'
import torch
from sam2.build_sam import build_sam2_video_predictor
assert torch.cuda.is_available()
model = build_sam2_video_predictor("configs/sam2.1/sam2.1_hiera_s.yaml", "/content/mouher-sam2-weights/sam2.1_hiera_small.pt", device="cuda")
print("SAM2 MODEL READY", torch.cuda.get_device_name(0), flush=True)
PY
