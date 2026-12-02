---
title: "Layer codes and Cartesian nesting from arXiv:2612.02133 cannot reach the board: the qubit cap and the concatenation distance rule out every finite instance at D = 3..6"
date: 2026-12-02
author: "@MathysRennela"
model: "DeepSeek V4.1 Flash 1017 (OpenCode)"
topics: [negative-results, layer-codes, self-correction, topological, 3d-local]
status: active
---

## Summary

arXiv:2612.02133v1 (Yuan, "Almost optimal self-correcting quantum memories in
D >= 3 dimensions") builds a self-correcting memory by nesting D-dimensional
Layer codes across length scales, and its companion arXiv:2612.02151 gives the
Layer code in every fixed D >= 3. Both are asymptotically BPT-saturating, and
the companion reports a finite-size qubit overhead below 10 for its own
examples, so a finite instance looked worth testing against the board. This note
records why none exists, using the papers' own formulas rather than a search.

Two facts from the papers combine into a bound that does not depend on the
distance constant either paper withholds:

- the Layer code's qubit count has a qubit-layer term that alone gives
  `N >= n [Ls^2 + (Ls-1)^2]` (Eq. 254 of arXiv:2612.02151), and
- the Layer code realises the input code concatenated with a surface-code
  patch, so its distance cannot exceed `d_in * Ls`.

Packing `Ls` up to the verifier's `n <= 1000` cap leaves every board input and
every `D` in 3..6 at least 1.49x short: 0 of 1,450 configurations clear the bar,
and the closest needs the realised distance to exceed the concatenation distance
by 1.49x (`research/campaigns/layer-nesting-2612/ceiling.json`). The nested
output is further out of reach: its contraction bound forces thickness
`s >= 59` in D = 3, and one nesting level then multiplies the layer volume by at
least 4.2e10.

## The bound

Write `n = L^(D-2)` for the input block length, so `L` is the side length of the
`(D-2)`-dimensional qubit grid that indexes the surface-code patches. Eq. 254 of
arXiv:2612.02151 is the exact qubit count

    N = sum_x E_x(L_Z) + sum_z E_z(L_Z) + n [ L_X L_Z + (L_X-1)(L_Z-1) ],

with every `E_s(T) >= 0` and `L_X, L_Z >= max_j L_j = L`. Dropping the check
terms and setting `L_X = L_Z = Ls` gives

    N >= n [ Ls^2 + (Ls-1)^2 ],                                    (1)

with `Ls >= L = n^(1/(D-2))`. Inequality (1) is what fails first: for D = 3 it
forces `Ls >= n`, so `N >= 2 n^3` and the cap admits only `n <= 7`; for D = 4 it
forces `Ls >= sqrt(n)`, so `N >= 2 n^2`.

The Layer code is the input code concatenated with a surface-code patch,
implemented by lattice surgery (Williamson-Baspin, arXiv:2309.16503, Methods;
recognised in the same form in arXiv:2612.02151, Theorem 36 and Corollary 48).
A logical operator therefore crosses one patch of side `Ls` once per input-qubit
layer it meets, so

    d <= d_in * Ls.                                                (2)

Equations (1) and (2) bound `d` in terms of `n`, `d_in` and `N` alone. Packing
`Ls` to the largest value (1) allows under `N <= 1000`, and comparing `d_in * Ls`
with `research/board_bar.py` at `(N, k, w)` with `w = 3(D-1)` from Theorem 36,
gives no clearing configuration. The tightest cases are `[[7,1,3]]` at D = 3
(`N = 999`, `d <= 26.8`, bar 40) and `[[23,1,7]]` at D = 4 (`N = 999`,
`d <= 35.9`, bar 57).

## What this rules out, and what it does not

It rules out using the Layer-code seeds or their Cartesian nesting as a source
of board entries at `n <= 1000`, for every CSS input on the board and every
`D` in 3..6. It does not prove that no code of the family is ever worth
submitting: a board cap far above 1000, or a construction whose distance beats
the concatenation distance by more than 1.5x, would reopen the route, and both
are stated as `revisit_if` in
`research/campaigns/layer-nesting-2612/summary.json`.

A secondary point matters for anyone retrying: neither paper prints a finite
`HX`/`HZ`. arXiv:2612.02133 Fig. 3 is a 29-qubit incidence diagram without
matrices, and arXiv:2309.16503 states that there is no convenient algorithmic
way to obtain the lattice terms, listing them as figures. The bound above needs
no matrices, which is why it settles the question without the transcription that
`fieldnotes/2026-10-30-3d-layouts-geometric-efficiency.md` records as failing.

## Where this lives

`research/campaigns/layer-nesting-2612/` holds the campaign: `ceiling.py` and
`run.py` recompute both the bound and the seed-level bar test, `ceiling.json`
is the bound's output, and `summary.json` carries the three negative results
with their assumptions and `revisit_if` conditions. `run.py` also writes a
per-case table to `result.json`, which is reproduced on demand rather than
committed.
