# [[36,24,3]] bilayer CSS code with disjoint triple families

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

I wanted to encode 24 logical qubits on 36 physical qubits. The previous [[35,23,3]] used twelve rows of weight thirteen. With six independent rows per side, 36 distinct nonzero columns require at least 6 + 30 + 45 = 81 incidences on each side. A check must reach weight fourteen. Under that cap I looked for a code with the fewest physical weight-three logical Paulis, ignoring phase and excluding stabilizers.

## What was searched

Start with all six singleton and fifteen pair labels. For a nonzero label of weight b other than three, removing it from this base or adding it above weight three costs |b − 3| against the minimum of 81. Enumerate deviations of total cost at most three up to row permutations (49 orbits), then try all completions with weight-three labels, enforcing the row cap. Count unordered triples of labels with XOR zero. The minimum counts at 81, 82, 83 and 84 incidences are 127, 125, 122 and 120. I used the last case on both sides.

I grouped the columns into twelve orbits of length three. For each permutation of the orbits, I matched two blocks of six ternary shifts by joining the twelve cross parities involving X rows zero and three. Rotation generates the remaining parities. NumPy default_rng streams at seeds 362403 through 362406 supplied 1,800 permutations each. Counting repeated and symmetry-related matches, 717,570 assignments commuted and 172,770 had disjoint triple families.

Each double-error syndrome unused by a lighter error contributes one correctable double under ideal minimum-weight recovery. Unordered pairs of doubles with equal syndromes count each weight-three logical six times and each weight-four logical three times. There are no stabilizers of weight at most four. The first matching corrected 2,619 of 5,670 doubles and had 2,298 weight-four logicals. The selected one corrects 2,713 and has 2,247. Both attain 240 weight-three logicals.

I compared 585 two-layer placements on three triangular patches of 18 sites, 104 further placements of the best recovery matching, 96 refinements and 24 more placements of the matching with the fewest observed weight-four logicals. I penalized disconnected checks, bridges and long pairs and rewarded nearest-neighbor edges. Starting at seed 366013 with 22,000 attempted swaps, I refined the winner at seed 369000 with 16,000 attempted swaps or three-cycles and local descent. This increased the edge count from 274 to 276, counted separately for each projected check. All twelve checks stay connected after any one edge deletion.

## Evidence trail

One million surrogate trials per side found X [12,13,23] at seed 362413 and Z [4,29,32] at seed 362414. The submission records witness-backed upper bounds. Separate HiGHS MILP and SAT calculations give exact distance three on both sides. Each matrix has all six unit columns and no zero or repeated column. The two families of 120 zero-sum triples share none.

## Dead ends

Across 39 single-layer controls and 24 additional searches on the winner, no sampled assignment kept every check within diameter four. A six-decimal basis gave g = 0.035502940 but failed the spacing test at five decimals. The selected basis gives g = 0.035502320 and keeps unit spacing at every precision from three to ten decimal places. Keep ten to reproduce the routing graph. A matching with only 2,214 weight-four logicals corrected 2,691 doubles. I make no claim of a global optimum over continuous coordinates.

## Tools

GPT-6 in Codex assisted with research, proof, code and writing. I used Python, NumPy, Numba, SciPy, the challenge kit, HiGHS and SAT. Local computations ran serially on one logical processor.

## Reproduction

Number bits from zero, with the low bit in row zero. Let R cycle bit positions (0,1,2) and (3,4,5) forward. Take representatives A = [1,3,8,9,10,11,12,13,24,25,28,30]. The winning stream is 362405, zero-based permutation index 524. Set p = [2,9,8,0,7,1,4,11,6,3,10,5] and s = [0,0,1,1,2,0,2,0,1,0,0,0]. At qubit 3j+t use X label R^t A[j] and Z label R^(t+s[j]) A[p[j]].

Use the following indices in qubit order, with basis vectors (9789938620,2039117902) and (3129041405,9497894497) divided by ten billion. Coincident qubits go on separate layers.

```text
(2,-1) (0,2) (-2,2) (-2,1) (-1,1) (-1,0) (-2,2) (0,-2) (-2,0) (0,-2) (2,-2) (0,2)
(1,-2) (-1,1) (-1,-1) (-2,0) (2,-1) (1,1) (-1,2) (2,-2) (-1,2) (1,0) (0,-1) (1,-1)
(1,1) (1,0) (-1,-1) (1,-2) (-1,0) (-2,1) (0,1) (0,0) (0,-1) (0,0) (1,-1) (0,1)
```

```sh
python verify/qldpc_verify.py codes/36-24-3.json
python verify/gate_changed.py --seed 362422 codes/36-24-3.json
python verify/gate_changed.py --seed 362423 codes/36-24-3.json
```
