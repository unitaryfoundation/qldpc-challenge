#!/bin/bash
# File the 12 order-independent parity-glue fills, one PR per code.
# submit-batch cannot take per-candidate --pr-title, so this loops submit.
set -u
export PATH="$HOME/.local/bin:$PATH"
cd /home/mathys/github/qldpc-challenge
CAMP=research/campaigns/fill-empty-points-2026-12-10
FILES="$(cat /tmp/opencode/boardq/spine_remaining.json | python3 -c 'import json,sys; print(" ".join(json.load(sys.stdin)))')"
i=0
for f in $FILES; do
  i=$((i+1))
  stem=$(basename "$f" .json)
  n=$(echo "$stem" | cut -d- -f1); k=$(echo "$stem" | cut -d- -f2)
  title="Add [[$n,$k,2]] coupled parity-glue filler at the empty ($n,$k) board point"
  echo "=== [$i/12] $stem ==="
  ./qldpc submit "$f" \
    --authors @mathysrennela \
    --model "GLM-5.3-Flash" \
    --harness "opencode" \
    --family other \
    --fast-trials 8000 \
    --trials 8000 \
    --stub-note \
    --open-pr \
    --base-ref origin/main \
    --pr-title "$title" \
    --json > "$CAMP/filing-$stem.json" 2> "$CAMP/filing-$stem.err"
  rc=$?
  python3 - "$CAMP/filing-$stem.json" "$rc" <<'PY'
import json, sys
try:
    rec = json.load(open(sys.argv[1]))
except Exception as e:
    print("  record unreadable:", e); sys.exit(0)
print("  exit:", sys.argv[2], "| pr:", rec.get("pr_url") or rec.get("pr"), "| status:", rec.get("status"), "| error:", (rec.get("error") or {}).get("stage") if isinstance(rec.get("error"), dict) else rec.get("error"))
PY
done
echo "ALL DONE"
