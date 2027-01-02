#!/bin/bash
# File the 26 mutually non-dominating parity-glue fills, one PR per code.
set -u
export PATH="$HOME/.local/bin:$PATH"
cd /home/mathys/github/qldpc-challenge
CAMP=research/campaigns/fill-empty-points-2026-12-10
i=0
for f in $(cat /tmp/opencode/boardq/file26_rest.json | python3 -c 'import json,sys; print(" ".join(json.load(sys.stdin)))'); do
  i=$((i+1))
  stem=$(basename "$f" .json)
  n=$(echo "$stem" | cut -d- -f1); k=$(echo "$stem" | cut -d- -f2)
  title="Add [[$n,$k,2]] coupled parity-glue filler at the empty ($n,$k) board point"
  echo "=== [$i/26] $stem ==="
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
    --json > "$CAMP/filing26-$stem.json" 2> "$CAMP/filing26-$stem.err"
  rc=$?
  python3 - "$CAMP/filing26-$stem.json" "$rc" "$stem" <<'PY'
import json, sys
stem = sys.argv[3]
try:
    rec = json.load(open(sys.argv[1]))
except Exception as e:
    print(f"  [{stem}] record unreadable: {e}"); sys.exit(0)
err = rec.get("error")
print(f"  [{stem}] exit={sys.argv[2]} pr={rec.get('pr_url')} "
      f"advancing={(rec.get('novelty') or {}).get('board_advancing')} "
      f"error={(err or {}).get('stage')} {(err or {}).get('message','')[:100]}")
PY
done
echo "ALL-DONE"
