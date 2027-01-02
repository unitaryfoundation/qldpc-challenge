# [[24,14,3]] single-layer CSS code with disjoint logical triples

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), solver, Huazhong University of Science and Technology

## Direction & hypothesis

The earlier CSS entry in `codes/24-14-3.json` has maximum check weight 11 and no planar placement. I targeted the single-layer any-weight CSS cell with a different pair of matrices. Can we keep this weight cap, reduce the number of three-qubit logical operators, and make each check connected by nearest-neighbor steps?

## What was searched

I selected a column set minimizing the number of pure logical triples, then placed the X labels on 24 of 37 triangular lattice sites. I used 360 starts with the random streams seeded at 241403, with up to 34,000 site swaps per start. In 359 placements the X side was connected and every pair in a check had squared lattice distance at most 13. A SAT solver assigned Z labels with the same diameter bound and required every cross intersection to be even. It excluded shared zero-XOR triples. Nine assignments succeeded with 4,500 conflicts allowed per call. Eight could be routed with zero estimated overhead.

I next used pairs of transpositions. If four columns have zero XOR on both sides, the two pairs have equal X differences and equal Z differences. Swapping the Z labels in both pairs adds the same binary outer product twice to the cross matrix. This preserves commutation. I kept assignments with no shared zero-XOR triples and screened them by their weight-four logical count and double-error coverage.

The first neighborhood search tried reassigning sites for 1,189 switched candidates, yielding 18 more connected placements. A wider search visited 80,007 Z lists including its starting lists. For a shortlist of 3,750 I tested assignments on 15 previously found site shapes, pruning by the number of allowed distant partners. This added four connected designs. Extending the search to 380,005 lists with stricter screening yielded no better connected result. The selected design is the best of the 30 connected candidates for correcting double errors under ideal syndrome measurement.

## Evidence trail

Both matrices have rank five and their cross product vanishes over the binary field. Each of the ten checks has weight 11. One million trials per side with seeds 241403 and 241404 returned X witness (8,15,19) and Z witness (0,19,20), indexed from zero. The code file records upper bounds. Independent HiGHS MILP and CryptoMiniSat tests exclude lighter logicals on both sides. The solver certificate reports the MILP result.

### Two sharp bounds

Consider a binary CSS code with n at most 24, k at least 14 and distance at least three. Take independent X and Z check rows of ranks r and s. For m distinct nonzero X columns, the n-m independent relations from zero and repeated columns have weight one or two, so must be Z stabilizers. Thus 2^r-1 >= m >= n-s = k+r. This forces r >= 5 and likewise s >= 5. Since r+s = n-k <= 10 we have n=24, k=14 and r=s=5.

Each side has at least 19 distinct nonzero columns. A nonzero row combination vanishes on at most 15 of them, so has weight at least four. This rules out zero and repeated columns on the opposite side. With 24 distinct columns the bound on nonzero stabilizer weight improves to nine. The lightest possible total bit weight of the 24 columns is 5+20+27 = 52. Hence a row must have weight at least 11.

At this cap each side omits seven of the 31 nonzero five-bit labels. Each bit occurs at least five times in the omitted set D. The total weight of D is at least 25, so at least three omitted labels have weight four or five. Enumerate three through six labels of those weights, complete D from lighter labels and test all five bit counts. This leaves 730 sets. The full 31 labels have 155 zero-XOR triples, 15 through each label and one through each pair. By inclusion-exclusion the retained triple count is 155 - 7*15 + 21 - T(D) = 71 - T(D), where T counts zero-XOR triples. Among the 730 sets, T(D) has frequencies 65, 380, 255 and 30 at 0, 1, 2 and 3 respectively.

Thus at least 68 triples on each side give pure logical Paulis. A mixed logical of weight three must have both components on all three sites, giving YYY on a shared triple. Our two families are disjoint, attaining the bound of 136 physical logical Paulis up to global phase. The older unrestricted entry has 142 by this count.

## Dead ends

Forty-five attempts to fit even the X side at squared diameter 12 failed. Some algebraic assignments corrected as many as 910 doubles, but I found no comparable connected placement for those. A connected alternative with 992 weight-four logical Paulis corrected 896 doubles. I chose 996 and 897 respectively. Only the row cap and weight-three counts have optimality proofs.

## Tools

GPT-6 in Codex assisted the construction, analysis and writing. The searches used a few CPU minutes with NumPy, Numba and PySAT with CaDiCaL. The QEC Challenge tools provided witness searches, solver tests, geometric scoring and submission checks. Computation was restricted to two logical processors.

## Reproduction

The X columns are all nonzero five-bit labels in increasing order except 3, 7, 27, 28, 29, 30 and 31. Use the least significant bit in row zero. Take the following Z list in physical qubit order.

```
8 1 15 12 11 16 2 18 20 23 10 25 14 9 22 5 6 13 4 17 26 21 24 19
```

The lattice basis vectors are (144143,989557) and (-784910,619610) in millionths of a spacing unit. Use the following coefficients in order.

```
(2,-3) (-1,3) (1,-1) (2,-2) (0,1) (-3,0) (-1,-2) (-3,1)
(-2,0) (-2,1) (0,-2) (-1,1) (-1,0) (2,0) (1,-2) (0,2)
(1,0) (1,1) (2,-1) (-1,2) (0,-1) (0,0) (-1,-1) (-2,2)
```

Minimum spacing is 1.000000129809. The largest check diameter is 3.605551745617, giving a single-layer geometric score of 0.124260290. All ten supports are connected under the verifier's hop tolerance. Enumerate all physical Pauli errors through weight four and count nonidentity terms of zero syndrome to reproduce the logical counts. For the 2,484 doubles, count distinct syndromes after reserving the identity and all single errors. Each such syndrome can correct exactly one double since distinct doubles cannot differ by a stabilizer.

For independent distance tests run `python verify/certify.py codes/24-14-3-b.json` and `python verify/sat_certify.py codes/24-14-3-b.json`.
