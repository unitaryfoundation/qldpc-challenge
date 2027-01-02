#!/bin/bash
# One worker per GPU over the whole allocation. Workers claim units from the shared queue
# in $REFUTE_WORK_DIR until none is left, so this job can be resubmitted, run at any node
# count, or run as several jobs at once; a killed worker's unit is taken over by another
# once its heartbeat is --stale-minutes old.
#
# Set the node count and GPUs per node at submission; --ntasks-per-node must equal the
# GPUs per node (G below), since each task picks the GPU numbered SLURM_LOCALID:
#
#   RUNG=A sbatch -A <account> -p <partition> --nodes=N --ntasks-per-node=G --gres=gpu:G launch/rung.sbatch
#
# On a cluster that binds one GPU per task, submit with --gpus-per-task=1 instead of
# --gres and set PICK_GPU=0, so the task keeps the device Slurm gave it.
#
# Drain without killing a unit: touch "$REFUTE_WORK_DIR/STOP" (remove it before the next job).
#
#SBATCH --job-name=refute-rung
#SBATCH --cpus-per-task=8
#SBATCH --time=24:00:00
#SBATCH --signal=TERM@300
#SBATCH --output=slurm-%x-%j.out
set -euo pipefail
: "${RUNG:?set RUNG=A, B or C}"
CAMPAIGN_DIR="${CAMPAIGN_DIR:-$SLURM_SUBMIT_DIR}"
ROOT="$(cd "$CAMPAIGN_DIR/../../.." && pwd)"
export PY="${PY:-$ROOT/.venv/bin/python}"
export REFUTE_WORK_DIR="${REFUTE_WORK_DIR:-$CAMPAIGN_DIR/work}"
export RIS_GPU_BIN="${RIS_GPU_BIN:-$ROOT/build/ris_gpu}"
export PICK_GPU="${PICK_GPU:-1}"
export CAMPAIGN_DIR RUNG
mkdir -p "$REFUTE_WORK_DIR/logs"
# The venv's python directly: hundreds of concurrent `uv run` calls contend on the venv lock.
srun --kill-on-bad-exit=0 --cpus-per-task="$SLURM_CPUS_PER_TASK" bash -c '
  if [ "$PICK_GPU" = 1 ]; then export CUDA_VISIBLE_DEVICES="$SLURM_LOCALID"; fi
  export OMP_NUM_THREADS="$SLURM_CPUS_PER_TASK"
  exec "$PY" "$CAMPAIGN_DIR/run.py" worker --rung "$RUNG" \
    >> "$REFUTE_WORK_DIR/logs/$RUNG-$SLURM_JOB_ID-$SLURM_PROCID.log" 2>&1
'
