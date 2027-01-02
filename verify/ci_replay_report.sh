#!/usr/bin/env bash
# Keep one issue open while the weekly proof replay does not verify everything.
#
# A failed schedule turns nothing red that anyone looks at: the weekly run
# failed or was cancelled ten times in a row up to 21 December 2026 and nobody
# was told. proof-replay-report.yml runs this after each full run on main. It
# collects the coverage files of the recent runs (an artifact each, kept 90
# days), so the issue can say since when each certificate is waiting. The
# issue is found by its exact title among open issues, as in prose-sweep.yml.
#
# In: GH_TOKEN, REPO, RUN_ID, RUN_URL, CONCLUSION.
set -euo pipefail

export TITLE="The weekly proof replay did not verify every certificate"
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
mkdir "$work/coverage"

# A pull request from a fork's `main` also has head branch `main`, so the event
# is checked too: only these two events run main's own workflow and code.
runs=$(gh api "repos/$REPO/actions/workflows/proof-replay.yml/runs?branch=main&status=completed&per_page=100" \
  --jq '[.workflow_runs[] | select(.event == "schedule" or .event == "workflow_dispatch") | .id][:15][]')
for run in $RUN_ID $runs; do
  [ -e "$work/coverage/$run.json" ] && continue
  if gh run download "$run" --repo "$REPO" --name proof-replay-coverage --dir "$work/$run" 2>"$work/err"; then
    mv "$work/$run/coverage.json" "$work/coverage/$run.json"
  else
    echo "run $run has no coverage file: $(tail -1 "$work/err")"
  fi
done

python3 "$here/replay_coverage.py" report --coverage "$work/coverage" --run-id "$RUN_ID" \
  --run-url "$RUN_URL" --conclusion "$CONCLUSION" --out "$work/body.md"

number=$(gh issue list --repo "$REPO" --state open --limit 50 \
  --search "\"weekly proof replay\" in:title" --json number,title \
  --jq 'first(.[] | select(.title == env.TITLE)) | .number // empty')

if [ ! -s "$work/body.md" ]; then
  if [ -n "$number" ]; then
    gh issue close "$number" --repo "$REPO" --comment "Every side was verified again: $RUN_URL"
    echo "closed #$number"
  else
    echo "every side was verified and no issue is open"
  fi
elif [ -n "$number" ]; then
  gh issue edit "$number" --repo "$REPO" --body-file "$work/body.md"
  # An edit notifies nobody; a comment does.
  gh issue comment "$number" --repo "$REPO" --body "Still not complete, the lists above are updated: $RUN_URL"
  echo "updated #$number"
else
  gh issue create --repo "$REPO" --title "$TITLE" --body-file "$work/body.md"
fi
