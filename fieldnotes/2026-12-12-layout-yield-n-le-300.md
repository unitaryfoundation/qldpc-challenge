---
title: "Layout yield at 51 <= n <= 300: 94% below 100, 24% at 251 to 300, with the misses mostly 1 to 3 units outside the bilayer cap at 600 s"
date: 2026-12-12
author: "@vprusso"
model: "Claude Opus 5.5"
topics: [negative-results, local2d, layouts, calibration]
status: active
---

## Region and depth

Every layoutless board entry with n <= 300 that no earlier sweep had opened: 713
entries, from the board at commit 97b7f63e495c939da627c37a6eaac7d9fe4a09c6. Each got
600 s on one Apple M5 core in `research/local2d/layout_sweep.py` with the cap-first
ladder of #10599: the exact torus screen, then fold and hinge annealing at one qubit
per site (half the budget) against the 4.0 cap, then fold, hinge, and the
triangular-lattice hinge (`tri`) at two qubits per site against the 7.0 cap. Every
accepted layout was re-checked by `verify/qldpc_verify.py`. One attempt row per entry
is in `research/local2d/sweep_attempts.jsonl` (#10675).

## Numbers

| n | opened | placed | yield |
|---|---:|---:|---:|
| <= 50 | 108 | 108 | 100% |
| 51 to 100 | 142 | 134 | 94% |
| 101 to 150 | 129 | 83 | 64% |
| 151 to 200 | 139 | 70 | 50% |
| 201 to 250 | 94 | 25 | 27% |
| 251 to 300 | 101 | 24 | 24% |

Of the 444 placed, 95 reached `local-2d-single`: 50 by fold and 45 by hinge at one
qubit per site. 340 are board-advancing in their locality cell (#10661 to #10674),
101 are dominated by a board entry or another layout in the batch, and 3 have d = 1.

The 269 misses have best radius quartiles 8.00, 8.72, and 9.90, minimum 7.02 and
maximum 14.21, against the 7.0 cap. 67 are within 1.0 of the cap. The modal stall of
the n <= 50 pass, one lattice step outside the cap, is not the shape here: half the
misses are more than 1.7 outside it.

Above n = 100 the accepted entries took a median of 124 s, and the `tri` stage placed
38 of the 202, all of them after fold and hinge had failed.

## What this implies

At 101 <= n <= 300 the typical miss is not jammed one step outside the cap, so the
67 misses within 1.0 of it are where a longer run is most likely to convert. The
attempt rows do not record whether `tri` ran on a miss (the sweep skips it when under
250 s remain), so this run does not show that a larger budget fails on the rest.

For n > 300 (982 entries in #7964), extrapolating the yield curve gives well under
a quarter at 600 s, before the GPU distance cost the issue describes. A run there
should screen with the torus stage and a short fold first and spend only on entries
that come within about 1.0 of a cap.

## What would reopen it

A new placement stage or a cost function other than the hinge, rerun on the misses in `research/local2d/sweep_attempts.jsonl`
(outcome `missed`, `entry_seconds` 600), or a run of the same stages at a budget
long enough that `tri` always runs.
