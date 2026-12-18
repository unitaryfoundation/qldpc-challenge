#!/bin/bash
# Without Slurm: start workers on this machine, in the background. Run it on every machine
# that shares $YIELD_WORK_DIR; the queue keeps them from doing a unit twice.
#
#   HANDLE=@you bash launch/workers.sh                        # GPUs from nvidia-smi, cores-2 screen workers, 2 gate workers
#   HANDLE=@you GPUS="" SCREEN=32 GATE=4 bash launch/workers.sh   # a CPU-only machine
set -euo pipefail
: "${HANDLE:?set HANDLE=@you: the gate workers stage candidates under it}"
CAMPAIGN_DIR="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="$(cd "$CAMPAIGN_DIR/../../.." && pwd)"
PY="${PY:-$ROOT/.venv/bin/python}"
export YIELD_WORK_DIR="${YIELD_WORK_DIR:-$CAMPAIGN_DIR/work}"
export RIS_GPU_BIN="${RIS_GPU_BIN:-$ROOT/build/ris_gpu}"
if [ -z "${GPUS+set}" ]; then
  GPUS="$(nvidia-smi --query-gpu=index --format=csv,noheader 2>/dev/null | tr '\n' ' ' || true)"
fi
CORES="$(getconf _NPROCESSORS_ONLN)"
SCREEN="${SCREEN:-$(( CORES > 4 ? CORES - 2 : 1 ))}"
GATE="${GATE:-2}"
mkdir -p "$YIELD_WORK_DIR/logs"
H="$(hostname)"
for g in $GPUS; do
  CUDA_VISIBLE_DEVICES="$g" nohup "$PY" "$CAMPAIGN_DIR/run.py" confirm-worker \
    >> "$YIELD_WORK_DIR/logs/confirm-$H-gpu$g.log" 2>&1 &
  echo "confirm worker on GPU $g: pid $!"
done
for i in $(seq 1 "$SCREEN"); do
  OMP_NUM_THREADS=1 nohup "$PY" "$CAMPAIGN_DIR/run.py" screen-worker \
    >> "$YIELD_WORK_DIR/logs/screen-$H-$i.log" 2>&1 &
done
echo "$SCREEN screen workers"
for i in $(seq 1 "$GATE"); do
  nohup "$PY" "$CAMPAIGN_DIR/run.py" gate-worker --handle "$HANDLE" \
    >> "$YIELD_WORK_DIR/logs/gate-$H-$i.log" 2>&1 &
done
echo "$GATE gate workers"
