# [[57,45,3]] bilayer CSS code on 29 sites

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

The 56-qubit code in #19761 fills both layers at all 28 sites. Adding a single nonzero column on each side breaks commutation. I rebuilt the matching for 29 sites with one singly occupied site. I sought the lightest possible checks, then disjoint triple families and good double-error recovery at a compact diameter in the weight-9plus local-2d-bilayer cell.

For binary CSS codes with n at most 57, k at least 45 and distance at least three, let the check ranks be r and s. Choose a basis of coordinate vectors modulo the Z row space. Its k+r X labels must be distinct and nonzero. Otherwise one or two coordinates would give an undetected logical Z. So k+r is at most 2^r-1. Both ranks must be at least six, forcing r=s=6, n=57 and k=45. A nonzero functional vanishes on at most 31 of the 51 basis labels. Thus every nonidentity stabilizer weighs at least 20, forcing all 57 columns on each side to be nonzero and distinct. This in turn raises the stabilizer bound to 26.

## What was searched

The 57 lightest distinct nonzero six-bit labels have total weight 161. Hence the maximum check weight must be at least 27. I took the 56 labels of weights one through four and the all-ones label. Their sum of weights is 162 and every row weighs 27.

At cap 27 each bit occurs in at least five of the six omitted nonzero labels on either side. Their sets of zero positions are pairwise disjoint with at most one empty. No three of these sets can cover all six bits, so no three omitted labels sum to zero. There are 651 zero-sum triples in the full set with 31 through each point. Inclusion-exclusion leaves 651 - 6*31 + 15 = 480 triples per side. An undetected weight-three error with both binary components nonzero must be a Y triple on a common support. Disjoint families attain the lower bound of 960 weight-three logical Paulis up to phase.

Exchanging the upper and lower three bits gives 25 label pairs and seven fixed labels. I sampled 1800 permutations for each of seeds 573003 to 573006, 573020 to 573022 and 573030 to 573032 and solved for the pair orientations. Of 2,359,296 commuting matchings, 2976 reached the observed minimum of 961. The best of these recovered 3880 doubles while preserving all single corrections.

### Matching with boundary constraints

I took the nearest 29 triangular sites to each center on a 1/12 grid in a fundamental cell, including all choices at ties. I found 12 shapes up to lattice symmetry and translation. For each possible singly occupied site, groups separated by more than the target diameter need disjoint label bits. A group of t qubits needs at least ceil(log2(t+1)) bits. This excluded squared diameter 16 on all 12 shapes. At squared diameter 19, a SAT search assigned distinct labels from this column set to boundary slots with disjoint bits across all distant pairs. None of the 348 cases admitted an assignment. This test concerns the sampled shapes and this column set.

At squared diameter 21, I used three feasible shapes and three orders of the labels. I generated pools of 257 boundary orders by transpositions preserving the exclusions. Each of seeds 573300 to 573317 used 1,350,000 samples. I chose two orders, shuffled the free interior on one side and solved 36 commutation equations for 28 pair orientations. A reversal adds the outer product of the label differences. The single slot contributes a fixed term. From 94,403 commuting matchings I kept ten distinct samples per stream.

I swapped Z columns on two, three or four disjoint pairs at once, with equal X differences and Z differences summing to zero, or vice versa. These moves preserve commutation. I retained the far-pair exclusions and sought 960 triples, then more correctable doubles and fewer weight-four logicals. Five stages had 180, 12, 4, 2 and 3 starts with up to 24, 320, 2100, 11000 and 15500 expansions per start. The best double counts were 3897, 3905, 3910, 3912 and 3912.

## Evidence trail

Seed 573316, zero-based sample 476167 and orientation word 70432606 gave the starting point. The selected path used 104 two-pair, 152 three-pair and 29 four-pair moves. Weight-three logicals fell from 961 to 960, weight-four logicals from 15217 to 15190 and recoverable doubles rose from 3859 to 3912 of 14364. Each distinct double syndrome outside the 171 single syndromes lets us correct one double, since all nonidentity stabilizers weigh at least 26.

The X witness [1, 24, 41] and Z witness [10, 39, 54] survived 2,100,000 trials per side with seeds 573013 and 573014. I used the witnessed upper bounds for packaging. The distinct nonzero labels exclude undetected errors of weight one or two. HiGHS and independent SAT checks agree on distance three.

## Dead ends

A compact alternative with 15147 weight-four logicals lost 18 double corrections. An extra 5200 expansions from each of four leading states, then 6200 from each of three distinct leaders, did not improve on 3912. Optimality for these secondary metrics remains open.

The best bridge-free layout from 16 runs without preplacement had ideal squared diameter 25. All 188 perimeter-based runs including refinements reached 21 without bridges. The chosen layout used 21500 annealing steps with seed 576103 then 28500 with seed 576151, with local descent. A six-decimal basis gave a slightly higher geometry score but failed unit spacing upon rounding to five places. The chosen coordinates pass the spacing test at three through ten places. Preserve all ten for routing.

## Tools

NumPy, Numba, PySAT, SciPy, the QEC Challenge kit and verifier. GPT-6 in Codex assisted with search, proofs, checks and writing.

## Reproduction

Use the ordered decimal columns in the construction field of `codes/57-45-3.json` with bit zero in row zero. Multiply each lattice row vector below by the matrix with rows (9498000859,3129047733) and (2039165603,9790033895), add (997805,60124), then divide by 10^10. Repeated sites occupy opposite layers.

```text
(0,-1) (2,-1) (-2,2) (-1,-1) (1,-2) (1,0) (2,-2) (-1,2)
(0,1) (0,-1) (1,1) (0,-2) (-1,3) (3,-2) (1,-1) (-2,1)
(2,-2) (2,0) (-2,1) (2,-1) (1,2) (1,-3) (-1,-1) (2,1)
(-1,1) (-1,0) (0,2) (3,-1) (0,0) (0,1) (-2,3) (2,-3)
(3,0) (1,-2) (3,-1) (0,2) (-1,0) (1,-1) (0,-2) (3,-2)
(2,1) (-2,2) (-2,3) (-1,-2) (1,1) (1,2) (2,-3) (-2,0)
(1,-3) (-1,3) (3,0) (-1,2) (1,0) (-2,0) (2,0) (-1,1)
(0,0)
```

```sh
python verify/qldpc_verify.py codes/57-45-3.json
python verify/gate_changed.py --seed 573022 codes/57-45-3.json
python verify/gate_changed.py --seed 573023 codes/57-45-3.json
```
