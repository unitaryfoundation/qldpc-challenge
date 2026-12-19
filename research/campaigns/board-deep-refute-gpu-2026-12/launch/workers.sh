#!/bin/bash
# Without Slurm: one worker per GPU on this machine, in the background. Start it on every
# machine that shares $REFUTE_WORK_DIR; the queue keeps them from running a unit twice.
#
#   RUNG=A bash launch/workers.sh            # every GPU nvidia-smi lists
#   RUNG=A GPUS="0 1 2 3" bash launch/workers.sh
set -euo pipefail
: "${RUNG:?set RUNG=A, B or C}"
CAMPAIGN_DIR="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="$(cd "$CAMPAIGN_DIR/../../.." && pwd)"
PY="${PY:-$ROOT/.venv/bin/python}"
export REFUTE_WORK_DIR="${REFUTE_WORK_DIR:-$CAMPAIGN_DIR/work}"
export RIS_GPU_BIN="${RIS_GPU_BIN:-$ROOT/build/ris_gpu}"
GPUS="${GPUS:-$(nvidia-smi --query-gpu=index --format=csv,noheader | tr '\n' ' ')}"
mkdir -p "$REFUTE_WORK_DIR/logs"
for g in $GPUS; do
  CUDA_VISIBLE_DEVICES="$g" nohup "$PY" "$CAMPAIGN_DIR/run.py" worker --rung "$RUNG" \
    >> "$REFUTE_WORK_DIR/logs/$RUNG-$(hostname)-gpu$g.log" 2>&1 &
  echo "worker on GPU $g: pid $!"
done
