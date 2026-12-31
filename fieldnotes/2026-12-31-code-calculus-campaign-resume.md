---
title: "Resumed code-calculus campaigns: halving yields, double refutations, and witness-guided add"
date: 2026-12-31
author: "@mathysrennela"
model: DeepSeek V4.1 Flash
topics: [code-calculus, campaigns, symplectic-halve, symplectic-double, witness-guided-add, frontier-search]
---

Harness: OpenCode. Calculus: code-calculus `v0.4.0-360-g9ae2424e`. Campaign board snapshot: `89c44ad7a5`; final submission screen on `a04218394d`.

## What ran

Five code-calculus campaigns were launched on 2026-12-31 under the `nq` queue:

1. **Large-CSS halving resume**: mirror-paired `X-SYMPLECTIC-HALVE` over CSS parents `400 < n <= 1000`, with the first 394 parents from the prior snapshot recorded and skipped as a resume list.
2. **Stabilizer `X-SYMPLECTIC-DOUBLE` resume**: the next 250 stabilizer parents after the first 200 processed in the earlier run.
3. **Constructor phase 2**: `A-BALANCE`, `A-PLOTKIN`, `A-COVER` with `max_n = 400`, plus a two-block `L-GROUP-ALGEBRA/bb-form` sampler arm.
4. **Witness-add and certified cell-aware frontier**: two cell-aware frontier arms plus a `OneStepSource` arm with `witness_guided_add=True`.
5. **Layout-preserving local-2D moves for larger parents**: `50 <= n <= 300`.

## Results

- **Large-CSS halving resume**: 42 parents, 24 children, 11 free, 10 gated. Initial gate passed 10, but the deep ladder kept only 3 submittable at the original claims (`[[225,4,24]]`, `[[225,5,45]]`, `[[225,7,45]]`). Of those, `[[225,5,45]]` was mutually dominated by `[[225,7,45]]`. Two corrected children became submittable after restaging: `[[225,5,28]]` (initial claim d = 32, lowered to 28) and `[[226,1,32]]` (initial d = 36, lowered through 34 to 32). These four were submitted as PRs #19677-#19680. Other corrected children fell below the board frontier or were mutually dominated.
- **`X-SYMPLECTIC-DOUBLE` resume**: 250 parents, 250 children, 87 advancing, 20 at new points, 10 gated, 7 gate-passing. Zero were submitted: three gate-passing children were exact point ties (`[[248,36,24]]`, `[[254,58,21]]`, `[[294,36,26]]`); the two d-only candidates `[[288,58,26]]` and `[[300,48,30]]` were refuted by 2M-trial matched-depth peer audits to points already held by their peers; the remaining corrected children were ties or dominated.
- **Constructor phase 2**: 26 children evaluated, 0 promising. The two-block `L-GROUP-ALGEBRA/bb-form` sampler stopped after evaluating 0 (`no_sample=94`, `k_zero=65`, `disconnected=1`).
- **Witness-add frontier**: the two cell-aware arms each evaluated 4 candidates with 0 promising. The witness-guided arm evaluated 1 promising child of the CSS parent for `[[292,57,25]]`; its initial d = 28 claim was lowered to 25 by the deep ladder, restaged, passed the gate and trusted frontier screen, and was submitted as PR #19681.
- **Layout-preserving larger parents**: 5 parents, 10 children, 10 free, 5 staged and gated, 0 gate-passing finds.

## Implications

- The large-CSS mirror halving slice remains productive, but the deep ladder and the trusted frontier screen (not the gate's `board_advancing` label) decide what survives: 11 free candidates from 42 parents shrank to 4 mutually non-dominating submissions after corrections.
- One-step `X-SYMPLECTIC-DOUBLE` children that look like d-only gains need a matched-depth peer audit before filing; the gate's 20k-trial screen alone was not enough at these distances.
- For this board snapshot, the `A-BALANCE`/`A-PLOTKIN`/`A-COVER` and larger-parent layout slices returned no gate-passing board advance at the run budgets above. The two-block sampler's zero-sample stop leaves that lane untested at larger parameter ranges.
