Reviewer: fresh-session

Campaign reviewed: `frontier-pilot-2026-12-10`, run in the sparse worktree
`/home/mathys/github/qldpc-worktrees/deepverify-calib` at 841b7d118 (untracked
campaign folder), code-calculus pinned at 5fe5805. Evidence base: the worktree
campaign folder (campaign.json, summary.json, verdicts.json, lane-*.json,
store-check-*.json, closeout.log, gate.log, staging.log, pilot logs,
candidates-*.jsonl, progress-full.jsonl, drive_full.py, drive_greedy.py,
close_out.py, stage_holds.py, run_*.sh), the main-repo mirror, the staged
documents under `research/candidates/20261210-173956-nipogi-3448411/`, the
merged PRs, and both repos' git history. Logs and result files were treated as
data. Per the review limits, `verify/validate_candidate.py` decides what counts
as a find; nothing below re-judges the gate's verdicts.

## What happened

The campaign was preregistered as a *cell-targeted multi-step* search: BB/GB
parents, weight-matched target boxes, multi-step lineage (`adopt_finds`), the
accelerated deep check (2.1M trials) as the end-stage screen, 8 CPU-h / 8
wall-h, success bar "one distinct board-advancing candidate per 10 CPU-h"
(campaign.json `direction`).

What actually ran, in order:

