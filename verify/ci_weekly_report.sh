#!/usr/bin/env bash
# Keep one issue open while the weekly full run of verify.yml does not succeed.
#
# A scheduled run that fails or is cancelled turns nothing red that anyone
# looks at: seven in a row were cancelled from 9 November to 21 December 2026
# and nobody was told. This is the last job of that run. If any job it waits
# for ended other than in success it opens the issue, or updates it and adds a
# comment, because an edit alone notifies nobody. A clean run closes it. The
# issue is found by its exact title among open issues, as in prose-sweep.yml,
# so renaming it starts a new one.
#
# In: GH_TOKEN, REPO, RUN_URL, SHA, and NEEDS, the job's `needs` context as JSON.
set -euo pipefail

export TITLE="The weekly full verify run on main did not succeed"
# Three tries, as in ci_main_covered.sh: one API error must not turn a clean run
# red or leave a failing one unreported. After that it fails, since opening an
# issue without the answer could open a second one.
for try in 1 2 3; do
  if number=$(gh issue list --repo "$REPO" --state open --limit 50 \
    --search "\"weekly full verify run\" in:title" --json number,title \
    --jq 'first(.[] | select(.title == env.TITLE)) | .number // empty'); then break; fi
  if [ "$try" = 3 ]; then
    echo "::error title=The weekly run was not reported::gh issue list failed three times"
    exit 1
  fi
  sleep "${RETRY_SECONDS:-10}"
done

# Anything but success counts, `skipped` too: every job named in `needs` has
# to run on the schedule. An empty context is a failure, not a clean run.
bad=$(jq -r 'if length == 0 then "- no job results were passed" else to_entries[] | select(.value.result != "success") | "- `\(.key)`: \(.value.result)" end' <<<"$NEEDS")

if [ -z "$bad" ]; then
  if [ -n "$number" ]; then
    gh issue close "$number" --repo "$REPO" --comment "The weekly run succeeded at $SHA: $RUN_URL"
    echo "closed #$number"
  else
    echo "the weekly run succeeded and no issue is open"
  fi
  exit 0
fi

last=$(gh api "repos/$REPO/actions/workflows/verify.yml/runs?event=schedule&status=success&per_page=1" \
  --jq '.workflow_runs[0] | select(.) | "\(.created_at[0:10]), \(.html_url)"') || last=""
body=$(mktemp)
{
  echo "The Monday run of \`verify.yml\` re-checks the whole board from scratch: every entry's structure and circuit, every \`circuit.ler\` claim, and the full test suite. Pull requests and merges check only what they change and rely on it for the rest."
  echo
  echo "The latest run did not succeed: $RUN_URL (commit $SHA)"
  echo
  echo "$bad"
  echo
  echo "Last weekly run that succeeded: ${last:-unknown}"
  echo
  echo "A \`failure\` can be a wrong entry or a broken check. A \`cancelled\` job usually ran into its time limit. After a fix, a manual dispatch of \`verify\` on \`main\` runs the same checks. This issue is updated every Monday and closed by the next weekly run that succeeds."
} > "$body"
if [ -n "$number" ]; then
  gh issue edit "$number" --repo "$REPO" --body-file "$body"
  gh issue comment "$number" --repo "$REPO" --body "Still not succeeding: $RUN_URL"$'\n\n'"$bad"
  echo "updated #$number"
else
  gh issue create --repo "$REPO" --title "$TITLE" --body-file "$body"
fi
