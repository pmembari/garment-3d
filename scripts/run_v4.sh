#!/usr/bin/env bash
set -euo pipefail
export PYTHONUNBUFFERED=1
cd "$(dirname "$0")/.."
exec python -u -m mouher3d.runtime_v4 "$@"
