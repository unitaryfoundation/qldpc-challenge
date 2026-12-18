#!/bin/bash
# Once per checkout, on a machine with nvcc and the GPU model the campaign will run on.
# RIS_ARCH defaults to `native` (the GPU nvcc sees); set it, e.g. RIS_ARCH=sm_80, to build
# on a login node for another architecture.
#   bash launch/setup.sh
set -euo pipefail
CAMPAIGN_DIR="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="$(cd "$CAMPAIGN_DIR/../../.." && pwd)"
cd "$ROOT"
uv sync --frozen --extra research
make fast
make ris RIS_ARCH="${RIS_ARCH:-native}"
.venv/bin/python -c "import sys; sys.path.insert(0, 'verify'); import gf2_fast; print('accelerator ok')"
test -x build/ris_gpu && echo "ris_gpu ok: build/ris_gpu"
