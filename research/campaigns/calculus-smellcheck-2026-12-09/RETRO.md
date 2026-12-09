# RETRO — calculus-smellcheck-2026-12-09

Reviewer: fresh-session

## What happened

Seven staged campaigns (issues #8885 and #8511) were screened at the smell-check stage against
code-calculus-dev `5fe5805` (v0.3.3-68-g5fe5805) on the board at challenge `377a8f6d827f` (== origin/main
then and now), 2026-12-09 13:49–16:08 UTC (review.json). Verdict: 6 go (A accelerated deep check,
B cell targeting, C two-term samples, D calculus bridge, E presentation search, F layout radius
transfer) + 1 blocked (G invariant planner, open as unitaryfoundation/code-calculus-dev#911).
0 candidates staged by design; ~0.96 CPU-hours of lane time (budget accounting problem below).
The hypothesis held: per-lane probes did separate tooling-layer blockers (lane G) from search-layer
negatives (lanes C, E).

## What went right

- Negative results state their assumptions correctly: lane C (one parent, same-d mode, no accelerated
  screen), lane E (budget 60 per entry, `budget-qualified-negative` with `truncated: true` in laneE.json),
  lane G (planner is the only soundness carrier). Nothing is overclaimed as a lower bound.
- The lane E failure was handled correctly: the raw `presentation_candidates` generator hung its 900 s cap
  at n=252 (O(n²) row-space recomputation); the rerun used the budget-qualified `search_presentations` API
  and the error is recorded in summary.json.
- Lane B's off-target funnel produced the campaign's most actionable search insight: all 514 off-target
  children were correctly rejected because the probe boxes demanded w≤9 while the parent (252-22-24) is a
  weight-10 code — target boxes must bracket the parents' weight class.

## Problems found

1. **Budget accounting is fiction.** campaign.json declares 2 cpu_hours; write_summary.py spends a flat
   `walltime_hours=0.05` per lane, and since the campaign declared only `cpu_hours`, the Ledger drops it
   (campaign.py `summary()` line 1513 only shows fields both spent *and* declared). Result: summary.json
   shows `consumed: {}`, `remaining: 2`, and `stopped_by: "cpu_hours 2 unspent"` — while the lane JSONs
   record ~0.96 CPU-hours of real machine time (A: 816.5 s; C: 250.5 s; E: 1465.2 s + ~900 s wasted on the
   first attempt; F: ~35 s). The ledger contradicts its own artifacts.
2. **Lane B and D have no machine-read output.** No laneB.json / laneD.json; both scripts only printed.
   Lane B's funnel numbers (1,210 enumerated / 696 k-zero / 514 off-target) exist only as hand-typed prose
   in write_summary.py's `VERDICTS` dict — untraceable. The script even probed `src.stats`, which does not
   exist (`NeighbourhoodSource` exposes `report()`), so its funnel print was guaranteed to be "(none)".
3. **Hand-typed verdicts drift.** verdicts.json claims "~19 min wall for the 392-qubit entry"; laneE.json
   records 723.0 s (12 min) for 392-8-33 and 742 s for the two 252-qubit entries. Same family of problem:
   verdicts re-type what the lane JSONs already hold.
4. **laneE.json is 50 MB** — `search_presentations` returns every candidate's full operation matrix and
   state (`"candidates": pres_results`), and the script dumped all 60 per entry verbatim. Committed
   campaign folders should stay diffable; this is 48 MB of zeros.
5. **laneE.log is truncated mid-sentence** (the script slices prints at `[:400]`), so even the human log
   lost the tail of each budget-qualified negative.
6. **Tooling the scripts had to work around (calculus, pinned 5fe5805):**
   - Lane F imported private API (`_state_to_matrices`, `_matrix_rowspace_basis`, `transform_matrices`)
     to hand-roll a 150-pair sampled column-automorphism scan — found none in 30 s; the full n² scan was
     punted to stage 1. No public enumerator exists.
   - Lane B had to loop `propose(20, rng=...)` twice to hit budget 40; budget is per-call, counters live
     under `report()`, and `set_targets` must be called separately — three idioms where one would do.
   - Lane C's parents were loaded with `use_gap=False`; the GAP path (dev #899) was never exercised in
     this campaign, so the "go" for GAP-dependent families rests on no evidence here.
   - Lane D: `board_hashes` dedup is dead weight — committed entries carry no `checks_sha256`, so the
     set was empty; the bridge loads a `checks_sha256` function it could use to compute these itself.
   - Lane D also confirmed `calculus_bridge.locate()`'s sibling preference silently picks the public
     `code-calculus` (v0.3.2) checkout when `CODE_CALCULUS_PATH` is unset (SIBLINGS order still
     `("code-calculus", "code-calculus-dev")` on today's tree; `version_note` only guards the 0.3 line,
     so a 0.3.2 sibling passes silently).
   - Lane G: `plan()` has per-child guards only (`min_child_lower`, `require_locality`, `max_radius`);
     no path-level invariant anywhere in `frontier_search` — blocked, correctly filed to dev #911.
7. **Snapshot caveat understated.** verdicts.json notes lanes "started from an earlier checkout"; the
   board view (4,073 entries) predates the recorded snapshot. Funnel counts are against a slightly
   different board than summary.json's snapshot certifies.

## Suggestions: qldpc-challenge

### Ledger.spend should accept measured lane seconds

- Evidence: `summary.json` shows `consumed: {}` and `stopped_by: "cpu_hours 2 unspent"` while the lane
  JSONs record ~0.96 CPU-hours (laneA.json 816.5 s, laneC.json 250.5 s, laneE.json 1465.2 s);
  `write_summary.py` spent a flat `walltime_hours=0.05`, a field the campaign never declared, so
  `campaign.py`'s `summary()` dropped it.
- Expected effect: a summary's consumed budget matches its own artifacts; no reviewer has to
  reconstruct spend from lane files.
- Done when: a campaign whose lane scripts emit seconds ends with `budget.consumed` equal to the
  measured spend, and the "2 unspent" contradiction cannot recur.
- Already tracked: searched this repository's open issues and `research/kit/campaign.py`; no existing
  issue or helper covers measured-spend bookkeeping.

### Every lane persists machine-read output

- Evidence: no `laneB.json`/`laneD.json`; lane B's funnel (1,210/696/514) exists only as hand-typed
  prose in `write_summary.py`, and `verdicts.json` re-typed lane E's 723 s as "~19 min".
- Expected effect: verdicts reference lane files instead of restating them; prose drift dies.
- Done when: each lane script under `research/campaigns/*/` writes its result JSON, and the summary's
  evidence strings quote file fields, not re-typed numbers.
- Already tracked: searched open issues for lane-output persistence; nothing tracked. The autoresearch
  manual's evidence rule (research/AUTORESEARCH.md) is the closest written statement.

### calculus_bridge should be loud about which checkout it loaded

- Evidence: `research/kit/calculus_bridge.py` resolved the public v0.3.2 sibling when
  `CODE_CALCULUS_PATH` was unset; only setting the env exposed the pinned dev tree, and a lane could
  have silently run against v0.3.2.
- Expected effect: no silent wrong-version load; the resolved `Location` and `git describe` land in
  every campaign output file.
- Done when: a `sibling`-source resolution without an explicit env var warns or refuses, and the
  resolved version is recorded in lane outputs by default.
- Already tracked: searched open issues for bridge/sibling resolution; not tracked. Issue #9016's
  action item 4 names wiring the bridge but not the resolution-loudness problem.

## Suggestions: code-calculus

### Compact mode for search_presentations

- Evidence: `machine/presentation_search.py` `search_presentations` returns every evaluated candidate's
  full operation matrix and result; the lane E script dumping 60 per entry produced a 50 MB
  `laneE.json` of mostly identity matrices.
- Expected effect: campaign folders stay diffable; callers trim or opt out of candidate payloads.
- Done when: a caller can request top-k (or no) candidate payloads and the default is compact.
- Already tracked: searched code-calculus-dev issues for presentation-search payload size; not tracked.

### Public budgeted column-automorphism enumerator

- Evidence: the lane F probe had to import `_state_to_matrices`, `_matrix_rowspace_basis` and
  `transform_matrices` (private) and hand-roll a truncated n² scan; `presentation_candidates`
  enumerates the whole family with no budget and hung a 900 s cap at n=252.
- Expected effect: the layout path search uses a public API with a deadline instead of private
  functions and sampled scans.
- Done when: a budgeted enumerator over single-column automorphisms is importable from `machine/`
  without underscore names.
- Already tracked: searched code-calculus-dev issues; the presentation family is specified in
  `spec/` but no issue covers a budgeted public enumerator.

### Target-box validation against the parent weight class

- Evidence: lane B's probe boxes demanded `w<=9` while the parent (`252-22-24`) is a weight-10 code, so
  all 514 non-k-zero children were off-target by construction;
  `machine/search_targets.py` accepted the boxes silently.
- Expected effect: a target box that excludes its own parents' weight class is flagged when
  `set_targets` is called.
- Done when: `TargetSet`/`set_targets` warns (or refuses) when no parent satisfies a target box.
- Already tracked: searched code-calculus-dev issues for target-box validation; not tracked.

## What the next campaigns should do differently

- **A (accelerated deep-check calibration):** 60k trials cost 355–461 s per entry, so the ~5,000 saved
  12-05 survivors are ~600 CPU-hours at full depth — the run must be tiered (cheap screen first, deep
  check only on near-miss slices), must write per-entry reports incrementally (an interrupted sweep must
  keep its completed entries), and must set `CODE_CALCULUS_PATH` explicitly (lane D's sibling trap).
- **B+C (cell-targeted frontier and two-term sweeps):** use frontier mode, not same-d (same-d kept
  nothing at this scale); bracket every box around its parents' weight class; round-robin parents with
  per-parent funnel counters persisted; screen in-target children with the accelerated deep check
  before anything else, wiring lane D's `stop_below=d_min` to skip dominated children pre-trials.
- **D (composition with bridge pruning):** measure screening savings of `stop_below` against a no-prune
  control, and record the resolved bridge version in every output file.
- **E (presentation budget raise):** filler only, expectation low; budget-qualified API only, never the
  raw generator; strip candidate matrices from any persisted output.
- **F (layout path search):** blocked in practice on a public multi-step radius recomputation plus
  automorphism enumerator — raise that as a dev-tree prerequisite before spending long-run budget.
- **G:** stays blocked; the empirical beam probe belongs to the #8885 maturity memo and cannot claim
  soundness.

Not a find-maker: this campaign staged no candidate and falsified nothing about the calculus; it priced
seven lanes. The board snapshot and calculus commit in summary.json/verdicts.json are the only provenance
anchors — keep recording them per run.
