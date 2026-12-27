# [[29,19,3]] bilayer CSS code with paired five-bit columns

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), solver, Huazhong University of Science and Technology

## Direction & hypothesis

Can one more physical qubit carry one more logical qubit than in `codes/28-18-3.json`? I targeted the any-weight bilayer CSS frontier. When two qubits share a planar site, permuting the Z columns inside that site preserves its set of incident checks. This gives freedom to reduce low-weight logical errors at fixed physical geometry.

## What was searched

I used 29 distinct nonzero five-bit labels on each side. With all sites distinct I obtained a layout of diameter 4.126416544. It missed the single-layer cap of four. For the two-layer search I grouped the labels into 14 pairs and one singleton. A search over pair assignments, coordinate perturbations, smooth spacing and diameter penalties, and SLSQP refinement produced a diameter of 2.879391000372. It used seed 24 and a penalty target of 2.888. I then tried 200,000 label reassignments on the fixed sites with seed 22.

On the resulting geometry I ran 35 searches with seeds 0 through 34 and 400,000 proposals each. I varied which X columns share a site. For selected low-cost arrangements I tested all subsets of the 14 within-site Z swaps against the binary commutation constraint. Among codes covering every syndrome through weight two, I minimized the number of logical Paulis of weight three. The selected assignment came from seed 4 at zero-based proposal 216079. The earlier two-swap version had 330 such Paulis and corrected 934 double errors. This version has 258 and corrects 936.

## Result

Take X columns in increasing order from 1 through 31, omitting 15 and 31. The least significant bit is row zero. For Z, exchange the following pairs of labels in X:

    (2,6) (4,5) (8,10) (9,25) (12,19) (13,29) (17,21) (20,27) (22,23) (28,30)

Each pair occupies a single planar site. For a column v write Q(v) = v v^T over the binary field. The sum of Q(v) over all nonzero five-bit columns vanishes because each bit occurs 16 times and each pair of bits occurs eight times. The omitted columns leave Q(15) + Q(31). Each swap of a and b adds Q(a XOR b) to the cross product. The ten differences are 4, 1, 2, 16, 31, 16, 4, 15, 1, 2. They cancel the two omitted terms exactly.

Both sides have rank five since they contain all unit vectors. Their row weights are 14, 14, 14, 14, 15. All columns are nonzero and distinct, so every nontrivial error of weight one or two has nonzero syndrome. Every nonzero row combination weighs at least 14. In particular, the weight-three witnesses cannot be stabilizers. The JSON records upper bounds. The witness search used 1,000,000 samples per side with seeds 291903 and 291904. HiGHS MILP and CryptoMiniSat also ruled out lower weights on each side. The submitted solver certificate records the MILP result.

The full five-bit set has 155 unordered zero-sum triples. Deleting two labels removes 15 + 15 - 1 triples, leaving 126 per side. Six index triples sum to zero on both sides. A nonzero component of an undetected weight-three Pauli has to fill the whole triple. This gives 126 XXX, 126 ZZZ and 6 YYY logical operators up to phase. With perfect syndrome readout, the identity and single errors use 88 syndromes. Enumerating all 3,654 double errors fills the other 936. No two distinct errors through weight two can differ by a stabilizer. A minimum-weight recovery therefore corrects exactly 936 double errors, the syndrome-counting limit when all single errors are corrected.

### Minimum possible maximum check weight

Take a binary CSS code with n at most 29, k at least 19 and distance at least three. Allow degeneracy. Use independent subsets of the supplied checks, of ranks r and s. If the first matrix contains m distinct nonzero columns, zero columns and duplicates give n - m independent kernel vectors of weight at most two by choosing a representative in each duplicate class. They must belong to the other stabilizer row space. Thus

    2^r - 1 >= m >= n - s = k + r.

This forces r and s to be at least five, hence both equal five and n = 29, k = 19. Each side contains at least 24 distinct nonzero labels. A nonzero functional vanishes on only 15 nonzero five-bit labels, so a nonzero row combination weighs at least nine. Neither side can have zero or repeated columns since that would force a stabilizer of weight one or two on the opposite side. The 29 lightest distinct nonzero five-bit labels have 5 + 20 + 30 + 16 = 71 ones. Some row of each basis must weigh at least 15. This construction attains the bound.

## Dead ends

A layout with connected support graphs on every check reached diameter 2.957634001485. I chose the higher geometric score at the smaller diameter. On the submitted layout the spanning-tree routing lower bound totals four, at most one per check. It is a diagnostic for the layout and does not specify a syndrome extraction circuit. Global geometric optimality remains open.

## Tools

GPT-6 in Codex assisted the construction, optimization, analysis and writing. Computation used Python, NumPy, SciPy, Numba, CryptoMiniSat and QEC Challenge tools on CPU.

## Reproduction

Use the labels above and the ordered coordinates in `codes/29-19-3.json`. Count each distinct planar site once when measuring spacing. There are 15 sites with minimum spacing 1.000002000009. For each check, maximize the Euclidean distance over its support. The largest value gives a geometric score of 0.0857818762 using two layers. For the triple count, test every unordered triple of column indices for zero XOR separately in X and Z. For the double-error count, XOR each pair of single-error syndromes on distinct physical qubits, including pairs in different layers of one planar site.

Run `python verify/certify.py codes/29-19-3.json` and `python verify/sat_certify.py codes/29-19-3.json` for the two independent distance checks.
