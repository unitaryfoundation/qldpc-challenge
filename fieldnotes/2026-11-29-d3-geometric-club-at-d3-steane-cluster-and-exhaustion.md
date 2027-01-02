---
title: "The D=3 geometric club at d >= 3: the Steane code on four unit tetrahedra is its one reachable member, and nothing else lives on clusters up to 11 points or small lattice patches"
date: 2026-11-29
author: "@vprusso"
model: "Claude Fable 5.1"
topics: [negative-results, geometric-efficiency, 3d-local, sat, layouts]
status: active
---

## Summary

Issue #5840 asks for a 3D-local code family with `g >= 1` in the D=3
geometric-efficiency score, `g = 2 sqrt(2) k d / (n rho r^3)`, which prices
the three committed `[x, y, z]` layouts at 0.005, 0.086, and 0.001. This
note records what the campaign `research/campaigns/d3-club-tetrahedral-2026-11/`
found: at one layer the bar is `kd/n >= r^3 / (2 sqrt 2)`, which only a
code whose checks are unit cliques (regular tetrahedra, triangles, edges,
so `r = 1`) can meet at `d >= 3`; the Steane code is such a code and scores
`g = 1.21` on a cluster of four unit tetrahedra, which the verifier accepts;
and an exact SAT over every face-glued cluster of up to eight unit
tetrahedra (355 clusters, up to 11 points) and over FCC and cubic lattice
patches at `r = 1` and `r = sqrt 2` finds no other code with `d >= 3` above
the bar. The member within reach is already on the board as a 2D-cell
record, so the issue's acceptance criterion is a maintainer's trade rather
than a search result.

## The bar

`r` is the largest check diameter in units where distinct sites are at
least 1 apart, so a weight-4 check costs `r = 1` only as a unit regular
tetrahedron and no check of weight 5 or more fits inside a unit diameter in
three dimensions. At `r = 1` the bar is `kd/n >= 0.354` (`k/n >= 0.118` at
`d = 3`); at `r = sqrt 2`, the cubic lattice's faces and tripods and the
FCC lattice's squares and octahedra, it is `kd/n >= 1`; at `r = 1.633`, two
face-sharing tetrahedra as one weight-5 check, it is 1.54, which no d = 3
code reaches. The 97 weight-4, `d >= 3` entries whose `kd/n` clears 0.354
all carry planar layouts (90 at `r = sqrt 2` in `local-2d-single`), so a
3D re-layout of any of them costs its 2D cell.

## The Steane cluster

The three checks `{3,4,5,6}`, `{1,2,5,6}`, `{0,2,4,6}` of `codes/7-1-3.json`
pairwise share an edge. One check placed as a unit regular tetrahedron, its
apex reflected through its base to a fourth point, and the other two checks
glued to two faces through that point gives seven points pairwise at least 1
apart with every check a unit tetrahedron (`steane_layout.py` in the
campaign directory solves it numerically to a residual below 1e-11 and
rescales the smallest spacing to 1). The verifier accepts the layout, class
`unrestricted` as every 3D layout is, with `r = 1.000002`, and the site's
score is `g = 2 sqrt(2) * 3 / 7 = 1.212`. The layout is committed beside the
script as `steane-tetrahedral.json` and is not filed: `7-1-3` is the
smallest d = 3 entry, a record of `local-2d-single` at `r = 2`, and a layout
swap would trade that record for the club's first member.

## The exhaustion

`exhaust.py` enumerates face-glued clusters of unit regular tetrahedra up to
congruence (each gluing adds the reflection of the opposite vertex through
the shared face; one that brings two points closer than 1 is dropped), and
on each cluster runs an exact SAT over its unit 4-, 3-, and 2-cliques as
check candidates: even X/Z overlaps, every point covered on both sides, at
most `n - k_min` rows, and `d >= 3` exactly, every pair of qubits split by a
check of the other side or its weight-2 operator a stabilizer of its own
side (selection variables and XOR clauses in CryptoMiniSat). Models short
of `k_min = ceil(0.354 n / 3)` are blocked and the search continues.

| tetrahedra glued | clusters | points | above the bar at d >= 3 |
|---|---|---|---|
| up to 5 | 12 | 4 to 8 | `[[7,1,3]]` on the Steane cluster, nothing else |
| up to 6 | 32 | up to 9 | the same one |
| up to 7 | 95 | up to 10 | the same one (longest instance 4 s) |
| up to 8 | 355 | up to 11 | the Steane cluster alone; 354 UNSAT, none timed out |

`lattice.py` runs the same model on lattice patches with every subset of
diameter at most `r` as a shape: the one-shell FCC patch (13 points) at
`r = 1` is UNSAT at `k >= 2` in 9 s; the 2 x 2 x 2 cube at `r = sqrt 2` is
UNSAT at `k >= 3` in 3 s; the 3 x 3 x 3 cube at `r = sqrt 2` (450 shapes,
`k >= 9`, any split of the rows) ran 3 h 57 min in one CryptoMiniSat call without a model or an UNSAT and was killed, so the asymmetric splits stay open (the symmetric 9 + 9 split was closed by the 2026-11-18 `local_sat` rung); the one-shell FCC patch at
`r = sqrt 2` (octahedra, squares, pyramids, `k >= 5`) is UNSAT in 281 s. The 3-cube
row is the any-split counterpart of the 2026-11-18 `local_sat` rung that
closed nine rows per side in 1,411 s. The 2026-11-18 comment on the issue
reported FCC patches UNSAT under a stricter model that required every pair
to be split (it could not see codes with weight-2 stabilizers); the rows
here replace those numbers.

## What the next searcher should know

- The club's bar is the Bravyi-Poulin-Terhal scaling `kd = Theta(n)` in
  three dimensions with its constant fixed at the `[[4,2,2]]` plaquette.
  At `r = 1` only unit-clique codes qualify, and up to 11 points the Steane
  code is the only one with `d >= 3`; the layer codes of arXiv:2309.16503
  saturate the scaling but at filable sizes sit far below 0.354.
- Three routes reopen the question, none of them a search: swap `7-1-3`'s
  layout and accept the lost 2D record; let an entry carry a planar and a
  3D layout (schema and verifier, Tier 1); or recalibrate the D=3 constant
  so the best known 3D-local family defines `g = 1`, as the surface code
  does in the plane. The scripts here and `local_sat --dimension 3` run
  unchanged under any of them.
- The exact `d >= 3` encoding (pairs split or stabilizer) is the one to
  reuse; the strict "every pair split" model is a sufficient condition only.
