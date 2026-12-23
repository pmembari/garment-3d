#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then uv venv .venv --python 3.11; fi
uv pip install --python .venv/bin/python -r requirements.txt
if ! .venv/bin/python install_mobile_assets.py; then
  echo 'Warning: local mobile AI assets unavailable. Manual capture remains available. Retry: .venv/bin/python install_mobile_assets.py' >&2
fi
exec .venv/bin/python app.py
