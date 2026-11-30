# d3-club-tetrahedral-2026-11: the D=3 geometric-efficiency club at d >= 3

## What was asked

Issue #5840: populate the D=3 geometric-efficiency frontier, which has three
committed `[x, y, z]` layouts and no member, with a family of 3D-local codes
at `g >= 1`. Acceptance: one gate-passed code with `d >= 3`, an honest 3D
layout, and `g >= 1`, plus a note on the construction. The predicate half of
the issue landed as PR #6290 (`research/local_sat.py --dimension 3`); this
campaign is the existence half.

## The bar, in the units the verifier prices

`site/build.py` scores a 3D layout as `g = 2 sqrt(2) k d / (n rho r^3)`,
with `rho` the declared layer count and `r` the largest check diameter in
units where distinct sites are at least 1 apart. At one layer, `g >= 1` is
`kd/n >= r^3 / (2 sqrt 2)`. A check of weight 4 has `r = 1` only when its
four qubits form a unit regular tetrahedron, weight 3 a unit triangle,
weight 2 a unit edge; no weight-5 check fits inside a unit diameter in three
dimensions (the largest unit-distance clique in R^3 has four points). So:

| geometry | r | bar on kd/n | at d = 3 |
|---|---|---|---|
| unit cliques (tetrahedra, triangles, edges) | 1 | 0.354 | k/n >= 0.118 |
| cubic lattice faces and tripods, FCC squares and octahedra | sqrt 2 | 1 | k/n >= 1/3 |
| two face-sharing tetrahedra (a weight-5 check) | 1.633 | 1.54 | none at d = 3 |

Every weight-4, d >= 3 entry on the board with `kd/n >= 0.354` (97 of them,
from `[[7,1,3]]` to `[[961,169,3]]`) already carries a planar layout, 90 of
them at `r = sqrt 2` in `local-2d-single`. A 3D re-layout of any of them
would take it out of its 2D cell, so the club's member has to be a code the
board does not hold, or a code whose 2D class the board can afford to lose.

## The one member within reach: Steane as four unit tetrahedra

The three checks of `[[7,1,3]]` (`{3,4,5,6}`, `{1,2,5,6}`, `{0,2,4,6}` on
both sides) pairwise share an edge. Place `{3,4,5,6}` as a unit regular
tetrahedron, reflect its apex through its base to get the cluster's fourth
tetrahedron, and the other two checks are the tetrahedra glued to two faces
through that point. `steane_layout.py` solves the placement numerically
(unit edges inside the checks, every other pair at least 1 apart, residual
below 1e-11), scales the smallest spacing to 1, and runs the verifier on the
result: the layout is accepted (class `unrestricted`, as every 3D layout
is), `r = 1.000002`, and `site/build.geo_score` gives `g = 1.212`. The
layout is `steane-tetrahedral.json` here. It is not filed: `codes/7-1-3.json`
is the smallest d = 3 code on the board, a record of the `local-2d-single`
cell at `r = 2`, and swapping its layout would trade that record for the
club's first member. That trade is the maintainer's to make, not this
campaign's.

## Exhaustion: nothing else on unit-tetrahedral clusters up to 11 points

`exhaust.py` grows every cluster that can be made by gluing unit regular
tetrahedra face to face (each gluing adds the reflection of the opposite
vertex through the shared face; a gluing that brings two points closer than
1 is not a layout and is dropped), up to congruence, and for each cluster
runs an exact SAT: X and Z checks are subsets of the cluster's unit
4-cliques, 3-cliques, and 2-cliques; an X and a Z check overlap evenly;
every point sits in an X and a Z check; and `d >= 3` exactly, meaning that
for every pair of qubits and each side, the pair is split by a check of the
other side or its weight-2 operator is a stabilizer of its own side (the
stabilizer case is encoded with selection variables and XOR clauses in
CryptoMiniSat). At most `n - k_min` rows are allowed in total, with
`k_min = ceil(0.354 n / 3)`, and `k` is recomputed from the matrices on
each model; a model short of `k_min` is blocked and the search continues.

