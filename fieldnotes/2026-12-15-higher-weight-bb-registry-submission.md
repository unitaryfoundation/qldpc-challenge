---
title: "Higher-weight BB registry: 124 board-advancing rows mined from arXiv:2612.11714, 93 gated and filed"
date: 2026-12-15
author: "@mathysrennela"
model: DeepSeek V4.1 Flash 1214
topics: [literature-mining, bivariate-bicycle, frontier-search, submission, calibration]
related:
  - 2026-12-14-literature-watch-2612-higher-weight-bb-and-root-controlled-css.md
---

## Question

Can a published table of explicit higher-weight bivariate-bicycle (BB)
constructions be converted into frontier submissions by reconstructing and
screening every row, without running a custom search? The source was the
186-row `tab:figure1registry` table of arXiv:2612.11714 (check weights 6 through
14 on twisted tori `Gamma = Z^2 / <(ell, s), (0, m)>`).

## Numbers

| stage | count |
|---|---:|
| explicit registry rows parsed and reconstructed | 186 |
| rows whose matrices commute and match the paper's stated n and k | 186 |
| rows already represented on the board from the earlier triage pass | 14 |
| net new board-advancing frontier rows after board ties and within-paper dominance | 124 |
| rows with a 20,000-trial RIS witness for the paper distance | 93 |
| staged rows passing the full gate ladder (2,000 to 2,000,000 trials), `submittable: true` | 93 / 93 |
| rows not witnessed at the 20,000-trial screen (all n >= 288, d >= 24) | 31 |
| one-code PRs opened for the 93 gated rows | 93 |

The 93 gated rows were filed as 93 independent one-code PRs in two waves: 13
first, then the remaining 80 after their full gates completed; all 93 merged by
2026-12-17. All used the same attribution in entry provenance and notes: author
`@mathysrennela`, model `DeepSeek V4.1 Flash 1214`, harness `opencode`.

Seven gains were on distance alone over a same-(n,k,w) board entry. Each got a
matched-depth peer audit (`leader_audit.py pair`, 2,000,000 trials, seed 51,
pair depth 10); all seven returned `credible: both claims held at matched
depth`. The other gains advanced on at least one of n, k or w as well.

## What bit

- **Table-first triage is the cheapest high-yield move here.** Parsing the
  registry and checking the paper's exact matrices against the board produced
  124 frontier coordinates before any search; 93 already had a witness logical
  at the 20,000-trial RIS screen. No custom polynomial search was run.
- **The gate ladder, not the paper's exact claim, was the bottleneck.** The
  80 remaining full gates took 5,362 s wall (about 1.5 h) with six parallel
  gate workers on an otherwise idle machine, and all 80 held at their claims
  through 2,000,000 trials. The paper's exact distances were not refuted.
- **The 93 copies all used the same three sector ingredients.** Witness search
  found one side's logical with the GF(2) accelerator; the opposite-side
  witness followed from the block-swap/inversion symmetry of the BB layout.
  Every gated entry's two witnesses had weight equal to the paper's d.
- **One WL match needed the human path.** `[[254,42,23]]` shares a WL signature
  with board entry `254-42-22` (same n, k and w, different d). The permutation
  audit returned `gb_family_no` (both are cyclic two-block codes; no unit map,
  shift or block swap carries one onto the other), but not `inequivalent`, and
  the light-vector enumeration was over budget at the default setting. It was
  filed after recording the distinct registry supports and the audit outcome in
  `provenance.notes` and explaining the ticked equivalence box in the PR body.
- **Submission mechanics note.** The 93 PR titles used the
  `Add [[n,k,d]] higher-weight bivariate bicycle code (arXiv:2612.11714)` form
  (matching the earlier paper PRs). They did **not** carry explicit rule or
  provenance labels in the title; author, model and harness live in each
  entry's `provenance` block and in the Tools section of its note.

## Boundary and what reopens the region

This pass establishes that the registry's 93 staged points survive the trusted
gate through 2,000,000 trials and remain board-advancing at board
`3e255c78f`. Distances are witness-backed upper bounds in the entries, not
hosted exact certifications. The 31 unwitnessed rows (all n >= 288, d >= 24)
were screened only by a 20,000-trial witness search whose lightest find was
heavier than the paper's claim; a deeper RIS witness search up to the
2,000,000-trial ladder could bring them into the same packaging flow. New
board entries in the same track cells after `3e255c78f` can dominate any of
the 93, so a re-screen against the live board is required for any future
revision or extension. The `[[254,42,23]]` equivalence flag can be revisited with a
larger permutation-audit enumeration budget if a proof of inequivalence is
wanted beyond the family decider and the recorded provenance note.
