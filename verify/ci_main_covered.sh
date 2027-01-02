#!/usr/bin/env bash
# The commit a push to main is checked against, for verify.yml's `detect` job
# (issues #14052, #17381): the head of the last successful `verify` run on
# main that is an ancestor of the checked-out commit.
#
#   GH_TOKEN=... REPO=owner/name BRANCH=main bash verify/ci_main_covered.sh
#
# Prints the commit id, or prints nothing and exits 1 when there is none to
# trust: the API did not answer in three tries, no run succeeded, or none of
# the last 50 successful runs of each kind is in this history. The caller then
# checks everything.
#
# Why a successful run and not the previous push. Most runs on main are
# replaced by a newer merge before they start, so the previous push has
# usually been checked by nobody. A successful run on a push checked its own
# change since the successful run before it, so what lies after the last one is
# exactly what no run has covered. Only the run's overall conclusion counts:
# jobs can pass in a run that was cancelled or failed as a whole.
#
# Three kinds of run count, each on `main` in this repository:
#   push               checked everything since the commit covered before it.
#   schedule           took no base to diff against and checked everything from
#   workflow_dispatch  scratch, so it covers its commit whatever came before.
# The last two are the way out when more circuit.ler claims have changed than a
# push can measure in its time limit. Each later push would start from the same
# covered commit with more to measure, and none could succeed again. A full run
# that succeeds moves the covered commit. This holds only while no input or
# condition lets such a run check less (verify/test_main_coverage.py).
#
# The branch and the repository are compared here and not left to the URL. A
# pull request from a fork can have a head branch called main, and its runs are
# listed under that name; pull_request is not one of the three events. A
# dispatch on another branch ran that branch's copy of the workflow, which may
# check less, and it does not count even if its commit was merged since.
#
# One query per event, so that fork pull requests cannot fill the page. All
# three have to answer: an old commit from one of them is no substitute for a
# newer one that another could not name.
set -uo pipefail
: "${REPO:?}" "${BRANCH:?}"
export REPO BRANCH

runs() {
  local event
  for event in push schedule workflow_dispatch; do
    gh api "repos/$REPO/actions/workflows/verify.yml/runs?event=$event&branch=$BRANCH&status=success&per_page=50" \
      --jq ".workflow_runs[] | select(.event == \"$event\" and .conclusion == \"success\" and .head_branch == env.BRANCH and .head_repository.full_name == env.REPO) | \"\(.created_at) \(.head_sha)\"" || return 1
  done
}

found=""
for try in 1 2 3; do
  if found=$(runs); then break; fi
  found=""
  [ "$try" = 3 ] || sleep "${RETRY_SECONDS:-10}"
done

# Newest first over the three events: the times are ISO 8601 in UTC.
shas=$(sort -r <<<"$found" | cut -d' ' -f2)
for sha in $shas; do
  [[ "$sha" =~ ^[0-9a-f]{40}$ ]] || continue
  if git merge-base --is-ancestor "$sha" HEAD 2>/dev/null; then
    echo "$sha"
    exit 0
  fi
done
echo "no successful verify run on $BRANCH found in this history" >&2
exit 1
