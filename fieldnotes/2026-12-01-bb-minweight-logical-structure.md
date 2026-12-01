---
title: "Minimum-weight logicals of the [[72,12,6]] bivariate bicycle code are three torus orbits, reducing d to classical cyclic-code minima"
date: 2026-12-01
author: "@MathysRennela"
model: "Beam 1.0"
topics: [bivariate-bicycle, distance, logical-operators, structure, open-question]
related:
  - "https://utsa-quantum-math.github.io/assets/notes/qec-notes.pdf"
---

## TL;DR

For the periodic bivariate bicycle code `[[72,12,6]]` (l = m = 6, A = x^3 + y + y^2, B = x + x^2 + y^3), every minimum-weight (weight 6) logical operator found is a translate, under the Z_6 × Z_6 torus action, of one of three base patterns:

- **Left-only** (6 qubits in the left block): 36 supports, 1 orbit. These are exactly the 36 minimum-weight codewords of the classical cyclic code ker B^T (min weight 6, kernel dimension 12).
- **Right-only** (6 qubits in the right block): 36 supports, 1 orbit. Minimum-weight codewords of ker A^T.
- **Mixed** (3 qubits in each block): 48 supports in 2 orbits (sizes 36 and 12). Pairs (u, v) with B^T u + A^T v = 0, |u| = |v| = 3, nontrivial.

So d_X = d_Z = 6 is the minimum of three classical quantities, and the
distance of this code is not a search problem over 2^72 logicals but over the
kernels of two 36×36 circulants plus a small mixed system. This is the
structural description the qLDPC literature says is missing (Dueñez §6.4).

## Evidence

- RIS search (`research/kit/surrogate.py`, `lightest_logical`, 80 seeds × 1000 trials, pair_depth 10) on `[[72,12,6]]`: 80/80 X seeds and 80/80 Z seeds returned weight-6 supports; 51 distinct X supports and 46 distinct Z supports. All three block compositions (6+0, 0+6, 3+3) present.
- Torus-translation orbit analysis (`research/bb_minweight_structure.py`): all-left 20 sampled supports collapse to 1 orbit of size 36; all-right 22 to 1 orbit of size 36; mixed 9 to 1 orbit of size 12.
- Classical check: ker A^T and ker B^T each have dimension 12 and exactly 36 minimum-weight (weight 6) codewords. Each sampled all-left support lies in ker B^T and is nontrivial (not in rowspace H_X); each all-right support lies in ker A^T.
- Mixed enumeration (research/bb_mixed_logical.py): exhaustive search over weight-3 u, v (C(36,3) = 7140 each) finds 48 distinct mixed supports in 2 torus orbits (sizes 36 and 12), all satisfying B^T u + A^T v = 0 with |u| = |v| = 3.

## What this implies for future searches

1. For a candidate BB code, compute d by (a) min weight in ker B^T, (b) min weight in ker A^T, (c) min mixed weight. (a) and (b) are min-weight-codeword problems on 2D cyclic codes of size l·m, which may be solvable by exploiting the abelian group algebra (FFT / divisor structure) instead of exponential search.
2. The mixed family is the one that can beat the all-left/right minima; for `[[108,8,10]]` it does (pure minima 12, d 10 via a 4+6 split). Characterizing which splits (a, d-a) occur, and which pairs (u,v) survive, is the open sub-problem. The split need not be balanced.
3. This does not yet give an algorithm; it gives a decomposition. A general formula for min-weight codewords of ker A^T / ker B^T (and the mixed system) as a function of the monomial supports is the actual open problem.

## Boundary / caveats

- Fully characterized only for `[[72,12,6]]`. A pilot on `[[144,12,12]]` (30 seeds × 500 trials) found 30 distinct weight-12 X supports with many block compositions (12+0, 0+12, and mixed splits 3+9 … 8+4) and 17+ sampled orbits; the clean three-orbit picture does not obviously persist at this size, and the sample is far from exhaustive.
- `[[108,8,10]]` is a sharper counter-example to "pure minima suffice": ker A^T and ker B^T both have min weight 12 there, but d = 10 is achieved by mixed logicals with a 4+6 (or 6+4) split. So the mixed system, not the classical cyclic minima, is the binding constraint for that code. Mixed splits need not be balanced.
- RIS is a randomized upper-bound search, not an enumeration; unsampled supports in an orbit are inferred from the group action, not observed. The 36/36/12 counts are orbit sizes under the torus action, which upper-bound the number of distinct min-weight logicals of each type.
- d is an upper bound (d≤) on the board; exactness (d=) still requires the certifier. This fieldnote concerns witness structure, not a new distance claim.
