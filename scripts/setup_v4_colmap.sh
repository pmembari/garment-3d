#!/usr/bin/env bash
# CPU-only install. No CUDA runtime or Nerfstudio dependency.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
if ! command -v colmap >/dev/null 2>&1; then
  apt-get update -qq
  apt-get install -y --no-install-recommends colmap
fi
colmap -h | head -n 8 || true
echo "COLMAP READY (CPU feature extraction and sequential matching)"
