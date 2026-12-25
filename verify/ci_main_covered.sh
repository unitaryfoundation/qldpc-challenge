#!/usr/bin/env bash
# The commit a push to main is checked against, for verify.yml's `detect` job
# (issues #14052, #17381): the head of the last successful `verify` run on
# main that is an ancestor of the checked-out commit.
#
#   GH_TOKEN=... REPO=owner/name BRANCH=main bash verify/ci_main_covered.sh
#
# Prints the commit id, or prints nothing and exits 1 when there is none to
# trust: the API did not answer in three tries, no run succeeded, or none of
# the last 50 successful runs is in this history. The caller then checks
# everything.
#
# Why a successful run and not the previous push. Most runs on main are
# replaced by a newer merge before they start, so the previous push has
# usually been checked by nobody. A successful run checked its own change
# since the successful run before it, so what lies after the last one is
# exactly what no run has covered. Only the run's overall conclusion counts:
# jobs can pass in a run that was cancelled or failed as a whole.
#
# Only `push` events are asked for. A pull request from a fork can have a head
# branch called main, and its runs are listed under that branch name; a push
# event in this repository is a push to this repository.
set -uo pipefail
: "${REPO:?}" "${BRANCH:?}"

url="repos/$REPO/actions/workflows/verify.yml/runs?event=push&branch=$BRANCH&status=success&per_page=50"
query='.workflow_runs[] | select(.event == "push" and .conclusion == "success") | .head_sha'
shas=""
for try in 1 2 3; do
  if shas=$(gh api "$url" --jq "$query"); then break; fi
  shas=""
  [ "$try" = 3 ] || sleep "${RETRY_SECONDS:-10}"
done

for sha in $shas; do
  [[ "$sha" =~ ^[0-9a-f]{40}$ ]] || continue
  if git merge-base --is-ancestor "$sha" HEAD 2>/dev/null; then
    echo "$sha"
    exit 0
  fi
done
echo "no successful verify run on $BRANCH found in this history" >&2
exit 1
