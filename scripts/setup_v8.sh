#!/usr/bin/env bash
# Isolated LHM++ environment; does not touch the successful V6 environment.
set -euo pipefail
export PYTHONUNBUFFERED=1
cd "$1"
ENV=${2:-/content/mouher-lhmpp-env}
if ! command -v uv >/dev/null 2>&1; then
  python -m pip install uv
fi
uv python install 3.10
if [ ! -x "$ENV/bin/python" ]; then
  uv venv --seed --python 3.10 "$ENV"
fi
export PATH="$ENV/bin:$PATH"
P="$ENV/bin/python"
export MAX_JOBS=2
export TORCH_CUDA_ARCH_LIST=7.5
if [ ! -f "$ENV/.lhmpp-ready-v1" ]; then
  echo "V8 SETUP: PyTorch CUDA wheels"
  if ! command -v nvcc >/dev/null 2>&1; then
    echo "V8 requires CUDA toolkit (nvcc) for upstream CUDA extensions. Existing gsplat alone is not enough." >&2
    exit 2
  fi
  "$P" -m pip install 'pip<25' wheel 'setuptools==74.0.0' 'numpy==1.23.0' packaging ninja
  "$P" -m pip install torch==2.3.0 torchvision==0.18.0 torchaudio==2.3.0 xformers==0.0.26.post1 --index-url https://download.pytorch.org/whl/cu121
  "$P" -m pip install --no-build-isolation chumpy
  echo "V8 SETUP: official requirements"
  "$P" -m pip install -r requirements.txt 'opencv-python<4.12' 'opencv-python-headless<4.12' 'plyfile<1.1.3'
  "$P" -m pip install onnxruntime
  "$P" -m pip install --no-deps --force-reinstall 'gsplat==1.4.0+pt23cu121' --index-url https://docs.gsplat.studio/whl/pt23cu121
  "$P" -m pip install spconv-cu121
  "$P" -m pip install --only-binary=:all: torch_scatter -f https://data.pyg.org/whl/torch-2.3.0+cu121.html
  "$P" -m pip install fvcore iopath
  "$P" -m pip install --no-index --no-cache-dir pytorch3d -f https://dl.fbaipublicfiles.com/pytorch3d/packaging/wheels/py310_cu121_pyt230/download.html
  echo "V8 SETUP: CUDA extensions"
  "$P" -m pip install --no-build-isolation ./lib/pointops
  "$P" -m pip install --no-build-isolation git+https://github.com/ashawkey/diff-gaussian-rasterization/
  "$P" -m pip install --no-build-isolation git+https://github.com/camenduru/simple-knn/
fi
if [ "${MOUHER_BUILD_ONLY:-0}" = 1 ]; then
  "$P" -c 'import torch, pytorch3d, torch_scatter, spconv, diff_gaussian_rasterization, simple_knn'
  touch "$ENV/.lhmpp-ready-v1"
  exit 0
fi
"$P" - <<'PY'
import torch
assert torch.cuda.is_available(), "Select GPU runtime"
from gsplat import rasterization
import pytorch3d, torch_scatter, spconv, diff_gaussian_rasterization, simple_knn
m=torch.tensor([[0.,0.,3.]],device="cuda")
q=torch.tensor([[1.,0.,0.,0.]],device="cuda")
s=torch.full((1,3),.1,device="cuda")
o=torch.ones(1,device="cuda")*.8
c=torch.ones((1,3),device="cuda")
v=torch.eye(4,device="cuda")[None]
k=torch.tensor([[[30.,0.,16.],[0.,30.,16.],[0.,0.,1.]]],device="cuda")
r,_,_=rasterization(m,q,s,o,c,v,k,32,32)
torch.cuda.synchronize()
assert torch.isfinite(r).all()
print("V8 CUDA rasterizer ready:",torch.cuda.get_device_name(0))
PY
touch "$ENV/.lhmpp-ready-v1"
echo "V8 environment ready"
