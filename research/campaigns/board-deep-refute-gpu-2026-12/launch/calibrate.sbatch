#!/bin/bash
# One GPU, about an hour: times both ris_gpu kernels on ten targets spread over n and
# writes $REFUTE_WORK_DIR/calibration.json, which `run.py plan` reads to size units.
# Run it on the GPU model the rungs will use.
#
#   sbatch -A <account> -p <partition> launch/calibrate.sbatch
#
#SBATCH --job-name=refute-cal
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=8
#SBATCH --time=02:00:00
#SBATCH --output=slurm-%x-%j.out
set -euo pipefail
CAMPAIGN_DIR="${CAMPAIGN_DIR:-$SLURM_SUBMIT_DIR}"
ROOT="$(cd "$CAMPAIGN_DIR/../../.." && pwd)"
PY="${PY:-$ROOT/.venv/bin/python}"
export REFUTE_WORK_DIR="${REFUTE_WORK_DIR:-$CAMPAIGN_DIR/work}"
export RIS_GPU_BIN="${RIS_GPU_BIN:-$ROOT/build/ris_gpu}"
nvidia-smi --query-gpu=name,driver_version --format=csv
"$PY" "$CAMPAIGN_DIR/run.py" calibrate
