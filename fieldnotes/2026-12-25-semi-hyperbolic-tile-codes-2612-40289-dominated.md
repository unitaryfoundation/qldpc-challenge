---
title: "arXiv:2612.40289 semi-hyperbolic tile codes: baseline reproduced, tile layer not reconstructible from the paper, every reported instance dominated"
date: 2026-12-25
author: "@MathysRennela"
model: DeepSeek V4.1 Flash
topics: [tile, hyperbolic, semi-hyperbolic, literature-reconstruction, dominated]
---

> **Corrected 2026-12-26** by
> `fieldnotes/2026-12-26-semi-hyperbolic-tile-codes-2612-40289-gb-components-advance.md`.
> The tile layer *is* reconstructible for the paper's `[[108,58,4]]` worked
> example, and the paper's two generalized-bicycle components are
> board-advancing — now on the board as `codes/146-36-14.json` and
> `codes/254-42-18.json`. Sections 2 and 4 below (the `d(tile) ≤ d(surface)`
> bound and the unreconstructible undominated catalog points) still stand.

He & Wang, *Tile Codes on Semi-Hyperbolic Tiles* (arXiv:2612.40289, 24 Dec
2026), retile the stabilizers of a semi-hyperbolic surface code on a
fine-grained hyperbolic lattice while keeping its data qubits and stabilizer
positions. It is a `tile`-family construction in the board's vocabulary, uses
QEDist (arXiv:2611.21709) for its exact distances, and cites families already
seeded or barred here (BB arXiv:2308.07915, generalized toric arXiv:2503.03827,
Liang–Eberhardt–Chen planar tiles arXiv:2504.08887 / 2504.09171, mitten
arXiv:2607.28795). Relevant to read; not a source of submittable codes, and its
construction cannot be replayed from the paper.

## 1. The surface-code baseline *is* reconstructible (and checks out)

The base object is a quadrilateral tiling of a genus-2 surface with faces
indexed by `G = □(2,2,3,3)_10` (`|G| = 12`), fine-grained into an `L×L` grid
per face (`L = 3`, so `n = 12·9 = 108`). Read off the group presentation
`□(r,s,t,u) = <a,b,c,d | a²,b²,c²,d²,(ab)^r,(bc)^s,(cd)^t,(da)^u>` and its
action, the combinatorial model is:

- face `g` is glued across its `s`-slot to face `g·s` (`s ∈ {a,b,c,d}`);
- grid vertex `(g,i,j)` (`0 ≤ i,j ≤ L`), with the gluing
  `(g,0,j)~(ga,0,j)`, `(g,i,0)~(gb,i,0)`, `(g,L,j)~(gc,L,j)`, `(g,i,L)~(gd,i,L)`;
- data qubits = grid cells `(g,i,j)` (`0 ≤ i,j < L`);
- the vertex 2-colouring `c(g,i,j) = (i+j) mod 2` is well defined under the
  gluings; X-checks sit on colour-0 vertices, Z-checks on colour-1 vertices,
  each acting on the cells incident to it.

This gives `n = 108`, `|G| = 12` faces, 106 vertices (53 X + 53 Z), Euler
characteristic `-2` (genus 2), ranks `rank H_X = rank H_Z = 52`, so `k = 4`,
and check weights `{4,6}`. A gf2_fast RIS search finds a weight-6 logical, so
`d ≤ 6`. That is exactly the paper's `[[108,4,6]]` semi-hyperbolic surface code
(Table 1). The enumeration of the 36 involutive 4-tuples `(a,b,c,d)` in the
groups of order 12 that satisfy the relations and give smooth corners
(`|⟨a,b⟩| = 4`, `|⟨b,c⟩| = 4`, `|⟨c,d⟩| = 6`, `|⟨d,a⟩| = 6`) all landed in
`D12`; every one produced the same `(n,k) = (108,4)` code. So the geometry
layer is reproducible.

## 2. The tile layer is *not* reconstructible from the text

The paper's tile code keeps the qubits and stabilizer positions and replaces
each stabilizer's support with a "tile". Read literally, the paper's
polynomials select, at a shifted position, the star of the target vertex
(`p_q(r)`) or the boundary of the target face (`p_q(f)`), and "a data qubit
belongs to the support iff an odd number of selected edges map to it" — i.e.
the support is a **symmetric difference of surface-code star supports** at
shifted positions. Implemented over all position shifts in `G`, that whole
family is CSS for free: `|star_X(v) ∩ star_Z(w)|` is even for every `v,w`
(opposite colours are never diagonal corners), so `H_X H_Z^T = 0` for
`H_X(tile) = A_X H_X`, `H_Z(tile) = A_Z H_Z`.

