# [[52,40,3]] bilayer CSS code on 26 sites

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

The layout in #19716 leaves one site half occupied. Could I fill it and add a fortieth logical qubit while keeping the check diameter? Simply appending a pair of nonzero columns would break commutation. I searched for new labels and a new matching in the weight-9plus local-2d-bilayer cell.

For binary CSS codes with n at most 52, k at least 40 and distance at least three, write r and s for the two check ranks. Choose a coordinate basis modulo the Z row space. Its k+r X labels must be distinct and nonzero. A collision or zero would give an undetected Z error of weight at most two outside that space. Thus k+r is at most 2^r-1. Both ranks must be at least six, forcing r=s=6, n=52 and k=40. A nonzero linear functional vanishes on at most 31 of the 46 distinct basis labels, so no nonidentity stabilizer has weight below 15. Hence all 52 labels on each side are distinct and nonzero. The lightest 52 labels weigh 140 in total. At least one of six independent checks must weigh 24 or more.

## What was searched

Let U be the eleven omitted nonzero labels on one side and V their six-bit complements. Check weight equals 21 plus the number of V labels containing its bit. At cap 24, each bit occurs at most three times. I enumerated V by choosing whether to include zero, the two to six unit vectors present, and then successively larger remaining masks in order of weight and value, with total weight at most 18 and the six bit caps. Fewer unit vectors would exceed the total weight budget.

The 63 nonzero labels have 651 zero-sum triples with 31 through each label. Inclusion-exclusion leaves 365 minus the number of triples of V with XOR 63. The 160,309 feasible sets have 360 through 365 triples with counts 1170, 9135, 42325, 61680, 38640 and 7359. The 1170 minima form nine classes under bit permutations. This entry uses V = {0,1,2,3,8,9,16,24,36,38,52} on both sides. A mixed weight-three logical must use Y on a triple common to both sides. Disjoint index triples therefore attain the minimum of 720 weight-three logical Pauli errors up to phase at this cap.

I used symmetric pairings under exchange of the high and low three bits as controls. Seeds 523003 to 523006, 523020 to 523022 and 523030 to 523032 tested 3000 permutations each. Solving the orientation equations gave 1,671,168 commuting matchings, 4370 at the triple minimum. With all 52 labels distinct, any nontrivial stabilizer has weight at least 21. Thus each double syndrome outside the single syndromes can correct exactly one double while retaining all single corrections.

### Matching under layout constraints

I took the nearest 26 triangular lattice sites to centers on a 1/12 grid in a fundamental cell, including ties. This gave 68 shapes up to lattice symmetries and translations. Each site carries two qubits. Two groups with every cross distance exceeding the target must use disjoint label bits on each side. A group of t qubits needs at least ceil(log2(t+1)) bits. For squared diameter 16 this filter left one shape. A SAT search allowing all 63 nonzero labels on one side excluded it. This bound concerns only these patches.

For squared diameter 19, I used eight shapes and three minimizing label sets. I assigned the constrained sites on one side by SAT and generated a pool of 256 orders with transpositions preserving all exclusions. Seeds 523300 to 523323 each used 900,000 samples. I chose two orders, permuted the interior and solved all 36 binary commutation equations for the 26 pair orientations. Reversing a pair adds the outer product of its two label differences. I retained seven distinct samples per stream.

I then swapped Z columns on two, three or four disjoint pairs with a common X difference and Z differences summing to zero, or vice versa. These moves preserve commutation. I kept all distance exclusions. At the triple minimum I prioritized double recovery, breaking ties by the weight-four count. Four rounds used 168, 12, 4 and 2 starts, with budgets of 24, 320, 2100 and 11000 state expansions per start. The respective best recovery counts were 3799, 3811, 3842 and 3829. Restarts can follow different paths when the budget for four-pair moves changes.

## Evidence trail

Seed 523302, zero-based sample 273356 and orientation word 11969436 led to this entry. The selected path used 59 two-pair, 68 three-pair and 10 four-pair moves. Weight-three and weight-four counts dropped from 722 and 10439 to 720 and 10387. The recoverable doubles rose from 3743 to 3842 out of 11934.

The X witness [9, 27, 42] and Z witness [4, 16, 22] survived 2,100,000 trials per side with seeds 523013 and 523014. I reused the witnessed bounds for packaging. Distinct nonzero columns exclude undetected errors of weight one and two, and the witnesses are lighter than every nontrivial stabilizer. HiGHS and an independent SAT check agree on distance three.

## Dead ends

A different matching had 10355 weight-four logicals but recovered 32 fewer doubles. For the two tied leaders I tested 125 placements including refinements. Seed 528139 used 21500 annealing moves and pair descent. All projected checks are connected by nearest neighbors with no bridges, giving 482 edges summed over checks. Optimality for continuous coordinates is open.

A six-decimal basis gave a slightly higher local score but lost unit spacing after rounding to five places. The chosen basis preserves spacing at three through ten decimal places. Keep all ten for routing.

## Tools

NumPy, Numba, PySAT, SciPy, the QEC Challenge kit and verifier. GPT-6 in Codex assisted with search, checks and writing.

## Reproduction

Use the ordered decimal lists in the construction field of `codes/52-40-3.json` with bit zero in row zero. Multiply each lattice row vector below by the matrix with rows (9497904826,3129182630) and (2039000763,9790018177), add (788380,1867420), then divide both components by 10^10. Assign repeated sites to opposite layers.

```text
(2,1) (-1,-2) (3,-3) (3,-2) (2,-3) (2,-3) (-2,2) (-2,1) (-1,2)
(1,-3) (-2,0) (3,-1) (1,-2) (1,1) (-1,-2) (2,1) (-2,0) (3,-1)
(1,-1) (0,1) (2,-2) (2,-2) (0,0) (1,-2) (3,-2) (-1,-1) (0,2)
(-1,1) (0,2) (1,-3) (0,1) (1,-1) (1,1) (0,0) (0,-2) (1,0)
(-1,1) (-1,0) (1,0) (0,-1) (2,0) (2,-1) (-1,2) (0,-1) (2,-1)
(-1,-1) (0,-2) (-1,0) (-2,1) (3,-3) (-2,2) (2,0)
```

```sh
python verify/qldpc_verify.py codes/52-40-3.json
python verify/gate_changed.py --seed 523022 codes/52-40-3.json
python verify/gate_changed.py --seed 523023 codes/52-40-3.json
```
