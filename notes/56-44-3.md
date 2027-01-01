# [[56,44,3]] bilayer CSS code on 28 sites

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

The previous code in #19759 leaves a single vacancy on 28 two-layer sites. Can I fill it, add one logical qubit, and keep the ideal projected check diameter and maximum weight? A single new pair of nonzero columns would break commutation. I rebuilt the columns and their matching in the weight-9plus local-2d-bilayer cell.

Let r and s be the binary CSS check ranks with n at most 56, k at least 44 and distance at least three. A coordinate basis modulo the Z row space gives k+r distinct nonzero X labels. A collision or zero would give an undetected Z error outside the Z row space of weight at most two. Thus k+r is at most 2^r-1. Both ranks must be at least six, forcing r=s=6, n=56 and k=44. A nonzero linear functional vanishes on at most 31 of the 50 basis labels, so every nonidentity stabilizer weighs at least 19. Hence all 56 labels on each side are nonzero and distinct.

## What was searched

There are exactly 56 six-bit labels of weights one to four. Their weights sum to 156, forcing maximum row weight at least 26. At cap 26 every row must weigh 26 and every one of those labels must occur. The remaining choice is the matching between the two sides.

An unordered pair of distinct nonzero labels determines a unique zero-sum triple. The full set has 651 triples and 31 through each point. The seven omitted labels of weights five and six contain no complete triple, since any two sum to a label of weight one or two. Inclusion-exclusion gives 651 - 7*31 + 21 = 455 triples per side. A mixed weight-three logical must use Y on a common triple. The two families here are disjoint, attaining the minimum of 910 weight-three logical Pauli errors up to phase at this cap.

I first paired labels symmetrically under interchange of the upper and lower three bits. There are six fixed labels and 25 pairs. Seeds 563003 to 563006, 563020 to 563022 and 563030 to 563032 used 1800 permutations each. Solving the orientation equations gave 1,835,008 commuting matchings. The lowest weight-three count was 911, with 6456 occurrences. At that count the best recovery covered 3857 doubles. Distinct labels imply that a nonidentity stabilizer weighs at least 25. Each occupied double syndrome outside the single syndromes thus allows correction of exactly one double while preserving all single corrections.

### Matching under layout constraints

I chose the 28 triangular sites nearest each center on a 1/12 grid in a fundamental cell, including all ties. This gave 23 shapes up to translation and lattice symmetry. Both layers are full. Two groups with all cross distances above a target diameter must use disjoint label bits on each side. A group of t qubits needs at least ceil(log2(t+1)) bits. For squared diameter 16 this test excluded all 23 shapes. The next triangular squared distance is 19. This bound only applies to the sampled shapes.

I chose sixteen shapes with few pairs exceeding squared distance 19. A SAT solver returned boundary assignments for three orders of the labels on two shapes. I generated pools of 256 orders by transpositions preserving the exclusions. For 1,350,000 samples per seed from 563300 to 563317, I chose two orders, permuted the interior, and solved 36 binary commutation equations for 28 pair orientations. Reversing one pair adds the outer product of its label differences. I kept ten distinct samples per stream from 102,016 commuting matchings.

I swapped Z columns on two, three or four disjoint pairs simultaneously, requiring a common X difference and Z differences summing to zero, or vice versa. These moves preserve commutation. I kept all far-pair exclusions. At the triple minimum I prioritized double recovery, then fewer weight-four logicals. Five rounds used 180, 5, 4, 2 and 3 starts with 24, 320, 2100, 11000 and 26000 state expansions per start at most. The best double counts were 3861, 3871, 3874, 3878 and 3880. A further 9400 expansions each from four leading states raised this to 3884. I then tried 11200 more expansions each from three distinct leaders.

## Evidence trail

Stream 563302, zero-based sample 391105 and orientation word 9847659 led to this entry. The path took 321 two-pair, 311 three-pair and 24 four-pair moves. Weight-three logicals fell from 912 to 910, weight-four logicals from 14220 to 14185 and recoverable doubles rose from 3838 to 3884 out of 13860.

The X witness [15, 23, 40] and Z witness [32, 47, 52] survived 2,100,000 trials per side with seeds 563013 and 563014. I used the witnessed upper bounds for packaging. The nonzero distinct columns exclude undetected errors of weight one and two. Both witnesses are lighter than every nontrivial stabilizer. HiGHS and an independent SAT check agree on distance three.

## Dead ends

A matching with 14125 weight-four logicals lost 14 double corrections. In twelve compact placement trials including refinements I did not find a bridge-free layout for it. Three more search starts did not improve on 3884 doubles. Optimality on these secondary metrics is open.

For the selected matrices the best bridge-free layout in 16 trials without preplacement had squared lattice diameter 21. All 89 perimeter-based trials including refinements reached 19 without bridges. The chosen route used seed 566020 with 21500 annealing moves and local descent. A six-decimal basis gave a slightly higher score but lost unit spacing when rounded to five places. The chosen basis passes unit spacing at three through ten places. Preserve all ten for routing.

## Tools

NumPy, Numba, PySAT, SciPy, the QEC Challenge kit and verifier. GPT-6 in Codex assisted with search, proofs, checks and writing.

## Reproduction

Use the two ordered decimal lists in the construction field of `codes/56-44-3.json`, with bit zero in row zero. Multiply each lattice row vector below by the matrix with rows (9498000859,3129047733) and (2039165603,9790033895), add (997805,60124), then divide both components by 10^10. Assign repeated sites to opposite layers.

```text
(2,-1) (-1,0) (0,0) (0,2) (1,1) (2,0) (3,-1) (3,-2)
(0,0) (1,0) (1,-1) (0,-1) (1,0) (1,-1) (-1,2) (1,-2)
(0,-1) (1,-2) (1,2) (0,-2) (1,2) (0,-2) (-2,2) (-1,2)
(2,0) (-2,1) (0,1) (0,1) (2,-2) (-1,1) (3,-2) (3,-1)
(0,2) (1,1) (-1,0) (-1,3) (2,1) (-1,-1) (3,0) (-1,-1)
(0,3) (2,-3) (3,0) (2,-3) (-2,2) (-2,0) (-2,3) (-1,3)
(0,3) (-2,0) (-2,1) (-2,3) (2,-1) (2,1) (2,-2) (-1,1)
```

```sh
python verify/qldpc_verify.py codes/56-44-3.json
python verify/gate_changed.py --seed 563022 codes/56-44-3.json
python verify/gate_changed.py --seed 563023 codes/56-44-3.json
```
