#!/bin/bash
# CPU workers: the screen (ROLE=screen, one task per core) or the gate (ROLE=gate, a few
# tasks; set HANDLE to the @handle staged candidates are authored under). Both read and
# write the same queue as the GPU job, so run them beside it, on any CPU partition that
# shares $YIELD_WORK_DIR.
#
#   ROLE=screen sbatch -A <account> -p <cpu-partition> --nodes=N --ntasks-per-node=C launch/cpu.sbatch
#   ROLE=gate HANDLE=@you sbatch -A <account> -p <cpu-partition> --ntasks=4 --cpus-per-task=4 launch/cpu.sbatch
#
# A screen worker uses one core: its CPU-hours are its wall-clock hours. Gate workers run
# the deep-verify ladder, which can use more; their wall-clock hours are what the
# allocation counts, so give them few cores each. MODEL, when set, is written to
# provenance.model on what the gate workers stage.
#
#SBATCH --job-name=yield-cpu
#SBATCH --cpus-per-task=1
#SBATCH --time=24:00:00
#SBATCH --signal=TERM@300
#SBATCH --output=slurm-%x-%j.out
set -euo pipefail
: "${ROLE:?set ROLE=screen or ROLE=gate}"
if [ "$ROLE" = gate ]; then : "${HANDLE:?set HANDLE=@you for the gate workers}"; fi
CAMPAIGN_DIR="${CAMPAIGN_DIR:-$SLURM_SUBMIT_DIR}"
ROOT="$(cd "$CAMPAIGN_DIR/../../.." && pwd)"
export PY="${PY:-$ROOT/.venv/bin/python}"
export YIELD_WORK_DIR="${YIELD_WORK_DIR:-$CAMPAIGN_DIR/work}"
export YIELD_HANDLE="${HANDLE:-}" YIELD_MODEL="${MODEL:-}"
export CAMPAIGN_DIR ROLE
mkdir -p "$YIELD_WORK_DIR/logs"
srun --kill-on-bad-exit=0 --cpus-per-task="$SLURM_CPUS_PER_TASK" bash -c '
  export OMP_NUM_THREADS="$SLURM_CPUS_PER_TASK"
  exec "$PY" "$CAMPAIGN_DIR/run.py" "$ROLE-worker" \
    >> "$YIELD_WORK_DIR/logs/$ROLE-$SLURM_JOB_ID-$SLURM_PROCID.log" 2>&1
'
