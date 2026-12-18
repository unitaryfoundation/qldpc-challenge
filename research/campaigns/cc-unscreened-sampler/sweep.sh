#!/usr/bin/env bash
# A resumable two-stage sweep of the unscreened board frontier.
#
#   sweep.sh start [--minutes N]   resume the sweep from the ledger
#   sweep.sh stop                  stop after the current child, cleanly
#   sweep.sh status                what is done, free, and queued to re-measure
#
# Why it is resumable: every region's completion lives in ``ledger.json``. A
# stopped region is written ``partial`` (in flight) or ``unrun`` (never reached),
# and neither counts as screened, so the next ``start`` re-offers it. No run is
# ever "in progress" from the ledger's point of view.
#
# Two stages (the depth split):
#   stage 1 (breadth): screen the whole free pool at ``TRIALS`` (default 2000),
#     which is cheap, and collect the survivors.
#   stage 2 (depth): re-measure only those survivors at the gate's own deep
#     depth, ``verify/gate_changed._budget(n, deep=True)`` = ``25000 + 120*n``
#     trials (read from the trusted file, so it cannot drift). A survivor at
#     breadth is a hypothesis; this is where it either dies or earns a look.
#
# The sweep covers the WHOLE board (``--max-n`` defaults to the board's own
# limit, verify MAX_N = 1000): this is a continuous campaign, so the hard, large
# parents simply take longer, and the draw orders the cheapest regions first so
# the easy ones clear out of the way.
#
# ``C-COLUMN-CNOT`` is excluded while code-calculus-dev#1081 is open: its
# enumeration is not lazy and takes minutes-to-unbounded per parent, which would
# hang the sweep. The remaining 8 families are swept.
#
# Nothing here writes to codes/ or verify/, and nothing is committed.

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MAIN="${MAIN:-/home/mathys/github/qldpc-challenge}"
LEDGER="${LEDGER:-$HERE/ledger.json}"
CACHE="${CACHE:-/tmp/opencode/cc-parent-cache}"
CODE_CALCULUS="${CODE_CALCULUS:-/home/mathys/github/code-calculus-dev}"
UV="${UV:-/home/mathys/.local/bin/uv}"
P="${P:-6}"
TRIALS="${TRIALS:-2000}"
# Stage 2 depth is read from the gate per parent n (25000 + 120*n), not set
# here: see remeasure.py. DEEP_TRIALS is kept only as a floor for the report.
DEEP_TRIALS="${DEEP_TRIALS:-}"
# A slice's wall budget is now derived per draw from the cost of its regions, so
# an expensive band gets a window long enough to finish a region instead of being
# re-drawn and re-killed (see cost.py). These bound it: OLD flat default became
# both a floor (never shorter than this) and a ceiling.
WINDOW_MIN="${WINDOW_MIN:-300}"
WINDOW_MAX="${WINDOW_MAX:-7200}"
# How many free regions one slice hands out, total across workers. A slice that
# draws the WHOLE pool writes an `unrun` marker for every region it does not
# reach -- 14k+ rows to record a few dozen screened ones -- and re-serialises the
# pool every slice. Bounded, the marker file is proportional to the work done.
# The draw is cheapest-first, so a batch is the next-cheapest regions; --all
# (BATCH=0) is still available for a one-shot run.
BATCH="${BATCH:-2000}"
# How many folded run directories to keep for inspection. -1 keeps all. A
# continuous whole-board campaign would otherwise accumulate them without bound.
KEEP_RUNS="${KEEP_RUNS:-3}"
STATE="${STATE:-$HERE/sweep-state}"
STOP_FILE="$STATE/STOP"
LOG="$STATE/sweep.log"

# The 8 swept families; C-COLUMN-CNOT is held back (issue #1081).
FAMILIES="${FAMILIES:-C-ADD-CHECK,C-DELETE-CHECK,E-PEEL,E-PUNCTURE,E-EXTEND,E-GRAFT,E-SPLIT,P-REBASE}"

run() { ( cd "$MAIN" && "$UV" run --extra research python "$@" ); }

