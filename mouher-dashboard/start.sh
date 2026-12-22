#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then uv venv .venv --python 3.11; fi
uv pip install --python .venv/bin/python -r requirements.txt
exec .venv/bin/python app.py
