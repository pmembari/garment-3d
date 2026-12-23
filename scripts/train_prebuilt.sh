#!/usr/bin/env bash
set -euo pipefail
export PYTHONUNBUFFERED=1
ENV=/content/mouher-prebuilt-py310
cd "$(dirname "$0")/.."
echo "[1/4] Preparing isolated Python 3.10 environment"
python -m pip install uv
uv python install 3.10
if [ ! -x "$ENV/bin/python" ]; then
  uv venv --python 3.10 --seed "$ENV"
fi
export PATH="$ENV/bin:$PATH"
P="$ENV/bin/python"
if [ ! -f "$ENV/.mouher-ready-v1" ]; then
  echo "[2/4] Installing pinned CUDA wheels and Nerfstudio"
  "$P" -m pip install torch==2.4.0 torchvision==0.19.0 --index-url https://download.pytorch.org/whl/cu124
  printf '%s\n' 'torch==2.4.0' 'torchvision==0.19.0' 'gsplat==1.4.0+pt24cu124' 'numpy<2' > "$ENV/constraints.txt"
  "$P" -m pip install --only-binary=:all: --no-deps 'gsplat==1.4.0+pt24cu124' --index-url https://docs.gsplat.studio/whl/pt24cu124
  "$P" -m pip install -c "$ENV/constraints.txt" nerfstudio==1.1.5 'numpy<2' tqdm
fi
echo "[3/4] Testing precompiled CUDA extension; JIT forbidden"
"$P" - <<'PY'
import torch
from gsplat import csrc
assert torch.cuda.is_available()
from gsplat import rasterization
means = torch.tensor([[0.,0.,3.]],device="cuda",requires_grad=True)
quats = torch.tensor([[1.,0.,0.,0.]],device="cuda")
scales = torch.full((1,3),0.1,device="cuda")
opacities = torch.ones(1,device="cuda") * 0.8
colors = torch.ones((1,3),device="cuda")
view = torch.eye(4,device="cuda")[None]
K = torch.tensor([[[30.,0.,16.],[0.,30.,16.],[0.,0.,1.]]],device="cuda")
image, alpha, meta = rasterization(means,quats,scales,opacities,colors,view,K,32,32)
image.sum().backward()
torch.cuda.synchronize()
print("PREBUILT CUDA READY", torch.__version__, torch.cuda.get_device_name(0))
PY
echo "[3/4] Checking Nerfstudio metric bridge import and CLI"
"$P" -u -m mouher3d.metric_bridge --check
"$P" -u -m mouher3d.metric_bridge splatfacto --help > /tmp/mouher-splatfacto-help.txt
touch "$ENV/.mouher-ready-v1"
if [ "${1:-}" = "--setup-only" ]; then
  echo "PREBUILT ENV READY (setup only; V2 training skipped)"
  exit 0
fi
echo "[4/4] Starting training with existing approved dataset"
exec "$P" -u -m mouher3d.training --product mouher-shirt-001-test-v2 --iterations 7000 --max-jobs 2 --heartbeat 15 --export "$@"
