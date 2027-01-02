#!/usr/bin/env bash
# What a pull request changed, for verify.yml's `detect changed code
# submissions` step (issue #9074 moved it here from an inline `run:` block).
#
#   bash verify/ci_detect_changes.sh origin/<base-branch>
#
# Run from the root of the submitted tree. Reads DATA_SURFACE, GATE_GOLDENS,
# LER_STACK and CLOSURE from the environment (verify.yml's env blocks) and
# appends codes_changed, data_only, slug_tests, ler_stack_changed and
# closure_changed to $GITHUB_OUTPUT, and the slug-selected tests to
# $GITHUB_STEP_SUMMARY. verify/test_data_surface.py runs it against small
# git repositories.
#
# `set -e` without pipefail is what GitHub gives a `run:` step that names no
# shell, which is how this script ran inline; the fail-closed reading of a
# diff that cannot be computed below depends on it.
set -e
: "${DATA_SURFACE:?DATA_SURFACE is not set}" "${GATE_GOLDENS:?GATE_GOLDENS is not set}"
: "${LER_STACK:?LER_STACK is not set}" "${CLOSURE:?CLOSURE is not set}"
: "${GITHUB_OUTPUT:?GITHUB_OUTPUT is not set}" "${GITHUB_STEP_SUMMARY:?GITHUB_STEP_SUMMARY is not set}"
base=${1:?usage: ci_detect_changes.sh <base ref, e.g. origin/main>}
# circuits/<slug>/ is part of an entry's claim surface (PR #1012): the
# authorship check and the gate map it back to codes/<slug>.json, so a
# circuits-only PR must take the same trusted path as a codes PR.
#
# D is in the filter (issue #2638). Removing an entry is a change to
# the board, and leaving deletions out meant a PR that tightened a
# rule in verify/ and deleted the entries the new rule would reject
# read as a non-code PR: the scope check in verify.yml never ran, and
# verify_all ran from the PR's own tree rather than the trusted one.
if git diff --quiet --diff-filter=AMD "$base"...HEAD -- codes circuits; then
  codes_changed=false
else
  codes_changed=true
fi
# A PR whose every changed file lives in the submission surface
# (DATA_SURFACE in verify.yml's env) cannot have touched the stack
# the self-tests exercise: it changed no test, no module a test
# imports, no workflow and no pin. So the `self-tests` job skips the
# suite for it (it makes this same diff for itself), and two
# narrower steps run here in its place: the tests marked `board`,
# which read the committed data as a whole, and the tests that name
# an entry it changed (issue #2940), computed below. Anything else
# changed -> the whole suite runs, in the `self-tests` shards.
#
# The rule used to list codes/, circuits/, notes/ and fieldnotes/
# and to require a codes/ or circuits/ change, which was two entries
# short of what the scope check lets a submission carry. So a PR
# that added a certificate, beside its entry or alone, ran every
# self-test: about an hour of CI per PR, for a suite in which a
# few tests open anything under certs/. The certificate checker is
# not among the things skipped. It is its own step in verify.yml and runs
# on every event.
#
# A diff that cannot be computed exits non-zero, which the first
# test reads as a data change and the second as a change outside
# the data, so the suite runs (fail closed). $DATA_SURFACE and
# $outside are unquoted so that they split into one pathspec per
# entry.
outside=""
for d in $DATA_SURFACE; do outside="$outside :(exclude)$d"; done
if ! git diff --quiet "$base"...HEAD -- $DATA_SURFACE && git diff --quiet "$base"...HEAD -- $outside; then
  data_only=true
else
  data_only=false
fi
# Skipping the suite for such a PR is right about the stack, but a
# self-test can name an entry by slug, and issue #2940 is what that
# cost: #2901 tightened codes/646-162-26.json while
# research/test_annihilator.py still asserted the old side value,
# and because every changed file was under codes/ the step that
# would have caught it never ran -- the breakage landed on main and
# surfaced only with the next PR that touched a test. The slug is
# right there in the test source, so ask the suite which files
# mention an entry this PR changed and run exactly those: a grep
# over four directories, no board load, and it would have caught
# #2901 on #2901 itself. Only the slugs come from the PR's diff;
# the files it can name are this tree's own tests, filtered to
# that shape below before anything reaches pytest.
#
# A certificate and a repro manifest are named for their entry too
# (certs/<slug>.json, certs/heuristic/<slug>.json, repro/<slug>.json),
# and a test can pin what one of them says, so their slugs are read
# the same way.
#
# The shape filter used to admit only a test directly under one of
# the four directories. research/ has since grown subdirectories
# (audits/, certs/, cost/, local2d/, provenance/) that hold 17 test
# files, most of which name entries, and every one of them was
# dropped here without a word. A path may now pass through
# directories on the way to its test_*.py.
#
# A test can also pin an entry without naming it. The validation
# gate (verify/validation_gate.py) keeps a golden verdict for each
# of its published reproductions under $GATE_GOLDENS, named for the
# entry, and verify/test_validation_gate.py fails when
# codes/<slug>.json no longer reproduces it. The
# slugs are in the gate module and in the fixture names, never in
# the test's source, so the grep cannot see them: #5929 changed the
# circuit tier of codes/160-36-6.json, passed here, and the gate
# test then failed on every pull request that ran the suite until
# #6241 re-recorded the golden. A changed entry that has a golden
# therefore selects the gate's test file as well.
slug_tests=""
slugs=$(git diff --name-status --diff-filter=AMDRT "$base"...HEAD -- codes circuits certs repro \
          | cut -f2- | tr '\t' '\n' \
          | sed -n -e 's|^codes/\(.*\)\.json$|\1|p' \
                   -e 's|^circuits/\([^/]*\)/.*|\1|p' \
                   -e 's|^certs/\(.*/\)\{0,1\}\([^/]*\)\.json$|\2|p' \
                   -e 's|^repro/\([^/]*\)\.json$|\1|p' | sort -u)
