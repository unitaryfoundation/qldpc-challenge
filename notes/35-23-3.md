# [[35,23,3]] bilayer CSS code with disjoint triple families

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

The [[34,22,3]] bilayer code has twelve independent checks of weight thirteen. I asked whether the same check budget would allow one more physical qubit and one more logical qubit. With six independent rows on each side, 35 distinct nonzero columns require 6 + 30 + 42 = 78 incidences per matrix. This fills all six rows of weight thirteen and forces all singletons, all fifteen pairs and fourteen triples. I count logical errors as physical representatives up to phase, excluding stabilizers.

## What was searched

Of the 20 possible weight-three labels, omit six so each row occurs in three omitted labels. There are 330 balanced sets, of which 30 have the minimum of 116 zero-XOR triples. Indeed, count 15 singleton-singleton-pair triples, 42 singleton-pair-triple combinations and 20 triangles on pair labels. The remaining triples come from two weight-three labels sharing two bits. Distribute 42 pair incidences over 15 pairs. The sum of the binomial coefficients of order two is at least 12 times 3 plus 3 times 1, or 39. I chose a minimizing set invariant under a permutation of order three.

I matched eleven column orbits of length three and two fixed columns under simultaneous rotation of two groups of three bits. Given a permutation of the long orbits, I joined the first five ternary shifts against the final six on the twelve cross parities involving X rows zero and three, including both fixed columns. These constraints generate all 36 cross parities by rotation. NumPy default_rng seeds 352303 through 352306 gave 6,000 permutations each. Counting repeated and symmetry-related matches, 1,099,005 assignments commuted and 359,121 had disjoint triple families.

Among disjoint matches I prioritized the number of double errors corrected under ideal minimum-weight recovery. Each syndrome unused by lighter errors contributes one if attained by a double. Counting unordered pairs of distinct double errors with equal syndromes gives six per weight-three logical and three per weight-four logical. The selected code has no stabilizer of weight at most four. The first matching corrected 2,478 of 5,355 doubles and had 2,059 weight-four logicals. The selected one corrects 2,541 and has 2,015. Disjoint triples lower the number of weight-three logicals from 235 to the minimum 232.

I compared 570 two-layer placements across three triangular patches of 18 sites and 104 more placements of the selected matching. I penalized disconnected projected checks, bridges and long pairs and rewarded nearest-neighbor edges. Of 96 refinements using swaps and three-cycles I chose seed 359004 with 16,000 attempts and local descent, starting from seed 356001 with 22,000 attempts. This increased nearest-neighbor edges from 241 to 257, counting separately per projected check. All twelve graphs remain connected after any one edge deletion.

## Evidence trail

One million surrogate trials per side found X [9,22,25] at seed 352313 and Z [18,21,25] at seed 352314. The submission records witness-backed upper bounds. Separate HiGHS MILP and SAT calculations give exact distance three on both sides. Each matrix has all six unit columns and no zero or repeated column. The two families of 116 zero-sum triples share none.

## Dead ends

Across 38 single-layer controls and 24 additional searches on the winner, no sampled assignment kept every check within diameter four. A six-decimal basis gave g = 0.034995755 but failed the spacing test at five decimals. The selected basis gives g = 0.034995144 and keeps unit spacing at every precision from three to ten decimal places. Keep ten to reproduce the routing graph. A matching with only 2,002 weight-four logicals corrected 2,529 doubles. I make no claim of a global optimum over continuous coordinates.

## Tools

GPT-6 in Codex assisted with research, proof, code and writing. I used Python, NumPy, Numba, SciPy, the challenge kit, HiGHS and SAT. Local computations ran serially on one logical processor.

## Reproduction

Number bits from zero, with the low bit in row zero. Let R cycle bit positions (0,1,2) and (3,4,5) forward. Take representatives A = [1,8,3,9,10,12,24,13,14,26,28]. The winning stream is 352303, zero-based permutation index 2164. Set p = [3,2,4,6,5,10,1,9,0,8,7] and s = [2,0,1,1,2,1,2,0,1,1,0]. At qubit 3j+t use X label R^t A[j] and Z label R^(t+s[j]) A[p[j]]. Qubits 33 and 34 have labels 7 and 56 respectively on both sides.

Use the following indices in qubit order, with basis vectors (9789938620,2039117902) and (3129041405,9497894497) divided by ten billion. Coincident qubits go on separate layers.

```text
(0,-2) (1,-2) (-2,1) (1,1) (-2,0) (2,-2) (0,-1) (0,1) (0,0) (-2,2) (0,-2) (1,-1)
(-1,2) (2,-1) (-1,2) (-2,0) (-1,-1) (1,1) (-2,1) (2,-2) (0,2) (-1,1) (1,-1) (-1,1)
(-2,2) (1,-2) (2,-1) (-1,-1) (0,-1) (0,1) (-1,0) (-1,0) (0,0) (1,0) (1,0)
```

```sh
python verify/qldpc_verify.py codes/35-23-3.json
python verify/gate_changed.py --seed 352322 codes/35-23-3.json
python verify/gate_changed.py --seed 352323 codes/35-23-3.json
```
