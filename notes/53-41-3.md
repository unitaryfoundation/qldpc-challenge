# [[53,41,3]] bilayer CSS code on 27 sites

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

The entry in #19730 fills 26 two-layer sites. I wanted to add one physical and one logical qubit while keeping the maximum check weight at 24 and the ideal projected diameter at the square root of 19. Appending a pair of nonzero columns breaks commutation. I rebuilt the columns and their pairing for the weight-9plus local-2d-bilayer cell.

Let r and s be the binary CSS check ranks with n at most 53, k at least 41 and distance at least three. A coordinate basis modulo the Z row space gives k+r distinct nonzero X labels. A collision or zero would give an undetected Z error outside the Z row space of weight at most two. Thus k+r is at most 2^r-1. Both ranks must be at least six, forcing r=s=6, n=53 and k=41. A nonzero linear functional vanishes on at most 31 of the 47 basis labels, so every nonidentity stabilizer weighs at least 16. Hence all 53 labels on each side are nonzero and distinct. The lightest 53 labels weigh 144 in total, forcing maximum row weight at least 24.

## What was searched

At this cap every row weighs 24. All labels of weights one to three must occur, along with twelve weight-four labels. Let U be the ten omitted nonzero six-bit labels and let V consist of their bitwise complements. A check weighs 22 plus the number of V labels with its bit. Thus V contains zero, the six unit vectors and three pairs partitioning the six bits. The fifteen choices differ only by bit permutations. This entry uses V = {0,1,2,4,8,16,32,5,40,18} on both sides.

There are 651 zero-sum triples of nonzero labels and 31 through each point. Exactly one triple lies wholly in U, since only the three pairs in V have XOR 63 together. Inclusion-exclusion leaves 651 - 310 + 45 - 1 = 385 triples per side. A mixed weight-three logical must use Y on a common triple. The two families here are disjoint, attaining the minimum of 770 weight-three logical Pauli errors up to phase at this cap.

I tested symmetric pairings under interchange of the upper and lower three bits. Seeds 533003 to 533006, 533020 to 533022 and 533030 to 533032 used 1800 permutations each. Solving the orientation equations gave 1,966,080 commuting matchings, 16,570 at the triple minimum. The best of these recovered 3792 doubles. Since all labels are distinct, a nonidentity stabilizer weighs at least 22. Each occupied double syndrome outside the single syndromes can thus correct exactly one double while preserving all single corrections.

### Matching under layout constraints

I chose the 27 triangular sites nearest each center on a 1/12 grid in a fundamental cell, including all ties. This gave 53 shapes up to translation and lattice symmetry. One site is singly occupied and the others double. Two groups with all cross distances above a target diameter must use disjoint label bits on each side. A group of t qubits needs at least ceil(log2(t+1)) bits. For squared diameter 16 this test left two shape and singleton combinations. A single-side SAT search with all 63 nonzero labels excluded both. The next triangular squared distance is 19. This argument only bounds the sampled shapes.

I chose eight shapes with few pairs exceeding squared distance 19, putting the singleton at a site with the most exclusions. For each of three bit orders I assigned the constrained sites by SAT and generated a pool of 256 orders by transpositions preserving the exclusions. For each of 900,000 samples per seed from 533300 to 533323, I chose two orders, permuted the interior, and solved 36 binary commutation equations for 26 pair orientations. Reversing one pair adds the outer product of its label differences. I kept seven distinct samples per stream from 21,243 commuting matchings.

I swapped Z columns on two, three or four disjoint pairs simultaneously, requiring a common X difference and Z differences summing to zero, or vice versa. These moves preserve commutation. I kept all far-pair exclusions. At the triple minimum I prioritized double recovery, then fewer weight-four logicals. Five rounds used 168, 12, 4, 2 and 3 starts with 24, 320, 2100, 11000 and 26000 state expansions per start at most. The corresponding best double counts were 3793, 3804, 3809, 3815 and 3816. A further 9400 expansions each from four leading states supplied alternatives for the layout search.

## Evidence trail

Stream 533321, zero-based sample 109002 and orientation word 65527658 led to this entry. The path took 114 two-pair, 83 three-pair and 31 four-pair moves. The weight-three count stayed at 770. Weight-four logicals fell from 11343 to 11258 and recoverable doubles rose from 3747 to 3816 out of 12402.

The X witness [7, 34, 37] and Z witness [27, 43, 46] survived 2,100,000 trials per side with seeds 533013 and 533014. I used the witnessed upper bounds for packaging. The nonzero distinct columns exclude undetected errors of weight one and two. Both witnesses are lighter than every nontrivial stabilizer. HiGHS and an independent SAT check agree on distance three.

## Dead ends

The compact layout with 11244 weight-four logicals and the same double recovery had one bridge in a projected check. Trying other shapes and boundary assignments did not remove it in the layouts tested. I chose a matching with 14 more weight-four logicals that allowed all checks to be connected by nearest neighbors with no bridges. A different matching reached 11219 but lost 26 double corrections. Optimality on these secondary metrics is open.

For the selected matrices all 89 placements including refinements from the perimeter assignments met the diameter and bridge criteria. The chosen route used seed 543204 with 21500 annealing moves and seed 543251 with 28500 refinement moves, then local descent. A six-decimal basis gave a slightly higher score but lost unit spacing when rounded to five places. The chosen basis passes unit spacing at three through ten places. Preserve all ten for routing.

## Tools

NumPy, Numba, PySAT, SciPy, the QEC Challenge kit and verifier. GPT-6 in Codex assisted with search, proofs, checks and writing.

## Reproduction

Use the two ordered decimal lists in the construction field of `codes/53-41-3.json`, with bit zero in row zero. Multiply each lattice row vector below by the matrix with rows (9498012322,3128996955) and (2039215310,9790018434), add (981178,444901), then divide both components by 10^10. Assign repeated sites to opposite layers.

```text
(3,-1) (-1,-1) (2,2) (3,0) (-1,2) (2,-1) (3,-1) (-2,0) (2,-2)
(-2,0) (0,-1) (0,3) (2,1) (0,0) (-2,3) (3,0) (-1,0) (-2,2)
(-1,-1) (-1,3) (1,-2) (0,-1) (1,1) (0,1) (0,0) (1,1) (0,2)
(-1,1) (2,-2) (-2,4) (1,-1) (-2,3) (2,1) (0,3) (2,-1) (1,0)
(1,0) (2,0) (1,-1) (1,2) (-1,1) (-2,1) (-2,2) (-1,0) (0,2)
(-1,2) (0,1) (2,0) (1,-2) (2,2) (-1,3) (-2,1) (1,2)
```

```sh
python verify/qldpc_verify.py codes/53-41-3.json
python verify/gate_changed.py --seed 533022 codes/53-41-3.json
python verify/gate_changed.py --seed 533023 codes/53-41-3.json
```
