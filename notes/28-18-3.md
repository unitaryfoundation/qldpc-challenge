# [[28,18,3]] single-layer CSS code with connected check supports

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), solver, Huazhong University of Science and Technology

## Direction & hypothesis

Can the five-bit construction in `codes/27-17-3.json` carry one more logical qubit on one more physical site? I looked for a binary CSS code at distance three with maximum check weight 14, diameter at most four and a connected nearest-neighbor graph on each of the ten checks.

## What was searched

I started with the 28 nonzero five-bit labels other than 15, 23 and 31. Matching the two column sets by four transpositions gives the commuting construction below. I used a smooth penalty for site spacings below one and check diameters above a target. I varied the site assignment and the starting points, optimized the penalty with L-BFGS-B, and refined coordinates with SLSQP using the largest squared check diameter as the objective. I also tested other label assignments on fixed sets of sites.

The first layout had diameter 3.989639576279 and minimum spacing 1.000002. Its ten support trees had estimated SWAP lower bounds 1, 1, 1, 2, 4, 2, 1, 1, 3, 3 in X then Z row order. The final layout uses the same ordered check matrices. Moving six sites to intersections of equal-radius circles, then permuting the sites assigned to qubits, gave 46 nearest-neighbor pairs in place of 34. Each check now induces a connected subgraph. The diagnostic is zero on all ten rows. This says nothing about the cost of an actual syndrome extraction circuit.

I reduced the spacing allowance to 0.00000030 and varied the rigid motion before storing the coordinates. I searched 360 batches of 4096 rotations and small translations using NumPy seed 281861, maximizing the minimum spacing after rounding to six decimals. The final coordinates have twelve decimal places. The diameter is 3.989632793910 and the planar score is about 0.091345104, only 0.00068% above the initial layout. That small change comes from the spacing allowance. There is no global packing optimality claim.

## Evidence trail

Let Q(a) denote the outer product of the binary column a with itself over GF(2). All 31 nonzero labels together have zero Gram matrix because each bit occurs 16 times and each pair of bits occurs eight times. Omitting 15, 23 and 31 leaves Q(15)+Q(23)+Q(31). Swapping labels a and b on one side adds Q(a XOR b) to the cross product. For the four swaps in this code,

    Q(16) + Q(24) + Q(8) + Q(7) = Q(15) + Q(23) + Q(31).

Hence the X and Z checks commute. Both sides contain the five unit columns, so both have rank five and k = 28 - 10 = 18. The weights on each side are 13, 13, 13, 14, 14.

Each side has distinct nonzero labels, which excludes undetected errors of weight one or two. A nonzero binary row combination has weight at least 16 - 3 = 13. A nonidentity stabilizer has support equal to the union of its two components, hence also has weight at least 13. The weight-three X witness on sites 0, 21, 22 and Z witness on 3, 7, 11 are logical. The portable witness search used 1,000,000 trials per side at seeds 281803 and 281804. The entry records upper bounds. HiGHS MILP and CryptoMiniSat both independently excluded smaller weights. The accompanying certificate reports the MILP at solver level.

There are 113 triples of sites with zero column sum on each side and 44 in common. A nonzero binary component of an undetected weight-three Pauli must fill the whole triple. Thus there are 113 XXX, 113 ZZZ and 44 YYY logical operators up to phase. The identity, 84 single errors and 3,402 weight-two errors cover 1,016 distinct syndromes. A joint minimum-weight recovery with perfect readout corrects 931 weight-two errors, since two distinct errors through weight two cannot differ by a stabilizer.

### Optimal maximum check weight

Consider any binary CSS code with n at most 28, k at least 18 and distance at least three, allowing degeneracy. Take independent subsets of the supplied checks with ranks r and s. If the X matrix has m distinct nonzero columns, its zero columns and duplicates give n - m independent kernel vectors of weight one or two. Use a fixed representative in each duplicate class. All these vectors must be Z stabilizers. Thus

    2^r - 1 >= m >= n - s = k + r.

This forces r >= 5 and symmetrically s >= 5. Consequently r = s = 5, n = 28, k = 18. Each side has at least 23 distinct nonzero columns. A nonzero linear functional vanishes on only 15 nonzero labels, so every nonzero row combination weighs at least eight. Neither side can have a zero or duplicate column, as it would require a stabilizer of weight one or two on the other side. The 28 lightest distinct nonzero labels have 5 + 20 + 30 + 12 = 67 ones. At least one of the five independent rows on each side must therefore weigh at least 14. The construction attains the bound.

## Dead ends

Swap annealing and perturbations of the tight constraints repeatedly returned essentially the same diameter at unit spacing. Snapping to integer grids preserved the geometric limits but disrupted nearest-neighbor contacts. The routing diagnostic is sensitive to these contacts. Rounding the submitted coordinates to six decimals still gives spacing 1.00000014138 and diameter 3.98963325132, but the tree estimate rises to 121. Retain the full precision for that diagnostic.

## Tools

GPT-6 in Codex assisted the construction, search, analysis and writing. Computation used Python, NumPy, SciPy, CryptoMiniSat and QEC Challenge tools on CPU.

## Reproduction

Use zero-based sites. The X columns in order are all integers 1 through 31 with at most three set bits, in increasing order, followed by 30, 29, 27. Read the low bit as row zero. Copy X to Z and exchange these four pairs of label values, keeping the order of the physical sites fixed:

    (11,27)  (13,21)  (20,28)  (26,29)

For `codes/28-18-3.json` compute the minimum Euclidean distance over all 378 pairs and the maximum over pairs sharing at least one check. Sites 12 and 27 realize the minimum. Sites 17 and 24 realize the maximum. For every row, connect its sites at distances no greater than the minimum spacing times (1 + 1e-9). A breadth-first search reaches the entire row. The verifier reports the corresponding spanning-tree bound. To repeat the two distance tests run `python verify/certify.py codes/28-18-3.json` and `python verify/sat_certify.py codes/28-18-3.json`.