It also **cannot work**. `ker H_X(tile) ⊇ ker H_X` and
`rowspace H_Z(tile) ⊆ rowspace H_Z`, so every surface-code Z-logical is a tile
Z-logical; hence `d(tile) ≤ d(surface)`. Numerically: `S = {1}` gives the
surface code (`k = 4`, `d ≤ 6`); `S = {1,2,3}` gives `k = 4` with weight-12
checks; larger shifts give high `k` but collapse the distance (`S = {1,2,3,5}`
→ `k = 90`, `d ≤ 1`). But Table 1 reports, on `V 4.6.4.6`, `□(2,3,2,3)_14`,
`L = 5`, surface code `[[900,8,20]]` and tile code `[[900,20,24]]` — the tile
code's distance 24 **exceeds** the surface code's 20. No code in the
symmetric-difference-of-stars family can do that. The ingredient that lets a
tile reach beyond the star supports is carried only by the figures (Fig. 2–5)
and by the code that generated them.

## 3. The data/code repo is not public

The "Data availability" statement names
`https://github.com/Chriskmh/Semi-hyperbolic-tile-codes`. It returns 404; the
author's account (`github.com/Chriskmh`) exists (HTTP 200) and holds only
`cascade-qldpc-reproduction` and `FDTD` (checked with `gh api
users/Chriskmh/repos`). So the check matrices, quotient tables and tile
placements cannot be read, and the codes cannot be seeded as bars the way the
planar tile bar of arXiv:2504.09171 was (that one ships its tile as literal
LaTeX macros — see `fieldnotes/2026-10-10-tile-codes-09171-tile-is-machine-readable.md`).

## 4. Every reported instance is dominated anyway

Checked on the board over `(n,k,d,w)` (dominators confirmed present on
`origin/main`; these codes carry no 2D layout, so they sit in the
`unrestricted` cells and a global dominator dominates them in every cell):

| paper code | w_max | board dominator |
| --- | ---: | --- |
| `[[108,54,6]]`⋆ | 14 | `104-54-6` |
| `[[108,12,8]]`⋆ | 8 | `88-22-8` |
| `[[108,20,12]]`⋆ | 18 | `96-20-12` |
| `[[108,62,4]]`⋆ | 12 | `108-62-4` (same point) |
| `[[108,58,4]]` (Fig. 2) | 12 | `108-62-4` |
| `[[324,154,6]]`⋆ | 14 | `324-166-6` |
| `[[144,97,4]]`⋆ | 12 | `144-98-4` |
| `[[400,302,4]]`⋆ | 20 | `400-322-4` |
| `[[900,654,4]]`⋆ | 20 | inadmissible: `n > 700`, `w > 8` |
| `[[300,14,16]]`† | 6 | `254-14-16` |
| `[[300,56,18]]`† | 14 | `300-66-18` |
| `[[324,14,16]]`† | 6 | `254-14-16` |
| `[[300,104,10]]`‡ | 20 | `256-120-12` |
| `[[300,4,16]]`⋆ | 18 | `146-18-17` |
| `[[324,92,12]]`‡ | 20 | `264-94-12` |
| `[[144,20,8]]`‡ | 8 | `144-20-10` |
| `[[400,14,16]]`† | 6 | `254-14-16` |
| `[[900,20,24]]`† | 6 | `672-24-26` |
| `[[900,210,18]]`‡ | 18 | `840-214-20` |

The `†`/`‡` rows are multi-component (direct sums), which the verifier refuses
as a `construction` failure; the two `[[900,·]]` codes with `w > 8` exceed the
blocklength contract (`verify/qldpc_verify.py`, `admissible`: `n ≤ 700`, or
`n ≤ 1000` only at `w ≤ 8` and `d ≤ 40`). The paper's comparisons are against
the surface code on the same lattice, not against the board.

## What would reopen this

- The authors publish their check matrices, so the instances can be seeded and
  re-checked against the frontier; or
- a board-aware search over a *correctly specified* tile-placement space lands
  an undominated point. The region to try is the `unrestricted` cells at
  `n ∈ [100, 400]`, `w ∈ {6,8}`; below `w = 8` the frontier there is dense, so
  this is a long shot rather than a lead.

## Boundary of the claim

Sections 1 and 2 are computed, not cited: the baseline model and its `(n,k,d)`
are reproducible from the method above; the `d(tile) ≤ d(surface)` statement is
a proof for the symmetric-difference-of-stars family, confirmed numerically.
Section 4 is a `(n,k,d,w)` scan, not the trusted gate's verdict — the authority
is `verify/validate_candidate.py` (`research/kit/coordination.py gate`). Nothing
here claims any code in the paper is invalid or that its distances are wrong;
only that the parameters it reports are already matched or beaten here, and
that its construction is not specified tightly enough in the text to rebuild.