1. **Arm 0** (392-10-36 reproduction, issue #8511): the accelerated deep check
   refuted the v0.3.3 held find — claimed d=36, measured d=33, witness kept
   (`arm0-392-10-36.json`, 558 s, seed 20261210). `codes/392-10-36.json` is no
   longer on the board; `392-10-33` is. This is the run's cleanest negative
   result: a gate-passing, "submittable" single-seed hold was false.
2. **Pilot arms died or were killed**: the scaled-confirmation arm
   (`--confirm scaled`, 8k-20k trials) produced `candidates-deepconfirm.jsonl`
   with 27 records (25 "refuted on confirmation", 2 "occupied"); the flat arm
   (`--confirm flat`, 2,000 trials) was **Terminated** after evaluating exactly
   one candidate (`candidates-flat.jsonl` has 1 line; pilot.log line 11). The
   "default-sources" smoke run (`report-default-sources.json`) showed the
   target boxes refusing essentially every compositional child as off-target
   (off_target counts: L-HGP 48/48, L-LIFTED 48/48, L-BALANCED 48/48, E-GLUE
   48/48, L-TILE 48/48, L-GROUP-ALGEBRA 15, L-PAIR-PARTITION 46, A-PUSHOUT 19,
   L-TANNER 46; 2 evaluated total).
3. **The pivot**: target boxes dropped (board domination over the full board
   became the objective) and confirmation dropped to the 60-trial RIS probe
   class with the deep check deferred, and the search widened to all 27
   sources (`drive_full.py`). This is a different run from the one
   campaign.json describes; the structured fields were never amended.
4. **Full search**: 6,986 candidates evaluated (store: 2,797 dominated, 2,752
   superseded, 1,213 below min distance, 177 promising = 175 distinct points,
   45 occupied, 2 refuted on confirmation), by source led by A-PULLBACK (62
   promising), unary (21), L-GROUP-ALGEBRA (18), L-BALANCED (16), factor (13),
   L-BOOTSTRAP (8). neighbourhood contributed 7 promising (of 53 records).
   Zero store records exist for neighbourhood-same-d, L-CLIFFORD-IMAGE,
   L-BRUHAT, L-MAPPING-CONE, PP-SCALE and L-GROUP-ALGEBRA/lift.
5. **Close-out**: 30 board-advancing survivors (domination computed against
   the worktree board); stepped protocol; 5 claims cut in close-out (183-20-17,
   185-20-18, 208-6-23, 210-2-25, 210-4-25 — refuted by seed 1); 6 survivors
   staged with no deep check under the mid-run "no deep check below d<30"
   directive; 25 staged, all gate-passed, 22 board-advancing; 3 gate-ladder
   corrections (208-4-25, 208-4-26, 209-4-26 — submittable:false, claim cut by
   the gate ladder to d=24); 182-20-17 (→16), 215-8-22 (→21) and 210-4-26
   dominated at the gate (verdicts name 178-22-16, 192-8-21 et al, 210-4-24).
6. **Filing**: 15 PRs opened one-per-code (14 MERGED + 1 open, [[192,4,20]],
   PR #10026); 59-43-3 within-batch dominated by 59-44-3; the two hash-keyed
   variants of 112-72-2 and 134-90-2 collapsed to one PR each. Attribution
   verified: the committed `codes/208-4-24.json` carries
   `provenance.model: "GLM-5.3-Flash"`, and the committed notes carry
   "Model: GLM-5.3-Flash (matches provenance.model). Harness: opencode."

Reconstructed funnel: 6,986 evaluated → 175 promising points → 30
board-advancing survivors → 5 cut → 25 staged → 22 gate-BA → 15 PRs → 14
merged + 1 open.

**The probe-class conclusion needs qualification.** "The probe-class
confirmation restored the funnel" is supported as a yield claim (30 survivors
from 175 promising points; 22 reached the board; 14 merged) but with three
caveats the summary does not state: (a) every board-relative judgment
(survivor selection, close-out peer audits, the gate's `board_advancing`
verdicts) was computed against the *worktree's* board, which is the codes/
content of 4860a659f — 419 codes/ files behind origin/main 7a82ef8fe, the
snapshot the summary and the filed notes claim (`git diff --name-only
4860a659f..7a82ef8fe -- codes/` = 419); filing-time frontier sections were
recomputed by `qldpc submit` against the real current board, so the merged
entries themselves are checked, but "30 board-advancing survivors against the
board at 7a82ef8fe" is not what happened; (b) the run's parents were the
strong BB/GB entries of the stale snapshot, so the "one-term moves land at
d=26 exactly around these parents" finding is about those parents; (c) the
probe class passes claims the later stages kill — 8 of 30 probe-class
survivors were cut or corrected (5 in close-out, 3 at the gate ladder), and
all 6 no-deep-check claims were wrong by 1-2.

## What went right

- Arm 0 did exactly what issue #8511 asked: an independent reproduction
  refuted a held find before it became a family lead, with the witness kept.
- The witness discipline held end to end: every staged document carries
  validated witness supports with provenance (tool, seeds, samples), and
  refuted claims kept their witnesses (arm0, the 5 cut claims).
- The candidate store makes the whole funnel re-derivable from one file
  (6,986 records, statuses, lineage, provenance); I re-derived every headline
  number from it except the run's own per-source diagnostics.
- The dedup-and-keying fix worked: 25 distinct documents staged, two
  same-slug variants each got a unique checks-hash name, one PR per code.
- Three constructor samplers with no prior in-stack results produced merged
  board entries (L-BOOTSTRAP ×3, L-BALANCED ×1), and A-QUOTIENT's unknown
  yield is now measured (7 store records).
- The submission flow's evidence survives review: PR bodies quote the
  matched-depth peer audits with depth and seeds, and the notes name dead
  ends (the cuts, the refuted held find) instead of hiding them.

## Problems found

1. **The campaign record describes a different run.** campaign.json's
   structured `direction` (cell, bar 392-10-33, families BB/GB, hypothesis,
   budget) still describes the abandoned plan; only the free-text `notes`
   field records the pivots. summary.json `status: "completed"` sits beside
   `stopped_by: {"detail": "still running", "type": null}`; review.json
   `ended: null`; verdicts.json is a one-line stub. The preregistered
   hypothesis (multi-step lineage) is never answered in the summary — the
   lane data actually answers it (11 of 34 close-out records are 2-4 step
   chains; the 3-step unary chains behind 59-44-3, 60-45-3 and 60-44-4 merged)
   — but a reader of summary.json would not know the hypothesis fired.
2. **Budget accounting is partial and the cited artifacts don't exist.**
   `budget.consumed` (1.955 CPU-h) counts close-out deep-check and peer-audit
   time only; the notes claim the deep-confirm arm cost 2.3 CPU-h and the
   filed notes say the search took "about 5 CPU-hours" — a number no artifact
   supports (drive_full.py's SECONDS default is a 18,000 s *cap*, not a
   measurement). The report says the search phase's wall time "is in
   progress-full.jsonl and batch.log": progress-full.jsonl is 392 records of
   `{"sources": {}}` (see code-calculus suggestion 1), and batch.log — like
   filing.log, audits.log, write_notes.py, file_prs.sh and peer_audits.sh
   listed in the close-out hand-off — exists nowhere in either campaign
   folder. `report-full.json` and the "full-report-summary" lane record that
   drive_full.py writes are also missing, which is where the per-source
   diagnostics (the stated purpose of running the empty sources) went.
   Several report numbers are wrong or unverifiable: "4 matched-depth peer
   audits credible" (the lane records hold 5, all credible, of 10 owed),
   "20 submitted" (15 PRs were filed), "5 within-batch dominated" (59-43-3
   plus the two duplicate variants is 3), "all landing at exactly d=26" for
   the deep-confirm arm (13 of 27 records claim d=26), and the 0/21 count is
   attributed to the *flat* confirmation in summary.json's negative_results
   but to the *scaled* arm in campaign.json's notes — the artifacts support
   neither exactly (27 records, 25 refuted; the flat arm has 1 record).
   Negative result 2 claims "two accelerated seeds (d 34 then 33)" for the
   392-10-36 refutation; only one seed's record exists.
3. **The "no deep check below d<30" directive produced zero correct claims
   and skipped owed peer audits.** All 6 no-deep-check claims were cut by the
   gate ladder (claimed 17/25/26/26/26/22 → staged 16/24/24/24/24/21), the
   exact failure mode the calibrated deep check (168-350 s per code) exists to
   catch in close-out. close_out.py's no-deep-check branch `continue`s before
   the peer-audit block, so 5 of the 10 "peer audits owed" (208-4-25, 208-4-26,
   209-4-26, 210-4-26, 215-8-22) were never run; stage_holds.py ranks
   no-deep-check records as evidence rank 1 and stages them anyway. The gate
   ladder caught the distance errors, but that re-derives at gate time what
   close-out could have settled, and the d-only-gain peer audits the repo's
   own rules require were silently skipped. The directive is recorded only as
   "per directive" with no owner, time, or rationale.
4. **Silent deaths and lost output.** The recorded three search deaths
   (unbound log variable, checkpoint signature mismatch after a source-set
   change, the neighbourhood factory's full-frontier rebuild — 23 min with
   zero evaluations before instrumentation) and the close-out resume bug
   (records keyed by (n,k,d), failed peer audits re-run) are in
   summary.errors, good — but the fixes all live in throwaway drivers
   (drive_full.py's hand-rolled round loop, close_out.py's checks-hash
   keying), not in the kit, so the next campaign re-implements them.
   `set -u` run_gate.sh pipes each gate through `tail -2`, so gate.log holds
   no verdicts; the verdicts survive only as `.verdict.json` beside each
   staged document (all 25, verified).

## Suggestions: qldpc-challenge

### Pin the board snapshot a campaign ran against, and assert it in the notes

- Evidence: the run loaded `codes/` from the worktree at 841b7d118, whose
  codes/ content equals 4860a659f; `git diff --name-only 4860a659f..7a82ef8fe
  -- codes/` = 419 changed entries; yet summary.json's report and the filed
  notes (e.g. notes/208-4-24.md "seeded its beam from the board snapshot
  7a82ef8fe") claim the origin/main snapshot. Survivor selection (close_out.py
  `board_view`), the matched-depth peer audits, and the gate's
  `board_advancing` verdicts all read the worktree board.
- Expected effect: every board-relative claim a campaign files (survivor
  counts, novelty, peer audits) is bound to the snapshot it was computed
  against, and reviewers can re-derive the funnel from that snapshot.
- Done when: the campaign tooling records a codes/ digest at run start, and
  `./qldpc submit` (or check_prose.py's campaign sweep) refuses a note whose
  stated board snapshot does not match the digest recorded for its campaign.
- Already tracked: searched all 31 open issues for snapshot/board/stale/
  provenance — none; #9072 (board-summary index) is about query speed, not
  provenance. None.

### Make campaign close-outs verify their own artifacts, budget and funnel counts

- Evidence: summary.json cites progress-full.jsonl and batch.log for the
  search phase's wall time — batch.log does not exist and progress-full.jsonl
  is 392 empty records; budget.consumed (1.955 CPU-h) excludes the search
  phase; `status: "completed"` beside `stopped_by "still running"`;
  campaign.json still `status: "draft"` with the abandoned hypothesis and bar;
  review.json `ended: null`; "20 submitted" vs 15 PRs; "4 peer audits
  credible" vs 5 done / 10 owed; the 0/21 count attributed to two different
  arms by campaign.json and summary.json; report-full.json and the
  full-report-summary lane record that drive_full.py writes are missing, so
  the per-source diagnostics (the run's stated assessment deliverable) are
  lost.
- Expected effect: the preregistered metric ("board-advancing candidates per
  10 CPU-h") becomes evaluable, and a campaign summary can be trusted without
  re-deriving every number from the raw store.
- Done when: a close-out validator (the campaign-folder analogue of
  check_prose.py) refuses a summary.json whose cited artifacts are missing,
  whose funnel numbers do not reconcile with the store/PR record, or whose
  status/stopped_by/budget disagree, and campaign.json's direction is amended
  at each recorded pivot.
- Already tracked: searched all open issues for close-out/summary/budget/
  progress/artifact checks — none (#8614 is CI sweep budgets, #9073 is docs
  compaction, #8885 is the campaign umbrella). None.

### Retire the "no deep check below d<30" staging directive; close-out must deep-check or refuse to stage

- Evidence: 6 survivors staged with `engine: "none"` (staging.log lines
  15/21-25); all 6 cut by the gate ladder (claimed 17/25/26/26/26/22 → staged
  16/24/24/24/24/21; 3 marked submittable:false); the calibrated deep check
  costs 168-350 s per code (campaign feasibility note); close_out.py's
  no-deep-check branch skips the matched-depth peer-audit block, leaving 5 of
  the 10 owed peer audits unrun while closeout.log prints the owed list;
  stage_holds.py stages rank-1 no-deep-check records.
- Expected effect: claims reach the gate at their calibrated distance, so the
  gate ladder's re-staging loop (and 3 of the run's refusals) disappear, and
  every d-only gain carries the peer audit AGENTS.md requires.
- Done when: close_out.py runs the deep check on every point it stages (or
  records a named, owned directive with the refusal to), and the peer-audit
  fill-in is verified present for every owed point before stage_holds.py runs.
- Already tracked: searched open issues for peer audit / deep check /
  directive — none. None.

## Suggestions: code-calculus

### FrontierSearch.step should return a progress-usable record

- Evidence: `step()` returns `{"source", "proposed", "promising"}` at both
  5fe5805 and 77f6e12 (machine/frontier_search.py:593-597); the campaign
  driver filtered for "round"/"sources"/"elapsed_seconds" and logged 392 empty
  records (progress-full.jsonl), so the slow-source stall the instrumentation
  was written to catch (drive_full.py: "23 min passed with zero evaluations
  before this was instrumented") remains invisible and the run's wall time
  went unrecorded.
- Expected effect: any driver logs usable per-round progress (round number,
  chosen source, elapsed, per-source tallies) without guessing the record
  shape; budget accounting for searches becomes possible.
- Done when: a campaign's progress jsonl contains non-empty records with
  elapsed seconds and the chosen source, produced with no driver-side key
  assumptions.
- Already tracked: searched the 12 open issues — all are decidability/Lean
  items; None.

### Make two-seed deep confirmation one call in the stack, not a per-campaign loop

- Evidence: multi-seed support landed (#922, closing #921), but close_out.py
  still hand-rolls `SEEDS = [20261210, 20261211]` with a second verifier
  instance per hold, and arm0's reproduction ran a single seed while the
  summary's negative result claims "two accelerated seeds (d 34 then 33)" —
  the d=34 record exists nowhere. The [[392,10,36]] refutation (claimed 36 →
  33, arm0-392-10-36.json) is exactly the case the feature covers, and the
  summary's own revisit_if names it: "two-seed confirmation is the standard".
- Expected effect: every hold gets the two-seed discipline by default with
  both seeds' witnesses attached (the #921 feature), removing the hand-rolled
  loops where seed counts get lost.
- Done when: a driver passes a seed list once and the returned record carries
  each seed's d and witnesses; no campaign script re-implements the loop.
- Already tracked: #921/#922 merged; the default-on follow-up is not tracked.
  Searched open issues — None.

### Persist a finished search's per-source report and diagnostics as a durable artifact

- Evidence: drive_full.py writes report-full.json and a full-report-summary
  lane record; neither file exists in the campaign folder. The stated purpose
  of running the empty sources was that "their diagnostics() record why they
  produce nothing now, which is the assessment the empties were missing"
  (constructor_assessment.json) — that assessment is lost with the file. The
  store confirms the empties (zero records for neighbourhood-same-d,
  L-CLIFFORD-IMAGE, L-BRUHAT, L-MAPPING-CONE, PP-SCALE, L-GROUP-ALGEBRA/lift)
  but not the reasons; only summary.json's one-line negative result for
  L-MAPPING-CONE and PP-SCALE (the #902 pin) survives.
- Expected effect: each campaign's source assessment (proposed, evaluated,
  promising, refuted, per-source seconds, diagnostics) is on disk, diffable
  across campaigns, and the next constructor_assessment starts from it.
- Done when: `FrontierSearch.report()` (or the store's close hook) writes the
  per-source report to the campaign folder as part of the run, and the
  close-out checklist verifies it exists.
- Already tracked: searched open issues — None.