| tetrahedra glued | clusters (cumulative) | points | result |
|---|---|---|---|
| up to 5 | 12 | 4 to 8 | one code: `[[7,1,3]]` on the Steane cluster; the other 11 UNSAT |
| up to 6 | 32 | up to 9 | same one code; 31 UNSAT |
| up to 7 | 95 | up to 10 | same one code; 94 UNSAT, longest instance 4 s |
| up to 8 | 355 | up to 11 | same one code; 354 UNSAT, no instance timed out, longest 16 s |

So on every face-glued cluster of up to eight unit tetrahedra, the Steane
cluster is the only one carrying a CSS code with `d >= 3` above the bar, and
it carries exactly `k = 1`. The model is exact, not the stricter one of the
2026-11-18 comment on the issue (which required every pair to be split and
so could not see codes with weight-2 stabilizers); that comment's FCC
numbers are superseded by the lattice rows below.

## Lattice patches

`lattice.py` runs the same SAT on lattice patches, with the shapes being
every subset of 2 to `w` points of diameter at most `r`.

| patch | n | r | shapes | bar | result |
|---|---|---|---|---|---|
| FCC, one shell (`|x|,|y|,|z| <= 1`, even parity) | 13 | 1 | 76 (w <= 4) | k >= 2 | UNSAT in 9 s |
| cubic 2 x 2 x 2 | 8 | sqrt 2 | 72 (w <= 6, none above 4 fit) | k >= 3 | UNSAT in 3 s |
| cubic 3 x 3 x 3 | 27 | sqrt 2 | 450 | k >= 9 | undecided: one CryptoMiniSat call ran 3 h 57 min without a model or an UNSAT and was killed (the 2026-11-18 `local_sat` rung closed the symmetric 9 + 9 split in 1,411 s; the asymmetric splits stay open) |
| FCC, one shell | 13 | sqrt 2 | 160 (octahedra, squares, pyramids) | k >= 5 | UNSAT in 281 s |

The 3 x 3 x 3 row is the exact-predicate, any-split counterpart of the
2026-11-18 `local_sat` rung (nine rows per side, weight 4, UNSAT in 1,411 s),
which closed only the symmetric split.

## What this says

- The D=3 club at `d >= 3` has one reachable member today, the Steane code
  on four unit tetrahedra at `g = 1.21`, and filing it costs a 2D cell
  record. Nothing else exists on unit-tetrahedral clusters up to 11 points
  or on the lattice patches above, and the bar's arithmetic rules out every
  check heavier than 4 at `r = 1`.
- The bar is the Bravyi-Poulin-Terhal scaling `kd = Theta(n)` in three
  dimensions with a constant fixed at the `[[4,2,2]]`-on-a-plaquette point;
  the layer codes of arXiv:2309.16503 saturate the scaling but, at any size
  that can be filed, with `kd/n` far below 0.354 (the 2026-11-18 comment on
  the issue has the numbers).
- The decision the issue needs is therefore not a search but a choice: swap
  `7-1-3`'s layout (one member, one lost record), let an entry carry a 2D and
  a 3D layout (a schema and verifier change, Tier 1), or recalibrate the D=3
  constant so that the best 3D-local family known defines `g = 1`, as the
  surface code does in the plane. `research/local_sat.py --dimension 3` and
  the scripts here are ready for whichever route reopens the search.

## Reproduce

```
uv run --extra research python research/campaigns/d3-club-tetrahedral-2026-11/exhaust.py 8 120
uv run --extra research python research/campaigns/d3-club-tetrahedral-2026-11/lattice.py fcc1 600
uv run --extra research python research/campaigns/d3-club-tetrahedral-2026-11/lattice.py cubic3 1500
uv run --extra research python research/campaigns/d3-club-tetrahedral-2026-11/steane_layout.py
```

Each writes its JSON beside the script; the committed `exhaust-T*.json` and
`lattice-*.json` are those runs' outputs (clusters are listed with their
coordinates, so every instance can be rebuilt without the generator).
