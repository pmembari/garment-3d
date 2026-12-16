#!/usr/bin/env bash
# One entrypoint: CPU preparation -> manual GPU switch -> train -> manual CPU switch -> cleanup.
# Steps persist on Google Drive. It never switches Colab runtime automatically.
set -euo pipefail
export PYTHONUNBUFFERED=1
cd "$(dirname "$0")/.."
exec python -u -m mouher3d.runtime_v3 "$@"
