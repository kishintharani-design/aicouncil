#!/usr/bin/env bash
# AI Council — local launcher
set -euo pipefail
cd "$(dirname "$0")"

# Resolve a usable Python (3.10+ required)
PY="${PYTHON:-python3}"
$PY -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" \
  || { echo "Need Python 3.10+. Got: $($PY --version)"; exit 1; }

# Install deps if missing
$PY -c "import fastapi, uvicorn, httpx, pydantic" 2>/dev/null \
  || { echo "Installing dependencies…"; $PY -m pip install --user -q -r requirements.txt; }

exec $PY -m aicouncil "$@"