cmd_start() {
  local minutes=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --minutes) minutes="$2"; shift 2 ;;
      *) echo "unknown option: $1" >&2; return 2 ;;
    esac
  done
  mkdir -p "$STATE"
  # Refuse a second concurrent sweep: two runs would both fold into the same
  # ledger and race on the draw, and a "free region" is only free relative to
  # the ledger, so concurrent runs double-screen. One sweep at a time.
  #
  # The lock is self-healing: a pid that is not alive, or is alive but is not a
  # sweep.sh, is a stale lock (a killed run leaves one) and is replaced. Only a
  # live sweep.sh process blocks a start.
  local lock="$STATE/sweep.pid"
  if [ -f "$lock" ]; then
    local oldpid; oldpid="$(cat "$lock" 2>/dev/null | tr -d '[:space:]' || echo "")"
    local running=0
    if [ -n "$oldpid" ] && kill -0 "$oldpid" 2>/dev/null; then
      if ps -o args= -p "$oldpid" 2>/dev/null | grep -q "sweep\.sh"; then
        running=1
      fi
    fi
    if [ "$running" -eq 1 ]; then
      echo "a sweep is already running (pid $oldpid); stop it first" >&2
      return 3
    fi
    echo "clearing stale lock (pid $oldpid is not a live sweep)" >&2
  fi
  echo $$ > "$lock"
  # Clear the lock on any exit from this function (normal, stop, or error).
  trap 'rm -f "'"$lock"'"' RETURN
  rm -f "$STOP_FILE"
  local seed; seed="$(date -u +%Y%m%d)"
  # A unique id for THIS invocation. Every filename a run writes carries it, so
  # a restart can never collide with, overwrite, or re-fold an earlier run's
  # output -- the defect that made `slice` alone unsafe (slice numbering restarts
  # at 0 each start, and the files are opened "w").
  local runid; runid="$(date -u +%Y%m%dT%H%M%S)-$$"
  # Each run gets its own screen directory: the fold globs this directory only,
  # which is now the whole of "which files are mine".
  local rdir="$STATE/run-$runid"
  mkdir -p "$rdir"
  echo "run id: $runid  (screen dir: $rdir)"
  # Total wall budget for this invocation (0 = none).
  local deadline=0
  [ -n "$minutes" ] && deadline=$(( $(date +%s) + minutes * 60 ))

  # Slices: each pass screens a bounded batch, then folds it into the ledger, so
  # a kill at any point loses at most one slice (never the whole run). This is
  # what makes the sweep both restartable and check-pointed -- the ledger is
  # rewritten once per slice, not once at the end.
  local slice=0
  local empty_slices=0
  # The durable survivor aggregate, declared here so the stage-2 tail can use it
  # even when the loop broke on its first iteration (STOP already present, or an
  # empty pool).
  local surv="$STATE/survivors.jsonl"
  local runid_done=0
  while :; do
    [ -f "$STOP_FILE" ] && { echo "STOP seen before slice $slice"; break; }
    if [ "$deadline" -ne 0 ] && [ "$(date +%s)" -ge "$deadline" ]; then
      echo "time budget reached before slice $slice"; break
    fi

    local draw="$STATE/sweep-draw.json"
    echo "== draw free pool (batch ${BATCH}; 0 = whole pool) =="
    if [ "$BATCH" -gt 0 ]; then
      run "$HERE/coverage_ledger.py" draw \
        --ledger "$LEDGER" --board "$MAIN/codes" \
        --cache-dir "$CACHE" --code-calculus "$CODE_CALCULUS" \
        --families "$FAMILIES" --size "$BATCH" --seed "$seed" --out "$draw"
    else
      run "$HERE/coverage_ledger.py" draw \
        --ledger "$LEDGER" --board "$MAIN/codes" \
        --cache-dir "$CACHE" --code-calculus "$CODE_CALCULUS" \
        --families "$FAMILIES" --all --seed "$seed" --out "$draw"
    fi

    local free
    free="$(python3 -c 'import json,sys;print(len(json.load(open(sys.argv[1]))["draw"]))' "$draw")"
    echo "slice $slice: free regions: $free"
    if [ "$free" -eq 0 ]; then
      echo "pool is empty: nothing left to sweep"
      break
    fi

    # Cost-aware window: size the slice from the draw's most expensive region so
    # the tail of the (cheapest-first) batch can actually finish, instead of
    # being cut off and re-offered forever. SLICE_SECONDS overrides the derived
    # window for a one-off experiment.
    local window
    if [ -n "${SLICE_SECONDS:-}" ]; then
      window="$SLICE_SECONDS"
    else
      window="$(python3 "$HERE/cost.py" --window-for "$draw" --ledger "$LEDGER" \
                  --base "$WINDOW_MIN" --cap "$WINDOW_MAX")"
    fi
    echo "slice $slice: window ${window}s (floor ${WINDOW_MIN}s, cap ${WINDOW_MAX}s)"

    python3 "$HERE/split_draw.py" --draw "$draw" --out "$rdir" --parts "$P" >/dev/null

    echo "== slice $slice: breadth screen at $TRIALS trials, $P workers, ${window}s =="
    local pids=()
    local names=()
    for i in $(seq 0 $((P - 1))); do
      local shard="$rdir/draw-$i.json"
      [ -f "$shard" ] || continue
      run "$HERE/run_draw.py" \
        --draw "$shard" --board "$MAIN/codes" --out "$rdir" \
        --code-calculus "$CODE_CALCULUS" --cache-dir "$CACHE" \
        --trials "$TRIALS" --shards 1 --tag "sl${slice}w$i-" \
        --stop-file "$STOP_FILE" \
        --seconds "$window" \
        >>"$LOG" 2>&1 &
      pids+=($!)
      names+=("sl${slice}w$i")
    done
    # A worker that dies (a bug, an OOM) must not take the sweep down: the
    # regions it did not finish stay `unrun`/`partial` and are re-offered by
    # the next slice. Report failures, then carry on.
    local k=0
    for pid in "${pids[@]}"; do
      if ! wait "$pid"; then
        echo "WARNING: worker ${names[$k]} exited non-zero (see $LOG)"
      fi
      k=$((k + 1))
    done

    echo "== slice $slice: checkpoint into the ledger =="
    # Fold exactly this run's slice-$slice files, by name, out of the run's own
    # directory. A glob over a shared directory would also catch an earlier run's
    # files; scoping to $rdir makes that impossible by construction.
    local files=()
    for f in "$rdir"/sl${slice}w*-screen-*.jsonl \
             "$rdir"/sl${slice}w*-regions*.jsonl; do
      [ -s "$f" ] && files+=("$f")
    done
    if [ "${#files[@]}" -eq 0 ]; then
      # A slice drew regions but no worker flushed a non-empty file: it was
      # killed (SIGKILL, OOM) before the first write, or all workers died. The
      # drawn regions stay free (nothing was folded), so retrying is correct and
      # abandoning the campaign is not. Guard against an infinite spin with a
      # consecutive-empty counter; a genuine empty pool is caught above.
      empty_slices=$((empty_slices + 1))
      echo "slice $slice produced no non-empty line files ($empty_slices in a row)"
      if [ "$empty_slices" -ge 3 ]; then
        echo "3 consecutive empty slices; stopping (check $LOG)"
        break
      fi
      slice=$((slice + 1))
      continue
    fi
    empty_slices=0
    run "$HERE/coverage_ledger.py" record-from-screen \
      --ledger "$LEDGER" --campaign "sweep-$runid-$slice" --seed "$seed" \
      --note "sweep breadth $TRIALS trials, $P workers, slice $slice, run $runid" \
      --input "${files[@]}"

    # Stage 2 collects survivors across every slice *of this run* so far. Scoped
    # to $rdir, so a stale file from an earlier run cannot leak in. The result is
    # then MERGED with the running aggregate: survivors accumulate across runs
    # (each run's $rdir holds only its own slices), so an overwrite here would
    # drop the previous run's survivors.
    #
    # Collected from THIS SLICE's files only, then merged with the run's running
    # accumulator: re-reading every slice each iteration is O(slices^2) and, on a
    # long run, dominates the fold.
    local run_acc="$rdir/survivors.jsonl"
    cat "$rdir"/sl${slice}w*-screen-*.jsonl 2>/dev/null \
      | python3 -c '
