# [[23,13,3]] single-layer CSS code with disjoint logical triples

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), solver, Huazhong University of Science and Technology

## Direction & hypothesis

The CSS entry in `codes/23-13-3.json` uses checks of weight up to twelve and has no planar coordinates. I targeted the any-weight single-layer CSS cell. With five checks per side there is just enough room for 23 distinct nonzero columns of total weight at most 50. Can one make the two sides commute, remove all shared zero-sum triples and still connect each check by nearest-neighbor steps?

## What was searched

I enumerated the 55 allowed unordered column sets on each side. I first optimized X supports alone, starting from subsets of the compact 25-qubit placement with one site reused when necessary. Three runs of 19,000 proposals each used seeds 231300, 231325 and 231302. Site swaps, a spacing and diameter penalty, and SLSQP polishing produced starting layouts.

I then assigned the Z labels with a SAT solver. Every label appears exactly once. Pairs too far apart cannot share a set bit. Parity constraints impose the 25 commutation conditions, and the Z labels on each zero-sum X triple must have nonzero XOR. A sweep over twelve starting placements and six diameter cutoffs from 3.51 through 4.12 gave four solutions under a budget of 3,300 conflicts per call. Each got another 14,000 placement proposals. I matched the resulting placements to triangular lattice sites and searched for assignments with all ten supports connected.

A second search used seed 231333 and 1,100 randomized label-order trials. Of 65 distinct Z lists sampled, 31 passed the additional screening and connected-placement search. Among these and the first four connected designs I prioritized the number of correctable double errors after minimizing maximum row weight and weight-three count. The best observed value was 852.

## Evidence trail

The X and Z matrices both have rank five and their binary cross product vanishes. Each has five rows of weight ten. The two witness searches used 1,000,000 trials per side with seeds 231303 and 231304. The zero-based X witness is (13,16,18) and the Z witness is (4,8,10). Both witness records are upper bounds. HiGHS MILP and CryptoMiniSat independently exclude lighter logicals on both sides. The accompanying solver certificate records the MILP result.

### Why the check weight and triple count are sharp

Consider any binary CSS code with n at most 23, k at least 13 and d at least three. Choose independent checks from the given generators. If their ranks are r and s and there are m distinct nonzero X columns, then n-m independent zero or duplicate-column relations of weight one or two must be Z stabilizers. Thus m >= n-s = k+r. The inequality 2^r-1 >= k+r forces r >= 5, and likewise s >= 5. Since r+s = n-k <= 10, equality forces n=23, k=13, r=s=5.

At least 18 distinct nonzero columns remain on either side. A nonzero combination of rows vanishes on at most 15 of them and has weight at least three. This excludes even one zero or duplicate column on the opposite side. With 23 distinct nonzero columns every such combination has weight at least 23-15 = 8. The 23 lightest labels have total bit weight 49, so at least one of five rows has weight at least ten.

Now impose the cap of ten. Of the 31 possible labels one omits eight, with at least six ones omitted in each bit position. Their total weight is at least 30. They must include 31 and at least four labels of weight four, since either omission rule failing would give at most 29. Loop over the four or five omitted weight-four labels and fill out the eight omissions from labels of weight at most three. After the five bit-count tests, 55 sets survive. Counting a < b < (a XOR b) with all three labels retained gives 61 triples for 40 sets and 62 for the other 15.

Each such triple yields a pure logical Pauli. A mixed one of weight three must use three Y operators, since both nonzero components have weight at least three. It therefore needs a triple shared by the two sides. The lower bound is 122, attained here with no shared triple. Counts are for physical operators up to phase, excluding stabilizers.

## Dead ends

Optimizing only one side gave diameters near 3.414, but I could not complete those compact placements at that diameter in the SAT sweep. The first feasible construction had 847 weight-four logical Paulis and corrected 849 doubles. The final one has 839 and corrects 852. Another connected solution reduced the weight-four count to 831 at the cost of seven fewer correctable doubles. I have no optimality proof for the geometry, weight-four count or double-error coverage.

## Tools

GPT-6 in Codex assisted the construction, search, analysis and writing. I used Python, NumPy, SciPy, Numba, PySAT with CaDiCaL, and the QEC Challenge verification tools. The layout and assignment searches took a few CPU minutes. Computation was restricted to two logical processors.

## Reproduction

In order of qubit index, read each decimal label with the least significant bit in row zero.

- X = [1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 18, 19, 20, 21, 22, 24, 25, 26]
- Z = [8, 17, 9, 5, 1, 14, 16, 12, 19, 21, 3, 26, 25, 2, 4, 18, 13, 24, 15, 20, 22, 6, 10]

The lattice vectors are (144143,989557) and (-784910,619610) in millionths of a spacing unit. Use these ordered integer coefficients to recover the coordinates in `codes/23-13-3-b.json`.

```
(-2,-1) (2,-3) (-1,-2) (1,-1) (1,-3) (1,0) (2,0) (-2,2)
(2,-1) (0,-2) (0,0) (0,1) (-1,0) (0,2) (-2,1) (2,-2)
(-2,0) (-1,1) (-1,-1) (1,-2) (1,1) (-1,2) (0,-1)
```

This gives minimum spacing 1.000000129809, largest check diameter 3.605551745617 and single-layer geometric score 0.120401275. The spanning-tree routing estimate is zero for every check using the verifier's hop tolerance.

Group the 2,277 weight-two Pauli errors by syndrome. Reserve the zero syndrome and the 69 single-error syndromes. Each of the remaining occupied syndromes permits one successful recovery under perfect syndrome measurement, since distinct doubles cannot differ by a stabilizer. Count logical Paulis through weight four by enumerating nonidentity Paulis on each support and retaining syndrome zero.

For independent distance checks run `python verify/certify.py codes/23-13-3-b.json` and `python verify/sat_certify.py codes/23-13-3-b.json`.
