# [[51,39,3]] bilayer CSS code on 26 sites

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

The entry in #19684 fills all 25 sites. Adding one physical qubit at the same redundancy would encode a 39th logical qubit and needs a 26th site. I looked for a new pairing of two sets of six-bit columns in the weight-9plus local-2d-bilayer cell. Appending a single nonzero column on each side would break commutation.

The rank and weight constraints are tight. For a binary CSS code with n at most 51, k at least 39 and distance at least three, call the ranks r and s. Select a coordinate basis modulo the Z row space. Its k+r X labels must be distinct and nonzero, since a violation gives an undetected Z error of weight at most two outside that space. Thus k+r is at most 2^r-1. Both ranks must be at least six, forcing r=s=6, n=51 and k=39. A nonzero linear functional vanishes on at most 31 of the 45 distinct basis labels, so no nonidentity stabilizer has weight below 14. Hence all 51 labels on either side are distinct and nonzero. The lightest 51 labels weigh 136 in total. This requires a maximum row weight of at least 23.

## What was searched

Let U be the twelve omitted nonzero labels on one side. Form V by taking their bitwise complements in six bits. A check has weight 20 plus the number of V labels containing its bit, so each bit occurs at most three times. I enumerated V by taking zero or one empty set, four to six singletons and the remaining subsets of sizes two through four, keeping total weight at most 18 and applying the six caps. Larger subsets would make the total exceed 18.

The 63 nonzero labels have 651 zero-sum triples, with 31 through each point. By inclusion-exclusion, the selected set has 345 minus the number of triples of V with XOR 63. The 8,317 feasible sets have 341 through 345 triples with counts 450, 2280, 3225, 2160 and 202. The 450 minimizers give three classes under permutations of the six bits. For both sides of this entry V is {0,1,2,4,8,16,32,7,56,3,24,36}. A mixed weight-three logical must be YYY on a common triple. Our two triple families are disjoint, so this gives the minimum of 682 logical Pauli errors of weight three up to phase at check cap 23.

I first paired labels symmetrically under interchange of the high and low three bits. Seeds 513003 through 513006, 513020 through 513022 and 513030 through 513032 tested 6,500 permutations each. I solved the binary orientation equations, producing 1,835,008 commuting matchings, including 1,636 at the triple minimum. I ranked solutions by the number of double errors corrected while preserving all single corrections, then by the weight-four count. Since all 51 columns are distinct, every nontrivial stabilizer weighs at least 20. Each nonzero double syndrome outside the single syndromes can serve one double.

### Matching under layout constraints

I used the nearest 26 triangular lattice sites to centers on a 1/12 grid in a fundamental cell, including ties. There were 68 shapes up to translations and lattice symmetries. With one single site, the others double, a shared check cannot occur across a pair farther apart than the target diameter. Groups of t qubits on one side of such an exclusion need at least ceil(log2(t+1)) bits. Filtering by this bound left 91 shape and singleton combinations at squared diameter 16. A SAT search with all 63 nonzero labels on one side ruled them out. This result only concerns these patches.

For squared diameter 19 I tested eight shape and singleton combinations with each of the three column classes. I filled the constrained sites on one side by SAT and generated a pool of 256 orders by transpositions preserving all exclusions. Seeds 513300 through 513323 each used 900,000 matching samples. For each sample I chose two orders, permuted the interior and solved 36 binary commutation equations for 25 pair orientations. Reversing one pair adds the outer product of its two label differences. I kept seven distinct samples per stream.

I then transposed Z columns on two, three or four disjoint pairs at once, requiring a common X difference and Z differences summing to zero, or vice versa. Each operation preserves commutation. I retained the far-pair exclusions. Successive rounds used 168, 12, 4, 3 and 2 starts, expanding at most 24, 320, 2100, 7500 and 17000 states per start. The best double correction counts were 3740, 3752, 3757, 3765 and 3766.

## Evidence trail

Stream 513321, zero-based sample 538118, orientation word 9407119 led to this submission. The path uses 126 double-pair, 155 triple-pair and 32 four-pair moves. The weight-three count fell from 685 to 682 and the weight-four count from 9607 to 9584. The double recovery count rose from 3700 to 3766 out of 11475.

The X witness [1, 8, 16] and Z witness [10, 27, 48] survived 2,100,000 trials per side with seeds 513013 and 513014. I reused those witnessed upper bounds for packaging. Distinct nonzero columns exclude weight one and two, and the two weight-three witnesses are outside the stabilizer. HiGHS and an independent SAT check agree on distance three.

## Dead ends

Without the diameter constraint, mixing pairs from the symmetric search reached 3784 double corrections. Its best archived layout had squared lattice diameter 21. The submitted design trades 18 of those corrections for squared diameter 19. I tested 64 annealing starts plus three refinements for this matrix. Seed 518043 used 21500 moves and pair descent. Every projected check is connected by nearest neighbors without bridges, with 454 edges summed over checks. Continuous layout optimality is open.

A six-decimal basis increased the local score slightly but lost unit spacing when rounded to five decimals. The chosen basis passes spacing checks at three through ten decimals. Preserve all ten for routing.

## Tools

NumPy, Numba, PySAT, SciPy, the QEC Challenge kit and verifier. GPT-6 in Codex assisted with the search, checks and writing.

## Reproduction

Use the two ordered decimal lists in the construction field of `codes/51-39-3.json`, with bit zero in row zero. Multiply each lattice row vector below by the matrix with rows (9497904826,3129182630) and (2039000763,9790018177), add (788380,1867420), then divide both components by 10^10. Assign repeated sites to opposite layers.

```text
(-1,-2) (3,-3) (-1,-2) (2,1) (-2,0) (2,1) (3,-2) (-2,2) (-2,0)
(3,-1) (2,-1) (3,-1) (3,-3) (0,-1) (1,1) (-1,-1) (0,2) (1,-3)
(1,0) (0,-2) (1,-1) (2,0) (2,-2) (2,-1) (-1,0) (0,0) (-1,2)
(1,-2) (-1,1) (2,0) (2,-3) (1,1) (2,-2) (1,0) (0,2) (1,-3)
(1,-2) (-1,1) (3,-2) (1,-1) (-2,1) (-1,0) (-1,-1) (-2,1) (0,-1)
(-1,2) (2,-3) (0,1) (0,0) (0,1) (0,-2)
```

```sh
python verify/qldpc_verify.py codes/51-39-3.json
python verify/gate_changed.py --seed 513022 codes/51-39-3.json
python verify/gate_changed.py --seed 513023 codes/51-39-3.json
```
