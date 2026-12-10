#!/bin/bash
set -u
export PATH="$HOME/.local/bin:$PATH"
cd /home/mathys/github/qldpc-worktrees/deepverify-calib
SHELF=$(ls -d research/candidates/20261210-173956-* | head -1)
for f in "$SHELF"/*.json; do
  case "$f" in *run.json) continue;; esac
  echo "=== gate $f"
  uv run --extra research python research/kit/coordination.py gate "$f" 2>&1 | tail -2
done
echo "ALL GATES DONE"