import sys, json
seen = set()
for line in sys.stdin:
    try: r = json.loads(line)
    except ValueError: continue
    if not (r.get("survivor") or r.get("verdict") == "survivor"): continue
    key = (r.get("parent"), r.get("n"), r.get("k"), r.get("w"))
    if key in seen: continue
    seen.add(key)
    print(json.dumps(r))
' > "$rdir/slice-survivors.jsonl" || true
    # Merge {previous run accumulator, this slice} into the run accumulator.
    python3 - "$run_acc" "$rdir/slice-survivors.jsonl" <<'PY'
import json, sys, os
acc, new = sys.argv[1], sys.argv[2]
seen, rows = set(), []
for path in (acc, new):
    if not os.path.exists(path):
        continue
    for line in open(path):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        key = (r.get("parent"), r.get("n"), r.get("k"), r.get("w"))
        if key in seen:
            continue
        seen.add(key)
        rows.append(r)
tmp = acc + ".tmp"
with open(tmp, "w") as fh:
    for r in rows:
        fh.write(json.dumps(r) + "\n")
os.replace(tmp, acc)
PY
    # Merge the run accumulator into the durable aggregate (aggregate first, so
    # its order is preserved; the run adds only shapes it has not seen).
    python3 - "$surv" "$run_acc" <<'PY'
import json, sys, os
agg_path, run_path = sys.argv[1], sys.argv[2]
seen, rows = set(), []
for path in (agg_path, run_path):
    if not os.path.exists(path):
        continue
    for line in open(path):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        key = (r.get("parent"), r.get("n"), r.get("k"), r.get("w"))
        if key in seen:
            continue
        seen.add(key)
        rows.append(r)
tmp = agg_path + ".tmp"
with open(tmp, "w") as fh:
    for r in rows:
        fh.write(json.dumps(r) + "\n")
