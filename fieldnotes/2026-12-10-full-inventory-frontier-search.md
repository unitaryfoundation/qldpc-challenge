---
title: "Full-inventory code-calculus search, 2026-12-10: 17 mutually non-dominating board advances from every source the stack has"
date: 2026-12-10
author: "@mathysrennela"
topics: [campaign, code-calculus, frontier-search, unary, compositional, constructor-samplers, deep-verify]
---

Record of one search campaign against the board at upstream/main (7a82ef8fe), run with the
code-calculus development tree at 5fe5805 (v0.3.3-68-g5fe5805, the tree that carries the
frontier-search stack, the accelerated deep-check engine of its #906, and the disconnected-child
refusals of #902/#904). Model: GLM-5.3-Flash; harness: opencode. Every distance below is a
witness-backed upper bound unless a gate verdict says otherwise, and the numbers are those at
the time of writing.

## Configuration (what made this run differ from the 2026-12-05 and v0.3.3 campaigns)

Three settings, each fixed after a measured failure earlier in the same session:

- **Confirmation at the low-count RIS probe class** (`information_set_trials=60`), the
  configuration of the 2026-12-05 greedy campaign. Confirmations at 2,000 trials (0 of 21
  candidates survived) and at 8,000-20,000 trials (0 of 1,567 two-term neighbours survived)
  starve chain formation completely on this board's parents; the probe class restores the
  funnel to about 390 evaluated candidates per hour.
- **No target boxes.** Every box weighting tried refused all compositional children as
  off-target (48 of 48 for pullback/pushout/glue at one weighting); the board-domination rule
  over the full board is the objective, as in the 2026-12-05 campaign.
- **One UCB-allocated search over 27 sources**: the greedy unary families (nine planner
  families, not the three of 12-05), both board-neighbourhood modes with two-term samples and
  adopted finds, FactorSource and the three pair constructions over a 60-factor library
  (n <= 40), A-QUOTIENT, L-CLIFFORD-IMAGE over 90 stabilizer entries, the two-block lift
  source, all fourteen constructor samplers and all three designed samplers.

## Funnel and yield

The search phase evaluated 6,986 candidates (about 5 CPU-hours). 175 distinct points were
flagged promising; 30 advanced the board (zero dominating entries on the 4,093-entry snapshot);
the close-out then verified the survivors per a stepped protocol: two independent accelerated
seeds at 2,100,000 trials for d >= 20 claims, 8,000-trial RIS for claims below d = 20, and -
per a mid-run directive - no deep check at all for claimed d < 30, which the gate verifies at
staging. The gate's own ladder corrected five claims (for example 210-4-26 to 210-4-24,
215-8-22 to 215-8-21, 182-20-17 to 182-20-16); three claims were cut outright before staging
(210-2-25 to 23, 210-4-25 to 24, 185-20-18 to 17). Matched-depth peer audits on the d-only
gains found every audited parent holding its claim at depth (216-8-21 at 21, 208-4-23 at 23,
210-14-20 at 20, 210-28-16 at 16), so the audited d-gains are real.

**Final yield: 25 gate-passed candidates, all `submittable`, of which 17 survive the batch's
own mutual-domination rule as distinct (n, k, d, w) points** - five are dominated within the
batch (112-72-2 at w=12 by its w=11 sibling, 134-90-2 at w=14 by its w=13 sibling, 185-20-17
by 184-20-17, 210-4-24 by 208-4-24, 59-43-3 by 59-44-3). By source: unary chains
(182-20-16, 184-20-17, 191-33-7, 59-44-3, 60-44-4, 60-45-3), the board-neighbourhood lane
(192-4-20, 208-4-24, 216-8-22), FactorSource (112-72-2, 134-90-2), L-BOOTSTRAP (45-29-2,
51-34-2, 58-40-2), L-BALANCED (78-11-4), E-GLUE (24-7-2), and A-PULLBACK (215-8-21). The
L-BOOTSTRAP and L-BALANCED advances are the first in-stack results from those samplers; both
had zero prior history here.

## What did not work, with numbers

- One-term neighbourhood moves under honest confirmation: 0 of 21 in-target candidates
  survived, every one landing at exactly d = 26 around the 252-qubit parents. The lane still
  produced five advances under the probe-class confirmation, so the confirmation depth, not
  the moves, was the binding constraint.
- L-MAPPING-CONE and PP-SCALE proposed nothing (their draws are disconnected; the refusal
  landed in the tree's #902 work) - recorded by their diagnostics as designed.
- L-CLIFFORD-IMAGE, L-BRUHAT, L-TILE, L-PAIR-PARTITION and the remaining samplers reached the
  store but produced only dominated candidates this run.
- Surrogate pre-ranking, check-addition search and same-d two-term neighbourhoods remain
  measured negatives from the earlier campaigns and were not retried.

## Method notes for the next session

- The accelerated deep check (the tree's #906 engine) was calibrated first, on the thirteen
  distinct ladder-cut documents of the v0.3.3 campaign: zero missed known witnesses, 191-592 s
  per document at 2,100,000 trials, and lighter-than-ladder corrections on three. It is the
  standard deep screen now.
- Single-seed holds are not finds: the gate-passing, previously submittable [[392,10,36]] from
  the v0.3.3 staging was refuted by two independent accelerated seeds (d = 34, then 33, with
  witnesses kept) and ties the board's 392-10-33 at its corrected distance. Two seeds before
  any hold is called.
- The multi-seed and witness-attachment options this campaign needed are in the calculus
  tree's deep-verify pull request of 2026-12-10; the target-box weight warning and the public
  column-automorphism enumerator are in its sibling PR.

The per-source funnel, every cut with its witness, and the four peer audits are recorded in
the campaign's own artifacts, filed separately; nothing in this note cites working output.
The submission pull requests that follow name the calculus rule and the board parent of each
code in their titles.
