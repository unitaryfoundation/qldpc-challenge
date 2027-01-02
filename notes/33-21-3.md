# [[33,21,3]] bilayer CSS code from an order-three column matching

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

I targeted the bilayer CSS board with 21 logical qubits and maximum check weight twelve. The shorter [[31,21,3]] entry uses weight sixteen. My goal was to reduce the check cap and then minimize the number of weight-three logical Paulis. I count physical representatives up to phase, excluding stabilizers.

At length 33 and rank six on each side, 33 distinct nonzero binary columns require total column weight at least 6 + 30 + 36 = 72. Equality requires every singleton, all fifteen pairs and twelve triples of the six row indices. For labels of that form, the number of zero-sum triples is at least 98 per side. There are 15 singleton-singleton-pair triples, 36 singleton-pair-triple triples, 20 triangles of pairs and at least 27 triples formed by two weight-three columns and their difference. The last bound follows by distributing 36 pair incidences among fifteen pairs as evenly as possible and summing the binomial coefficients of order two.

## What was searched

I grouped the columns into eleven orbits of length three under simultaneous rotation of two groups of three bits. Given a permutation of the orbits, I matched the first five ternary shifts against the final six by the twelve cross parities involving X rows zero and three. These parities generate the 36 commutation constraints by rotation. Four NumPy default_rng streams at seeds 332103 through 332106 gave 6,000 permutations each. Counting repeated and symmetry-related matches, 901,533 assignments commuted and 296,436 attained the lower bound of 196 weight-three logicals.

Among the minimum-triple samples the selected matching jointly minimized the observed weight-four count (1,563) and maximized the observed count of correctable doubles (2,367 out of 4,752). I counted collisions of double-error syndromes. Unordered pairs of different double errors with the same syndrome count each weight-three logical six times and each weight-four logical three times. There are no stabilizers of weight at most four. I counted each double-error syndrome not used by lighter errors once for ideal minimum-weight recovery.

I compared 540 two-layer placements in the first sample and 156 additional placements of the winning matching. Each triangular patch uses 17 sites. I penalized disconnected projected checks, bridges and long pairs and rewarded nearest-neighbor edges. The last refinement allowed swaps through an empty slot and three-cycles. Starting with seed 336121, 22,000 attempted swaps and a penalty of three for pairs beyond squared distance twelve, I refined at seed 339101 for 16,000 attempts and a local descent. The edge count rose from 212 to 213 with the last bridge removed. I count edges separately for each check after collapsing coincident sites.

## Evidence trail

One million surrogate trials per side found X [0,3,28] at seed 332113 and Z [0,18,27] at seed 332114. The submission records witness-backed upper bounds. A separate HiGHS MILP certificate and an independent SAT calculation give exact distance three on both sides. In particular neither matrix has a zero or repeated column. Each has all six unit columns, hence rank six. Their 98 zero-sum triples per side share none. The first commuting pairing had 200 weight-three and 1,623 weight-four logicals and corrected 2,275 doubles.

## Dead ends

Across 36 single-layer controls and 24 additional searches for the winner, no sampled assignment kept every check within radius four. A six-decimal basis gave g = 0.033889170 but failed the spacing test at five decimals. The chosen basis gives g = 0.033888578 and keeps unit spacing at every precision from three to ten decimal places. Keep ten to reproduce the routing graph. A 219-edge alternative corrected only 2,340 doubles. I make no claim of a global optimum over continuous coordinates.

## Tools

GPT-6 in Codex assisted with research, proof, code and writing. I used Python, NumPy, Numba, SciPy, the challenge kit, HiGHS and SAT. Local computations ran serially on one logical processor.

## Reproduction

Number bits from zero, with the low bit in row zero. Let R cycle bit positions (0,1,2) and (3,4,5) forward. Take representatives A = [1,8,3,9,10,12,24,11,13,25,28]. The winning stream is 332106, zero-based permutation index 3415. Set p = [4,2,8,9,6,7,10,1,0,3,5] and s = [0,0,0,0,2,2,1,2,1,2,0]. At qubit 3j+t use X label R^t A[j] and Z label R^(t+s[j]) A[p[j]].

Use the following indices in qubit order, with basis vectors (9789938620,2039117902) and (3129041405,9497894497) divided by ten billion. Coincident qubits go on separate layers.

```text
(-2,2) (2,-2) (-2,0) (-2,1) (2,-1) (2,-2) (1,-2) (-1,0) (-1,1) (1,0) (1,0)
(-2,1) (0,-2) (0,-2) (0,-1) (0,0) (1,-1) (1,-1) (-1,-1) (0,0) (-1,0) (1,1)
(-1,-1) (1,-2) (-2,2) (-1,2) (0,1) (0,1) (-1,1) (-2,0) (0,-1) (2,-1) (-1,2)
```

```sh
python verify/qldpc_verify.py codes/33-21-3.json
python verify/gate_changed.py --seed 332122 codes/33-21-3.json
python verify/gate_changed.py --seed 332123 codes/33-21-3.json
```