for slug in $slugs; do
  # Both spellings of one entry: the slug the file is named for,
  # and the [[n,k,d]] form a test may cite instead. -F keeps a
  # slug that looks like a pattern (and one that starts with a
  # dash) from meaning anything to grep. -w asks for the whole
  # slug: without it 84-12-8 was found inside "codes/684-12-81.json"
  # and a circuit update for the one ran a test that names only
  # the other (issue #9354). A letter, digit or underscore on
  # either side is what -w refuses, so 84-12-8 is still found
  # inside 84-12-8-b, which errs toward running a test.
  slug_tests="$slug_tests $(grep -rlFw --include='test_*.py' \
                -e "$slug" -e "${slug//-/,}" \
                research verify site cli || true)"
  if [ -f "$GATE_GOLDENS/$slug.json" ]; then
    slug_tests="$slug_tests verify/test_validation_gate.py"
  fi
done
slug_tests=$(printf '%s\n' $slug_tests \
               | grep -E '^(research|verify|site|cli)/([A-Za-z0-9_]+/)*test_[A-Za-z0-9_.]+\.py$' \
               | sort -u | tr '\n' ' ' | sed 's/ *$//' || true)
if [ -n "$slug_tests" ]; then
  echo "self-tests naming an entry this PR changed: $slug_tests" | tee -a "$GITHUB_STEP_SUMMARY"
fi
# A circuit.ler claim nothing in the PR touched can only go stale
# through the stack that measures it: the measured-rate tier, the
# decoder, the pinned dependencies (a stim bump in uv.lock) or the
# accelerator build, which is the LER_STACK list in verify.yml's env.
# A PR that leaves all of those alone gets the --ler-base run; a PR
# that touches any of them re-measures a sample of the claims
# before it merges, and the weekly runs re-measure them all (the
# sweep in verify.yml that passes --ler-sample has the argument). Everything else
# under verify/ (the structural verifier, the circuit tier, the
# gate, the policy checkers, tests, fixtures, the integrity
# manifest) runs on every entry in the --ler-base pass as well and
# cannot change a measured rate, so it is left out. The list used
# to be all of verify/ minus tests, checkers, and fixtures: a
# prose-checker edit scheduled the full re-measure on PR #3418, and
# once those were excluded a schema-check edit did on #4653 and
# #4682, which with about an hour of self-tests runs past this
# job's 130-minute timeout. A diff that cannot be computed exits
# non-zero and so counts as changed (fail closed). $LER_STACK is
# unquoted so that it splits into one pathspec per entry.
if git diff --quiet "$base"...HEAD -- $LER_STACK; then
  ler_stack_changed=false
else
  ler_stack_changed=true
fi
# A pull request that changes the validator closure ($CLOSURE in
# verify.yml's env) has the whole board re-verified under its
# verifier by the compat-sweep job, which makes the same diff for
# itself; here the answer only keeps the inline sweep in verify.yml from
# paying that pass a second time (issue #5578, change E). A diff
# that cannot be computed counts as a change (fail closed).
if git diff --quiet "$base"...HEAD -- $CLOSURE; then
  closure_changed=false
else
  closure_changed=true
fi
echo "codes_changed=$codes_changed" >> "$GITHUB_OUTPUT"
echo "data_only=$data_only" >> "$GITHUB_OUTPUT"
echo "slug_tests=$slug_tests" >> "$GITHUB_OUTPUT"
echo "ler_stack_changed=$ler_stack_changed" >> "$GITHUB_OUTPUT"
echo "closure_changed=$closure_changed" >> "$GITHUB_OUTPUT"
