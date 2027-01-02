# [[38,26,3]] bilayer CSS code with disjoint triple families

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

At [[37,25,3]] we could fit 37 columns in six rows of weight fourteen. The extra column at length 38 forces a new budget. Distinct nonzero six-bit labels require at least 6 + 30 + 51 = 87 incidences per side. I explored the tradeoff between the total weight under a cap of fifteen and the number of physical weight-three logical Paulis up to phase.

## What was searched

Start with all 41 six-bit labels of weights one through three. Let a and b count omitted singletons and pairs. Insert c labels of weight four, d of weight five and e of weight six. The size requirement forces the omission of 3 - a - b + c + d + e triples. The total is 87 + 2a + b + c + 2d + 3e, at most 90. I grouped omitted triples by their six row degrees to generate every solution with all row weights at most fifteen.

Totals 87, 88, 89 and 90 gave 480, 9,165, 54,000 and 108,585 sets of labels. The minimum numbers of distinct zero-XOR triples were 149, 147, 144 and 140. At 90 the fifteen minimizers omit only a perfect matching of three pairs. I chose one invariant under simultaneous rotation of the two groups of three rows. Both sides use all six singletons, twelve pairs and twenty triples.

For each permutation of twelve orbits of size three I joined two blocks of six ternary shifts on their cross parities. X rows zero and three against all six Z rows suffice by rotation. The fixed columns 7 and 56 supply the remaining parity offset. NumPy default_rng seeds 382603 to 382606 gave 1,800 permutations each. Among 800,190 commuting assignments including repetitions and symmetries, 233,304 had disjoint triple supports between the two sides. These have 280 weight-three logicals.

I maximized the number of double errors corrected under ideal minimum-weight recovery among disjoint matches and broke ties by fewer weight-four logicals. Every double syndrome unused by lighter errors contributes one. No nonzero stabilizer weighs less than seven because a nonzero six-bit linear functional vanishes on only 31 nonzero labels. Unordered pairs of doubles sharing a syndrome count each weight-three logical six times and each weight-four logical three times. From the first sample to the selected one, the weight-four count fell from 2,923 to 2,846 and correctable doubles rose from 2,775 to 2,895 of 6,327.

I screened 420 placements on two triangular patches. In the radius-two hexagon only the three pairs of opposite corners are farther apart than the square root of thirteen. For the selected matrices there are nine choices of two pairs of qubits sharing no check across an opposite pair. Fourteen selections of three such blocks use twelve distinct qubits. After accounting for rotations and reflections this gives 56 corner assignments. I used the same 56 seeds and 18,000 attempted swaps per seed for random starts and for corner starts. The final diameter met the target for 5 random starts and 53 corner starts. After 32 refinements per group, the best random start had 293 projected nearest-neighbor edges summed over checks, against 290 from the corner starts. The selected run used seed 386046 and 23,000 further swap and three-cycle attempts at seed 386107 followed by local descent. Each projected check remains connected after deleting any one edge.

For these checks, any two distinct qubits have at most two common qubits sharing no check with either. With 19 fully occupied unit triangular lattice sites, each site can therefore have at most one neighbor farther than the proposed diameter bound. Translating the first site to the origin and enumerating the remaining sites within twice that bound gives no sets at squared diameter twelve. At thirteen only the radius-two hexagon survives up to translation. This is a bound for these checks on that lattice.

## Evidence trail

I ran 2,100,000 surrogate trials per side. X [1, 12, 19] at seed 382613 and Z [5, 8, 17] at seed 382614 give the upper bounds recorded in the submission. All columns in each matrix are distinct and nonzero, which rules out weights one and two. Both sides have full rank from the singleton labels. All 36 cross intersections are even. HiGHS MILP and a separate SAT check confirmed exact distance three on both sides.

## Dead ends

No single-layer control in 42 searches kept all check diameters within four. A six-decimal basis scores 0.036437228 locally and violates the unit spacing rule when rounded to five decimals. I selected the ten-decimal version scoring 0.036436620. It keeps unit spacing at every precision from three to ten places. Use ten to reproduce the routing graphs. The sample with the fewest weight-four logicals had 2,821 and corrected 2,883 doubles. The secondary objectives and the continuous layout are empirical.

## Tools

GPT-6 in Codex assisted with research, proof, code and writing. I used Python, NumPy, Numba, SciPy, the challenge kit, HiGHS and SAT. All local experiments ran serially on one logical processor.

## Reproduction

Number bits from zero with the low bit in row zero. Let R cycle bit positions (0,1,2) and (3,4,5) forward. Use representatives A = [1,3,8,9,10,11,13,14,24,25,26,28]. The selected stream is 382604, zero-based permutation index 1673. Set p = [9, 5, 1, 3, 8, 10, 11, 0, 7, 4, 6, 2] and s = [0, 1, 0, 1, 0, 0, 1, 0, 0, 2, 0, 0]. At qubit 3j+t use X label R^t A[j] and Z label R^(t+s[j]) A[p[j]]. Qubits 36 and 37 have labels 7 and 56 respectively on both sides.

Use the following indices in qubit order, with basis vectors (9789936662,2039117494) and (3129040780,9497892598) divided by ten billion. Coincident qubits occupy separate layers.

```text
(2,0) (-2,1) (-1,2) (1,-2) (-1,0) (1,1) (0,-2) (-2,0) (2,-2) (-1,2) (-2,0) (2,0) (2,-1)
(-2,2) (0,2) (-1,0) (0,0) (2,-1) (0,-1) (-1,1) (1,-1) (0,-2) (-1,-1) (2,-2) (-2,1) (1,1)
(0,0) (1,-1) (0,-1) (-1,1) (-1,-1) (1,0) (1,0) (-2,2) (0,2) (1,-2) (0,1) (0,1)
```

```sh
python verify/qldpc_verify.py codes/38-26-3.json
python verify/gate_changed.py --seed 382622 codes/38-26-3.json
python verify/gate_changed.py --seed 382623 codes/38-26-3.json
```