os.replace(tmp, agg_path)
PY
    local nsurv; nsurv="$(wc -l < "$surv" 2>/dev/null || echo 0)"
    echo "distinct survivor shapes so far: $nsurv"
    slice=$((slice + 1))
  done

  # Reclaim folded run directories. A run's screen files are fully folded into
  # the ledger by the time the loop exits (each slice folds before advancing), so
  # they are redundant; keeping every run would fill the disk on a continuous
  # whole-board campaign. Keep the most recent KEEP_RUNS (for inspection) and
  # the current one, plus any run that still holds a STOP marker. Set
  # KEEP_RUNS=-1 to keep all.
  if [ "${KEEP_RUNS}" -ge 0 ] 2>/dev/null; then
    local kept=0
    # Newest first (the run id sorts by time); skip the ones we keep.
    while IFS= read -r d; do
      [ -n "$d" ] || continue
      [ "$d" = "$rdir" ] && continue
      kept=$((kept + 1))
      [ "$kept" -le "$KEEP_RUNS" ] && continue
      rm -rf "$d" 2>/dev/null || true
    done < <(ls -1d "$STATE"/run-* 2>/dev/null | sort -r)
  fi

  echo "== survivors kept at $surv =="
  # Stage 2: re-measure every distinct survivor shape at the gate's own deep
  # depth (25000 + 120*n, read from verify/gate_changed). A breadth survivor is
  # a hypothesis; this is what turns it into a candidate or kills it.
  #
  # The re-measure output is per-shape keyed and MERGED into a durable file, so a
  # later run re-measuring the same shape replaces that shape's row instead of
  # appending a duplicate, and a previous run's stage-2 verdicts are never lost.
  local nsurv; nsurv="$(wc -l < "$surv" 2>/dev/null || echo 0)"
  if [ "$nsurv" -gt 0 ]; then
    echo "== stage 2: re-measure $nsurv survivor shapes at the gate's deep depth =="
    run "$HERE/remeasure.py" \
      --survivors "$surv" --board "$MAIN/codes" \
      --code-calculus "$CODE_CALCULUS" \
      --out "$rdir/remeasure.jsonl" \
      >>"$LOG" 2>&1 || echo "WARNING: stage-2 re-measure failed (see $LOG)"
    # Merge this run's re-measure into the durable aggregate (replace by shape).
    python3 - "$STATE/remeasure.jsonl" "$rdir/remeasure.jsonl" <<'PY'
import json, sys, os
agg_path, run_path = sys.argv[1], sys.argv[2]
def key(r):
    return (r.get("parent"), r.get("n"), r.get("k"), r.get("w"))
order, rows = [], {}
for path in (agg_path, run_path):
    if not os.path.exists(path):
        continue
    for line in open(path):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        k = key(r)
        if k not in rows:
            order.append(k)
        rows[k] = r  # later source (this run) wins
tmp = agg_path + ".tmp"
with open(tmp, "w") as fh:
    for k in order:
        fh.write(json.dumps(rows[k]) + "\n")
os.replace(tmp, agg_path)
PY
    if [ -f "$STATE/remeasure.jsonl" ]; then
      python3 - "$STATE/remeasure.jsonl" <<'PY'
import json, sys, collections
rows = [json.loads(l) for l in open(sys.argv[1]) if l.strip()]
c = collections.Counter(r["status"] for r in rows)
print("stage-2 verdicts (cumulative):", dict(c))
alive = [r for r in rows if r["status"] == "survivor"]
print("still alive at gate depth: %d / %d" % (len(alive), len(rows)))
PY
    fi
  fi
  run "$HERE/coverage_ledger.py" status --ledger "$LEDGER"
}

cmd_stop() {
  mkdir -p "$STATE"
  touch "$STOP_FILE"
  echo "stop requested: workers will stop after the current child and checkpoint."
  echo "if a worker is inside a slow enumerator it may take a while; to force it:"
  echo "  pkill -f run_draw.py"
}

cmd_status() {
  # A stopped region is not complete, so it is free; count both.
  run "$HERE/coverage_ledger.py" status --ledger "$LEDGER"
  python3 - "$LEDGER" <<'PY'
import json, sys
led = json.load(open(sys.argv[1]))
regs = led["regions"]
complete = sum(1 for r in regs.values() if r.get("complete", True))
partial = sum(1 for r in regs.values() if not r.get("complete", True))
print("regions complete: %d   partial/unrun: %d   total: %d"
      % (complete, partial, len(regs)))
PY
  if [ -f "$STOP_FILE" ]; then echo "STOP file present: next start clears it"; fi
}

case "${1:-}" in
  start) shift; cmd_start "$@" ;;
  stop) cmd_stop ;;
  status) cmd_status ;;
  *) echo "usage: sweep.sh {start [--minutes N]|stop|status}" >&2; exit 2 ;;
esac
