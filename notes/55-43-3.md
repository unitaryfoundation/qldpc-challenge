# [[55,43,3]] bilayer CSS code on 28 sites

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

After #19740 filled 27 sites on both layers, I wanted to fit one more logical qubit at the same ideal projected check diameter. The extra site has just one qubit. I rebuilt both column sets and the matching for the weight-9plus local-2d-bilayer cell. Adding one pair of nonzero columns to the previous matrices would break commutation.

Let r and s be the binary CSS check ranks with n at most 55, k at least 43 and distance at least three. A coordinate basis modulo the Z row space gives k+r distinct nonzero X labels. A collision or zero would give an undetected Z error outside the Z row space of weight at most two. Thus k+r is at most 2^r-1. Both ranks must be at least six, forcing r=s=6, n=55 and k=43. A nonzero linear functional vanishes on at most 31 of the 49 basis labels, so every nonidentity stabilizer weighs at least 18. Hence all 55 labels on each side are nonzero and distinct. The lightest 55 labels weigh 152 in total, forcing maximum row weight at least 26.

## What was searched

Let U be the eight omitted nonzero six-bit labels and V their bitwise complements. A row weighs 24 plus the number of V labels with its bit. At cap 26 each bit occurs at most twice. I enumerated the eight-element sets by fixing the number of singletons, trying subsets in weight order subject to those six caps and accounting for bit permutations.

There are 651 zero-sum triples among all 63 labels and 31 through each point. Inclusion-exclusion leaves 651 - 8*31 + 28 = 431 triples minus the number of triples in V with XOR 63. Of 10406 labeled sets, 945 give 429 triples, 5781 give 430 and 3680 give 431. The 945 fall into nine classes under bit permutations. This entry uses V = {0,1,2,8,9,16,36,54} on both sides. A mixed weight-three logical must use Y on a common triple. The two families here are disjoint, attaining the minimum of 858 weight-three logical Pauli errors up to phase at this cap.

I tested two classes of symmetric pairings under interchange of the upper and lower three bits. Seeds 553003 to 553006, 553020 to 553022 and 553030 to 553032 used 1800 permutations each. Solving the orientation equations gave 3,014,656 commuting matchings, 4,164 at the triple minimum. The best of these recovered 3855 doubles. Distinct labels imply that a nonidentity stabilizer weighs at least 24. Each occupied double syndrome outside the single syndromes thus allows correction of exactly one double while preserving all single corrections.

### Matching under layout constraints

I chose the 28 triangular sites nearest each center on a 1/12 grid in a fundamental cell, including all ties. This gave 23 shapes up to translation and lattice symmetry. Two groups with all cross distances above a target diameter must use disjoint label bits on each side. A group of t qubits needs at least ceil(log2(t+1)) bits. For squared diameter 16 this test excluded every singleton placement in all 23 shapes. The next triangular squared distance is 19. This bound only applies to the sampled shapes.

I chose thirteen shapes with few pairs exceeding squared distance 19, putting the singleton at a site with the most exclusions. A SAT solver found boundary assignments for three label choices on five shapes. I generated pools of 256 orders by transpositions preserving the exclusions. For 1,200,000 samples per seed from 553300 to 553314, I chose two orders, permuted the interior, and solved 36 binary commutation equations for 27 pair orientations. Reversing one pair adds the outer product of its label differences. I kept ten distinct samples per stream from 35,505 commuting matchings.

I swapped Z columns on two, three or four disjoint pairs simultaneously, requiring a common X difference and Z differences summing to zero, or vice versa. These moves preserve commutation. I kept all far-pair exclusions. At the triple minimum I prioritized double recovery, then fewer weight-four logicals. Five rounds used 150, 3, 3, 2 and 3 starts with 24, 320, 2100, 11000 and 26000 state expansions per start at most. The best double counts were 3853, 3865, 3867, 3870 and 3872. A further 9400 expansions each from four leading states raised this to 3874. I then tried 11200 more expansions each from three distinct leaders.

## Evidence trail

Stream 553302, zero-based sample 169306 and orientation word 4957062 led to this entry. The path took 166 two-pair, 158 three-pair and 32 four-pair moves. Weight-three logicals fell from 860 to 858, weight-four logicals from 13209 to 13144 and recoverable doubles rose from 3830 to 3874 out of 13365.

The X witness [24, 27, 51] and Z witness [2, 7, 29] survived 2,100,000 trials per side with seeds 553013 and 553014. I used the witnessed upper bounds for packaging. The nonzero distinct columns exclude undetected errors of weight one and two. Both witnesses are lighter than every nontrivial stabilizer. HiGHS and an independent SAT check agree on distance three.

## Dead ends

A matching with 13099 weight-four logicals and the same compact geometry lost 30 double corrections. The final three search starts did not improve on 3874. Optimality on these secondary metrics is open.

For the chosen matrices the only bridge-free result in 16 layouts without preplacement had squared lattice diameter 28. All 89 perimeter-based trials including refinements reached 19 without bridges. The chosen route used seed 556001 with 21500 annealing moves and local descent. A six-decimal basis gave a slightly higher score but lost unit spacing when rounded to five places. The chosen basis passes unit spacing at three through ten places. Preserve all ten for routing.

## Tools

NumPy, Numba, PySAT, SciPy, the QEC Challenge kit and verifier. GPT-6 in Codex assisted with search, proofs, checks and writing.

## Reproduction

Use the two ordered decimal lists in the construction field of `codes/55-43-3.json`, with bit zero in row zero. Multiply each lattice row vector below by the matrix with rows (9498000859,3129047733) and (2039165603,9790033895), add (997805,60124), then divide both components by 10^10. Assign repeated sites to opposite layers.

```text
(-2,0) (-2,3) (3,0) (2,-1) (3,-2) (0,-2) (0,3) (-1,3) (-2,0) (-2,2) (0,3)
(3,-1) (-1,2) (2,1) (3,0) (2,-3) (1,0) (0,-2) (-2,3) (-1,-1) (1,-1) (1,-2)
(-1,0) (-1,-1) (-1,1) (1,-2) (3,-2) (0,2) (1,1) (1,2) (-2,1) (2,1) (1,0)
(3,-1) (1,1) (-1,2) (0,0) (2,-2) (0,-1) (0,0) (0,1) (1,-1) (2,0) (2,-1)
(0,2) (-2,2) (1,2) (-2,1) (2,0) (-1,1) (0,-1) (-1,0) (2,-2) (-1,3) (0,1)
```

```sh
python verify/qldpc_verify.py codes/55-43-3.json
python verify/gate_changed.py --seed 553022 codes/55-43-3.json
python verify/gate_changed.py --seed 553023 codes/55-43-3.json
```
