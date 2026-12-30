# [[37,25,3]] bilayer CSS code with disjoint triple families

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

I asked if the twelve checks of weight fourteen used at [[36,24,3]] could encode one additional logical qubit with just one more physical qubit. For six independent rows per side, 37 distinct nonzero columns require 6 + 30 + 48 = 84 incidences on each side. This fills the budget exactly, forcing all six singleton labels, all fifteen pairs and sixteen triples. I counted physical Pauli representatives up to phase, excluding stabilizers.

## What was searched

Omitting four triples from the twenty possible ones must leave each row in eight triples, so each index occurs twice in the omitted set. Among the 75 balanced choices, 30 minimize the number of zero-XOR triples of columns. The minimum is 137. Count 15 singleton-singleton-pair triples, 48 singleton-pair-triple combinations, 20 triangles on pair labels and at least 54 triples consisting of two weight-three labels sharing two indices and their difference. The last bound comes from balancing 48 pair incidences over fifteen pairs.

I used twelve column orbits of length three and one fixed column under simultaneous rotation of two groups of three row indices. For each permutation I joined two blocks of six ternary shifts by the twelve cross parities involving X rows zero and three, including the fixed column. The others follow by rotation. NumPy default_rng streams at seeds 372503 through 372506 gave 1,800 permutations each. Counting repeated and symmetry-related matches, 869,529 assignments commuted and 252,246 had disjoint triple families.

The first commuting match had 280 weight-three and 2,581 weight-four logicals and corrected 2,626 of 5,994 double errors. Among disjoint matches I maximized the number of correctable doubles under ideal minimum-weight recovery, then minimized the weight-four count. Each double syndrome unused by a lighter error contributes one. Unordered pairs of doubles with equal syndromes count each weight-three logical six times and each weight-four logical three times. No stabilizer has weight at most four. The selected code has 274 weight-three and 2,545 weight-four logicals and corrects 2,704 doubles.

I tested 420 placements on two triangular patches with 19 sites each. The radius-two hexagon has just three pairs of sites at distance greater than the square root of thirteen. For the winning matching, 5 of 91 ordinary searches kept every check within the target diameter. I then initialized each opposite pair of corners with qubits sharing no check across the pair. I put the single vacancy at one corner. With this initialization 66 of 72 searches reached the diameter target. The step counts and temperatures differ between these two samples.

I penalized disconnection, bridges and long pairs and rewarded nearest-neighbor edges. I ran 60 refinements of ordinary starts and 40 of the corner starts. The selected placement began at seed 381021 with 18,000 attempted swaps. Swaps and three-cycles at seed 382037 with 24,000 attempts and local descent raised the nearest-neighbor edge count from 253 to 265, counting separately for each projected check. All twelve graphs stay connected after any one edge deletion.

## Evidence trail

One million surrogate trials per side found X [3,13,27] at seed 372513 and Z [16,21,33] at seed 372514. The submission records witness-backed upper bounds. Separate HiGHS MILP and SAT calculations give exact distance three on both sides. Each matrix has all six unit columns and no zero or repeated column. The two families of 137 zero-sum triples share none.

## Dead ends

Across 42 single-layer controls and 24 additional searches on the winner, no sampled assignment kept every check within diameter four. A six-decimal basis gave g = 0.035982710 but failed the spacing test at five decimals. The selected basis gives g = 0.035982081 and keeps unit spacing at every precision from three to ten decimal places. Keep ten to reproduce the routing graph. I tested two additional matchings at 36 starts and twelve refinements each. The lowest sampled weight-four count of 2,536 gave 2,701 correctable doubles and a layout with 280 projected edges. I make no claim of a global optimum over continuous coordinates.

## Tools

GPT-6 in Codex assisted with research, proof, code and writing. I used Python, NumPy, Numba, SciPy, the challenge kit, HiGHS and SAT. Local computations ran serially on one logical processor.

## Reproduction

Number bits from zero, with the low bit in row zero. Let R cycle bit positions (0,1,2) and (3,4,5) forward. Take representatives A = [1,3,8,9,10,12,24,13,14,25,26,28]. The winning stream is 372505, zero-based permutation index 1546. Set p = [10,8,0,3,1,6,11,9,4,2,5,7] and s = [1,1,0,0,1,1,2,1,0,1,0,0]. At qubit 3j+t use X label R^t A[j] and Z label R^(t+s[j]) A[p[j]]. Qubit 36 has label 7 on both sides.

Use the following indices in qubit order, with basis vectors (9789938620,2039117902) and (3129041405,9497894497) divided by ten billion. Coincident qubits go on separate layers.

```text
(0,-2) (2,0) (1,1) (1,0) (2,0) (0,-1) (0,2) (0,-2) (-2,0) (2,-2) (-2,2) (2,-2)
(-1,2) (1,-2) (0,0) (-1,0) (1,-1) (-2,1) (1,0) (-1,-1) (0,-1) (-1,-1) (-1,0) (-1,1)
(2,-1) (-2,1) (2,-1) (-2,0) (1,1) (0,2) (0,0) (-1,2) (1,-2) (0,1) (0,1) (1,-1) (-1,1)
```

```sh
python verify/qldpc_verify.py codes/37-25-3.json
python verify/gate_changed.py --seed 372522 codes/37-25-3.json
python verify/gate_changed.py --seed 372523 codes/37-25-3.json
```
