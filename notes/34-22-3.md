# [[34,22,3]] bilayer CSS code with disjoint triple families

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

Starting from the [[33,21,3]] bilayer point, I asked if one more physical qubit could encode one more logical qubit while keeping the same number of weight-three logical Paulis. I count physical representatives up to phase, excluding stabilizers. With six independent checks per side, 34 distinct nonzero columns require at least 6 + 30 + 39 = 75 incidences per side. Thus a row must reach weight thirteen. The extra three available incidences per side let us improve the low-weight spectrum.

## What was searched

I enumerated unordered sets of 34 distinct nonzero six-bit labels under a row cap of thirteen. Begin with all singletons and pairs. Deleting a label of weight b below three or adding one above three costs |b − 3| against the baseline of 75. Enumerate changes of total cost at most three up to row permutations (49 cases before testing row weights), then complete each set with weight-three labels in all possible ways. Count unordered triples of labels with XOR zero. The respective minimum counts at 75, 76, 77 and 78 incidences are 107, 104, 102 and 98. I used the last case on both sides.

I matched eleven column orbits of length three and a fixed column under simultaneous rotation of two groups of three bits. Given a permutation of the long orbits, I joined the first five ternary shifts against the final six on the twelve cross parities involving X rows zero and three, including the fixed column. These constraints generate all 36 cross parities by rotation. NumPy default_rng seeds 342203 through 342206 gave 6,000 permutations each. Counting repeated and symmetry-related matches, 1,031,706 assignments commuted and 427,611 had disjoint triple families.

Among disjoint matches I prioritized the number of double errors corrected under ideal minimum-weight recovery. Each syndrome unused by lighter errors contributes one if attained by a double. Counting unordered pairs of distinct double errors with equal syndromes gives six per weight-three logical and three per weight-four logical. The selected code has no stabilizer of weight at most four. The first matching corrected 2,464 of 5,049 doubles and had 1,874 weight-four logicals. The selected one corrects 2,569 and has 1,814. Both have 196 weight-three logicals.

I compared 675 two-layer placements across three triangular patches of 17 sites and 156 more placements of the selected matching. I penalized disconnected projected checks, bridges and long pairs and rewarded nearest-neighbor edges. Of 144 refinements using swaps and three-cycles I chose seed 349100 with 16,000 attempts and local descent, starting from seed 346100 with 22,000 attempts. This increased nearest-neighbor edges from 259 to 263, counting separately per projected check. All twelve graphs remain connected after any one edge deletion.

## Evidence trail

One million surrogate trials per side found X [14,22,26] at seed 342213 and Z [14,16,19] at seed 342214. The submission records witness-backed upper bounds. Separate HiGHS MILP and SAT calculations give exact distance three on both sides. Each matrix has all six unit columns and no zero or repeated column. The two families of 98 zero-sum triples share none.

## Dead ends

Across 45 single-layer controls and 24 additional searches on the winner, no sampled assignment kept every check within diameter four. A six-decimal basis gave g = 0.034458736 but failed the spacing test at five decimals. The selected basis gives g = 0.034458134 and keeps unit spacing at every precision from three to ten decimal places. Keep ten to reproduce the routing graph. A matching with only 1,787 weight-four logicals corrected 2,533 doubles. I make no claim of a global optimum over continuous coordinates.

## Tools

GPT-6 in Codex assisted with research, proof, code and writing. I used Python, NumPy, Numba, SciPy, the challenge kit, HiGHS and SAT. Local computations ran serially on one logical processor.

## Reproduction

Number bits from zero, with the low bit in row zero. Let R cycle bit positions (0,1,2) and (3,4,5) forward. Take representatives A = [1,8,3,9,10,12,24,25,26,28,15]. The winning stream is 342203, zero-based permutation index 5959. Set p = [4,2,0,3,9,5,1,6,8,10,7] and s = [1,2,1,2,0,2,2,0,1,0,0]. At qubit 3j+t use X label R^t A[j] and Z label R^(t+s[j]) A[p[j]]. Qubit 33 has label 7 on both sides.

Use the following indices in qubit order, with basis vectors (9789938620,2039117902) and (3129041405,9497894497) divided by ten billion. Coincident qubits go on separate layers.

```text
(2,-2) (-2,2) (-2,2) (-2,0) (0,1) (0,0) (-1,2) (0,-2) (1,1) (1,-2) (-2,1)
(1,-2) (2,-1) (-1,1) (-1,-1) (-2,1) (1,1) (2,-1) (0,-2) (1,0) (2,-2) (1,-1)
(0,-1) (-1,0) (-1,-1) (-1,2) (-1,1) (0,-1) (-1,0) (1,-1) (0,0) (-2,0) (0,1) (1,0)
```

```sh
python verify/qldpc_verify.py codes/34-22-3.json
python verify/gate_changed.py --seed 342222 codes/34-22-3.json
python verify/gate_changed.py --seed 342223 codes/34-22-3.json
```
