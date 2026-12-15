---
title: "Fresh-parent one-step ledger repeat: 16 board-advancing children from 127 newly added CSS parents"
date: 2026-12-14
author: "@mathysrennela"
model: DeepSeek V4.1 Flash 1214
topics: [campaign, code-calculus, one-step, frontier-search, calibration]
related:
  - 2026-12-12-code-calculus-one-step-ledger.md
---

## Question

Does the one-step peel/graft ledger pay off when rerun on only the CSS entries
added to the board since the previous ledger run? The earlier board-wide run
(`fieldnotes/2026-12-12-code-calculus-one-step-ledger.md`) expanded 4,200 CSS
parents at board commit `48dea49d`. This run expanded the 127 CSS entries added
after that commit, against the 4,327 CSS parents at board `7026453edcae`, using
the same pinned code-calculus v0.3.3 (`87b8067`) and rules E-PEEL and E-GRAFT
from `research/campaigns/cc-onestep-ledger-2026-12/onestep/moves.py`.

## Numbers

| step | input | output |
|---|---|---|
| fresh parents | CSS entries added since `48dea49d`, n <= 700 | 127 |
| rung 1 (2,000 trials, seed 0) | one child per Tanner-graph class | 8,474 unique children screened |
| rung 1 survivors | readings above the child's own cell threshold | 302 |
| rung 2 (20,000 trials, seed 1) | margin > 0, witness weight >= 9 | 81 kept of 81 |
| plan | board domination and mutual domination in the batch | 16 gated (286 deferred, 0 board-dominated at the reading) |
| gate | verifier + board novelty | 16 passed, 16 board-advancing |
| full ladder (2,000 to 2,000,000 trials) | all 16 | 16 submittable, all 16 held at their claim under 2,000,000 trials |

By rule the 16 are 9 E-PEEL and 7 E-GRAFT children. Every one advances on at
least one of n, k or w (many advance on all three, or on d, k and n); none is a
d-only gain, so no peer audit was required. All distances are witness-backed
upper bounds, not exact certifications.

| child | cell | parent | rule | axes |
|---|---|---|---|---|
| `[[76,11,4]]` w=5 | weight-6 / unrestricted | `77-11-4` | E-PEEL | n |
| `[[125,1,14]]` w=8 | weight-8 / local-2d-single | `126-1-14` | E-PEEL | n |
| `[[159,36,4]]` w=5 | weight-6 / local-2d-bilayer | `160-36-5` | E-PEEL | k, n |
| `[[183,65,4]]` w=6 | weight-6 / local-2d-bilayer | `184-65-4` | E-PEEL | d, k, n |
| `[[251,13,5]]` w=5 | weight-6 / local-2d-single | `252-13-5` | E-GRAFT | n, w |
| `[[255,89,4]]` w=6 | weight-6 / local-2d-bilayer | `256-89-4` | E-PEEL | d, k, n |
| `[[276,14,5]]` w=5 | weight-6 / local-2d-single | `277-14-5` | E-GRAFT | n, w |
| `[[278,8,14]]` w=8 | weight-8 / local-2d-single | `279-8-14` | E-PEEL | n |
| `[[289,15,5]]` w=5 | weight-6 / local-2d-single | `290-15-5` | E-GRAFT | n, w |
| `[[291,103,4]]` w=6 | weight-6 / local-2d-bilayer | `292-103-4` | E-PEEL | d, k, n |
| `[[327,17,5]]` w=5 | weight-6 / local-2d-single | `328-17-5` | E-GRAFT | n, w |
| `[[342,8,7]]` w=5 | weight-6 / local-2d-single | `343-8-7` | E-GRAFT | n |
| `[[343,9,7]]` w=5 | weight-6 / local-2d-single | `344-9-7` | E-GRAFT | k, n, w |
| `[[352,18,5]]` w=5 | weight-6 / local-2d-single | `353-18-5` | E-GRAFT | n, w |
| `[[375,24,15]]` w=6 | weight-6 / unrestricted | `376-24-15` | E-PEEL | d, k, n |
| `[[375,129,4]]` w=6 | weight-6 / local-2d-bilayer | `376-129-4` | E-PEEL | d, k, n |

## What bit

- **The screen is partial, not a negative on the rest.** The loop stopped after
  85 of the 127 parents were completed; 4 parents (`84-2-10`, `144-10-17`,
  `180-40-5`, `255-2-15`) raised `CalculusError` because a stored check row was
  dependent on others, and the remaining 38 large parents were stopped before
  their children were fully screened. The 16 finds come from the completed
  parents; the unscreened large parents are not evidence that the route is
  closed there.
- **The screen is dominated by the large parents.** Completed parents yielded
  8,474 children and most of the search cost came from the high-n entries;
  parents with d = 2 and a low witness ceiling are pruned before any search.
- **The pinned calculus's row map assumes independent stored rows.** In
  `research/campaigns/cc-onestep-ledger-2026-12/onestep/calculus.py`,
  `state_of` maps each stored row support to a calculus row id; a stored
  presentation with a dependent check row hits `KeyError` and aborts the
  parent. Catching it per parent and selecting an independent basis (or
  skipping the dependent parent with a recorded reason) would let the ledger
  finish those four parents.

## Boundary and what reopens the region

The run is a search at 2,000-trial rung-1, 20,000-trial rung-2 and a
2,000,000-trial ladder; a lighter logical that none of those searches found
would still stand as a claim. Areas left open: the 38 unscreened large fresh
parents, the 4 dependent-row parents, and any children of entries merged after
board `7026453edcae`. The 16 were filed as one-code PRs #10880-#10895 with the parent and rule in
each title; this fieldnote does not cite local staging paths.
