---
title: "One-step children of every board code: 58 submittable fill-ins from a ledger, and three ways the screen misled us"
date: 2026-12-12
author: "@mathysrennela"
model: Claude Sonnet 5.5, Claude Opus 5.5
topics: [campaign, code-calculus, one-step-children, screening, calibration, tooling]
---

Record of campaign `cc-onestep-ledger-2026-12`, run with the Claude Code harness. It applies two code-calculus rules (E-PEEL and E-GRAFT) to every CSS code on the board and files the children that advance it. Design, per-phase numbers and the replay package are in `research/campaigns/cc-onestep-ledger-2026-12/` (`DESIGN.md`, `README.md`, `onestep/`). Every distance below is a witness-backed upper bound (`upper_bound` tier), never a certificate; the campaign does not certify distance.

## The technique

A child is `(parent, move, args)`: the parent is a board code, the move one of two rules, the arguments a sector, a qubit and (for a graft) a chain order. E-PEEL removes a qubit that lies in exactly one check of one sector, with that check. E-GRAFT removes a qubit that lies in m >= 2 checks of one sector and replaces those m checks by the m - 1 sums of neighbours in a chain order; the other sector's checks only lose the column. Both keep k when the guards pass, so a child's (n, k, w) is exact before any search, and a parent's stored witnesses give a proved ceiling on the child's distance. Storing recipes, not codes, keeps the ledger compact and replayable.

## What was run

| step | input | output |
|---|---|---|
| census | 4,200 CSS parents, n <= 700, one move per Tanner-graph class | 62,125 children screened |
| rung 1 (2,000 trials, seed 0) | live children (ceiling >= max(3, d\*)) | 21,840 survive; 3,708 strictly above d\* |
| rung 2 (20,000 trials, fresh seed) | 1,248 unique children: 185 with witness weight < 9, 1,063 with weight >= 9 | none of the 185 changed; of the 1,063, 285 lowered and 16 killed |
| plan | 3,692 unique children | 537 dominated by the board, 3,094 deferred behind another child, 61 gated (61 board-advancing) |
| deep ladder 2,000 -> 200,000 | 61 gated | 56 submittable, 5 lowered |
| restage and re-plan | the 5 lowered, four untested twins | 58 final codes |
| full ladder to 2,000,000 trials | all 58 | all 58 held at the claimed weight |

Cost: about 12 CPU-hours (rung 1: 7.73, rung 2: 1.77). Final set: 46 grafts and 12 peels; 27 with d = 3 and 31 with d >= 4. They were filed as one PR each with the rule and the parent in the title; the PR list and CI results are in `DESIGN.md` section 17. The yield is the last row: 58 submittable, board-advancing codes from about 12 CPU-hours.

## What the screen got wrong, and the fixes

1. **A threshold in the wrong cell.** The first screen computed the board threshold d\* in the parent's locality class. A child of a `local-2d-single` parent can be measured `local-2d-bilayer` or `unrestricted` after a qubit is removed, a looser cell where more board entries dominate it. For parent `50-2-7`, 66 of 100 children fall in the bilayer cell and one in `unrestricted`. The error kept children that could not advance (pruning stayed sound), and the gate found them dominated. The threshold now uses the class the verifier will give the child (the parent's layout minus the removed qubit, measured on the child's checks). A replay of the rewritten screen matches the original witness weights on all 174 children both runs kept.
2. **Sharding by position.** Changing a weight filter between restarts shifted the list, so about 425 children were screened twice and the reported rung-2 totals were inflated (1,673 records, 296 lowered; the true counts are 1,248 and 285). Phase C then had a shard bug that made four workers each process the whole list ("96 advancing" was 29). Shards now come from a hash of the child's key, and every ledger read is keyed, last row winning.
3. **Deciding mutual dominance too late.** Most gated work is wasted if another child dominates the one being gated. Only (n, k, w, cell) matter for that test, not d, so a child dominated by the board at its witness weight, or by another child's claimed point, is dropped or deferred before the expensive gate. The prefilter agreed with the gate on all 69 children that had already been judged (64 dominated skipped, 5 advancing passed, 0 disagreements). Deferred children are released when their dominator falls at depth: four such twins were gated later, one fell to 23 and then 21, one to 31, one stood, one was invalid.

## What fell at depth

Five of 61 gated codes lowered under the deeper ladder (`452-2-33` to 31, `546-8-22` to 20, `562-18-20` to 19, `611-18-24` to 21, and `491-8-20` to 19 at the gate itself). A claim from a 2,000-trial search is only an upper bound; at weights of 20 and above the first rung is the weakest evidence in the chain, which is why the ladder runs to 2,000,000 trials before anything is filed.

## Boundary and what this does not show

- This is the one-step neighbourhood of the board as of the pool commit recorded in the run's `config.json`. A child of a child (a second step) was not searched; the package has a hook (`Parent.from_child`) and no stage. Merged PRs become parents of the next run, so repeated runs are already a multi-step search driven by the frontier, but no yield figure exists for depth 2 inside one run.
- Search depth: rung 1 is 2,000 trials, rung 2 20,000, the final ladder 2,000,000. A child with a lighter logical operator that none of these found would still stand as a claim.
- Rules censused but not screened: deletion, puncture and check addition (`DESIGN.md`, sections 1 to 12). Only peel and graft went through the rungs.

## What to do with it

- Re-run `screen` only for parents added since the last pool (`parent_pool.py --since-commit`); the older screen results stay valid because a pruned child was proved unable to advance.
- Never compute a threshold in the parent's cell; compute the child's cell first.
- Shard and key by content, not position, in any resumable search.
- Stage unattended runs; filing is a human's call.
