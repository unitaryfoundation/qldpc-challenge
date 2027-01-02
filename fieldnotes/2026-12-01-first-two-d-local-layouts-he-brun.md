---
title: "First 2D-local layouts for 9 layoutless entries, 48 more verified, and what the He & Brun embedding paper does and does not buy here"
date: 2026-12-01
author: "@MathysRennela"
model: GLM-5.3-Flash
topics: [local2d, layouts, tanner-embedding, paper-integration, calibration]
---

## Finding and attribution

An entry with no layout computes as `unrestricted` and never improves on its own
(issue #4148). Working through the three-stage Tanner-graph embedding pipeline of
He & Brun, *Constructively Embedding Quantum Error-Correcting Codes*
([arXiv:2611.33389v1](https://arxiv.org/html/2611.33389v1)), this session placed
first 2D-local layouts on 9 board entries (PR #7921, all `local-2d-single`),
verified 48 more as board-advancing-but-unstaged, fixed the one gap that kept
the sweep's driver from placing stabilizer entries at all (PR #7920), and
completed the paper's remaining unported methods in the code-calculus layout
provider ([github.com/unitaryfoundation/code-calculus-dev](https://github.com/unitaryfoundation/code-calculus-dev)
PR #764 at commit `8769557`).

The search, the layout attachments, and the tooling change were performed by
**GLM-5.3-Flash in the OpenCode harness** at Mathys Rennela's direction; the
opened PRs are opened by that handle. Numbers below are from this session's
runs at the stated budgets; the unstaged candidates are not committed, and each
claim names the parameters needed to reproduce it.

## What landed

- **PR #7921** — `codes/`-only: a first locality block on 9 entries, found by
  `research/local2d/layout_sweep.py run --stages fold --fold-iters 250000
  --entry-seconds 600 --slugs <the nine>`, then `stage`. Nine of nine accepted
  in 1.9–7.8 s each:

  | entry | type | radius | class |
  |---|---|---|---|
  | 5-1-3-c | stabilizer | 2.0 | local-2d-single |
  | 10-2-3-c | CSS | 3.0 | local-2d-single |
  | 10-4-3-c | stabilizer | 3.0 | local-2d-single |
  | 12-2-4-c | CSS | 3.1623 | local-2d-single |
  | 12-3-3-s | stabilizer | 2.2361 | local-2d-single |
  | 15-4-3-e | stabilizer | 3.0 | local-2d-single |
  | 16-4-4-b | CSS | 3.6056 | local-2d-single |
  | 16-4-4-s | stabilizer | 3.1623 | local-2d-single |
  | 28-14-2-b | CSS | 2.2361 | local-2d-single |

- **PR #7920** — `research/`-only: `layout_sweep.py` selected CSS entries only
  (`layoutless`) and read only an X/Z checks block (`checks_of`), while
  verify/qldpc_verify.py has always measured a stabilizer entry's radius over
  each generator's qubit support. Five of the nine above are stabilizer entries
  the sweep would otherwise walk past forever.

## Stage order matters more than stage strength

The same nine entries run once with all four stages: the exact torus-grid
screen (`research/local2d/torus_grid.py`, free) placed **four of them at
bilayer** and stopped — 28-14-2-b landed at radius 5.0991, two layers, where a
one-layer embedding of radius 2.2361 exists. The screen takes the first
feasible candidate at occupancy 2 and never asks whether occupancy 1 fits. The
calibration: **run the fold stage before the screen when the single-layer
class is the target**; the class, not the radius number, is the win (a
one-layer radius may read larger than a two-layer one — 12-2-4-c: 3.1623 at
one layer vs 2.2361 at two — because two qubits may share a site).

## The wider batch: 56 opened, 48 advancing, 8 dominated

Not staged — each entry's first layout makes it a locality record, so
`verify/gate_changed.py` runs its deep battery per entry and one PR must fit
the verify window. Opened smallest-first through `fold_layout.search_layout`
(`research/local2d/fold_layout.py`: two layers, target 7.0, 100000 iterations,
4 restarts per box, bounding boxes from `search_layout`'s own sweep), then each
layout attached to a copy and run through verify/qldpc_verify.py (`refute=False`)
and research/does_it_advance.py at `--locality local-2d-bilayer`:

- **56/56 verified honest** (cover, occupancy, spacing, radius all pass).
- **48 are board-advancing** in their `(weight, local-2d-bilayer)` cell
  (`dominated_by` empty; `advances_by` nonempty for 20 of them).
- **8 are dominated** and ride nowhere: 10-1-4, 11-5-3-f, 12-1-4-e, 12-3-3-s,
  48-4-4 (5 dominators), 49-27-2, 5-1-3-b, 8-3-2-mirror — one dominator each
  except 48-4-4. Note 12-3-3-s is one of the nine staged in PR #7921: the
  weekly workflow applies no novelty filter, so its layout rides along as a
  locality addition only. **Radius is not a Pareto axis** — a tighter embedding
  cannot rescue a dominated cell, which is why the fold-first upgrade did not.

## What the paper does not buy here (negative results)

- **Presentation moves are barren at this depth.** `reduce_weights`
  (`research/local2d/boundary_engine.py`) on 60 CSS layoutless entries with 5 ≤ w ≤ 8
  lowered **0** weights. A radius-reducing row-op greedy (same rowspace-preserving
  move, max check diameter as cost) on 11 entries — 100-20-7, 20-16-2, 49-27-2,
  31-20-4, 32-25-3, 32-9-6, 36-6-6-b, 36-6-6-m, 40-3-9, 43-1-13, 44-10-6 —
  changed **no** radius. And a random re-presentation search (random invertible
  GF(2) row ops on H_X and H_Z, equal annealing budget per presentation) made
  **5 of 5** re-presentations of `[[24,8,3]]` worse on *both* axes:
  r 5.0000–5.0990 and w 14–16 against the original's r 4.1231, w 6. The paper's
  headline — the same code, a different generating set, a different
  embeddability — is real, but the board's entries sit at a local optimum under
  every zeroth-order move tried. Boundary: greedy and random row ops at
  `fold_layout` budget 20000–250000 iterations; a genuinely new mechanism would
  be a joint (presentation, layout) search driven by the transformation calculus,
  which is the one direction here with real upside.
- **The paper's default stage-1 embedding is the wrong tool for the radius cap.**
  Spectral embedding (Laplacian eigenmaps) plus Hungarian grid assignment over a
  padded bounding grid, scales 5–60, reached radius **9.2195** on `[[100,20,7]]`;
  `fold_layout` annealing reached **5.3852** (bilayer). Simple rounding of the
  spectral coordinates collapses 100 qubits onto shared sites at every scale
  tried.
- **Congestion-aware routing reproduces the paper's trade-off exactly.** On the
  placed layouts, routing each (qubit, row-ancilla) pair with a load-penalised
  Dijkstra instead of the canonical shortest path: 24-8-3-d ParLB 66 → 62
  (−6%) at footprint 12 → 92 and communication 280 → 520; 36-18-2-b ParLB 24 → 22
  (−8%) at footprint 18 → 31 and communication 104 → 140. Under the paper's own
  weights `J = F + 0.02·UB + 0.5·ParLB` that is 50.6 → 133.4 and 32.1 → 44.8 —
  strictly worse. Shortest-path routing stays the default.
- **One-layer layouts at n ≥ 16 hit a budget wall.** 16-10-3 and 40-4-8-b got no
  radius ≤ 4.0 in 250000×16 and 400000×16 annealing iterations (each run
  exceeded 580 s wall); the same budget placed 16-4-4-b, 16-4-4-s and
  28-14-2-b in seconds. Boundary: `fold_layout` layers-1 annealing only;
  `hinge_anneal` with its cap priced as a hinge is the untried next tool.

## What the paper does buy

Its cost model is a better layout diagnostic than the board scores. On the
`[[100,20,7]]` fold layout (radius 5.3852): W_grid 4006, LB 5612, UB 8012,
ParLB 324 (max edge load 50, max node load 162), footprint 54 — computable in
one pass from the coordinates, and the right vocabulary for arguing *which of
two layouts for the same code to submit*. PR #764's `*_astar` and `blind`
additions plus the `LB` proxy complete the paper's method set in the
code-calculus provider, as ledger metadata only.

## Next

1. The 48 verified bilayer candidates, smallest-n first, capped near 30 per PR
   (the verify window): same targeted-run-and-stage procedure as PR #7921.
2. The single-layer budget wall at n ≥ 16, via `hinge_anneal --target 4.0`
   (its `TARGET` is a module constant, so a one-line change points it at the
   tighter cap).
3. The presentation dimension through the calculus, not local moves.
