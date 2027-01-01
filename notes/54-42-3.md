# [[54,42,3]] bilayer CSS code on 27 sites

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

The code in #19731 uses only one layer on the last of its 27 sites. Can all sites carry two qubits at the same ideal projected diameter, with one more logical qubit? I rebuilt the columns and their pairing in the weight-9plus local-2d-bilayer cell. A single added pair of nonzero columns would break commutation.

Let r and s be the binary CSS check ranks with n at most 54, k at least 42 and distance at least three. A coordinate basis modulo the Z row space gives k+r distinct nonzero X labels. A collision or zero would give an undetected Z error outside the Z row space of weight at most two. Thus k+r is at most 2^r-1. Both ranks must be at least six, forcing r=s=6, n=54 and k=42. A nonzero linear functional vanishes on at most 31 of the 48 basis labels, so every nonidentity stabilizer weighs at least 17. Hence all 54 labels on each side are nonzero and distinct. The lightest 54 labels weigh 148 in total, forcing maximum row weight at least 25.

## What was searched

Let U be the nine omitted nonzero six-bit labels and V their bitwise complements. A row weighs 23 plus the number of V labels with its bit. At cap 25 each bit occurs at most twice. I enumerated the nine-element sets by fixing the number of singletons, trying subsets in weight order subject to those six caps and accounting for bit permutations.

There are 651 zero-sum triples among all 63 labels and 31 through each point. Inclusion-exclusion leaves 651 - 9*31 + 36 = 408 triples minus the number of triples in V with XOR 63. Of 925 labeled sets, 75 give 406 triples, 535 give 407 and 315 give 408. The 75 fall into two classes of sizes 15 and 60. This entry uses V = {0,1,2,4,7,8,16,40,48} from the second class on both sides. A mixed weight-three logical must use Y on a common triple. The two families here are disjoint, attaining the minimum of 812 weight-three logical Pauli errors up to phase at this cap.

I tested symmetric pairings in the first class under interchange of the upper and lower three bits. Seeds 543003 to 543006, 543020 to 543022 and 543030 to 543032 used 1800 permutations each. Solving the orientation equations gave 2,031,616 commuting matchings, 8,504 at the triple minimum. The best of these recovered 3816 doubles. Distinct labels imply that a nonidentity stabilizer weighs at least 23. Each occupied double syndrome outside the single syndromes thus allows correction of exactly one double while preserving all single corrections.

### Matching under layout constraints

I chose the 27 triangular sites nearest each center on a 1/12 grid in a fundamental cell, including all ties. This gave 53 shapes up to translation and lattice symmetry. Both layers are full. Two groups with all cross distances above a target diameter must use disjoint label bits on each side. A group of t qubits needs at least ceil(log2(t+1)) bits. For squared diameter 16 this test excluded all 53 shapes. The next triangular squared distance is 19. This bound only applies to the sampled shapes.

I chose eight shapes with few pairs exceeding squared distance 19. A SAT solver found boundary assignments for three label choices on five shapes. I generated pools of 256 orders by transpositions preserving the exclusions. For each of 1,250,000 samples per seed from 543300 to 543314, I chose two orders, permuted the interior, and solved 36 binary commutation equations for 27 pair orientations. Reversing a pair adds the outer product of its label differences. I kept ten distinct samples per stream from 37,565 commuting matchings.

I swapped Z columns on two, three or four disjoint pairs simultaneously, requiring a common X difference and Z differences summing to zero, or vice versa. These moves preserve commutation. I kept all far-pair exclusions. At the triple minimum I prioritized double recovery, then fewer weight-four logicals. Five rounds used 150, 12, 4, 2 and 3 starts with 24, 320, 2100, 11000 and 26000 state expansions per start at most. The best double counts were 3832, 3843, 3846, 3847 and 3849. A further 9400 expansions each from four leading states supplied alternatives for the layout search.

## Evidence trail

Stream 543308, zero-based sample 633231 and orientation word 120893170 led to this entry. The path took 97 two-pair, 114 three-pair and 13 four-pair moves. Weight-three logicals fell from 815 to 812, weight-four logicals from 12225 to 12176 and recoverable doubles rose from 3804 to 3849 out of 12879.

The X witness [4, 9, 41] and Z witness [5, 44, 50] survived 2,100,000 trials per side with seeds 543013 and 543014. I used the witnessed upper bounds for packaging. The nonzero distinct columns exclude undetected errors of weight one and two. Both witnesses are lighter than every nontrivial stabilizer. HiGHS and an independent SAT check agree on distance three.

## Dead ends

A matching with 12165 weight-four logicals and the same double recovery kept at least one bridge across 75 compact layout trials including refinements. I chose a matching with 11 more weight-four logicals that connects all checks via nearest neighbors without bridges. A different matching reached 12134 but lost 16 double corrections. Optimality on these secondary metrics is open.

For the selected matrices all 89 placements including refinements from the perimeter assignments met the diameter and bridge criteria. The chosen route used seed 548027 with 21500 annealing moves and seed 548051 with 28500 refinement moves, then local descent. A six-decimal basis gave a slightly higher score but lost unit spacing when rounded to five places. The chosen basis passes unit spacing at three through ten places. Preserve all ten for routing.

## Tools

NumPy, Numba, PySAT, SciPy, the QEC Challenge kit and verifier. GPT-6 in Codex assisted with search, proofs, checks and writing.

## Reproduction

Use the two ordered decimal lists in the construction field of `codes/54-42-3.json`, with bit zero in row zero. Multiply each lattice row vector below by the matrix with rows (9497914970,3129148645) and (2039035266,9790009969), add (827799,1960791), then divide both components by 10^10. Assign repeated sites to opposite layers.

```text
(-1,3) (3,-1) (1,2) (2,-3) (-2,1) (2,-1) (0,2) (-2,0) (-2,0)
(3,-2) (0,1) (2,-3) (1,-2) (3,-2) (-2,3) (-2,3) (-1,1) (0,0)
(0,-2) (1,1) (-1,0) (-1,-1) (-1,-1) (-1,2) (1,-1) (0,-2) (1,-2)
(0,-1) (1,0) (0,3) (-1,3) (0,3) (1,2) (2,0) (1,-1) (3,-1)
(-1,2) (2,-2) (2,-1) (-2,1) (-1,0) (1,0) (-1,1) (2,-2) (-2,2)
(-2,2) (1,1) (2,0) (2,1) (0,1) (2,1) (0,-1) (0,2) (0,0)
```

```sh
python verify/qldpc_verify.py codes/54-42-3.json
python verify/gate_changed.py --seed 543022 codes/54-42-3.json
python verify/gate_changed.py --seed 543023 codes/54-42-3.json
```
