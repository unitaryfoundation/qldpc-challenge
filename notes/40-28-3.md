# [[40,28,3]] bilayer CSS code with two qubits at the tip

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

The [[39,27,3]] layout had one vacancy. Can both layers use all twenty sites while keeping the ideal triangular check diameter at sqrt(13)? Going to 40 qubits forces the maximum check weight up by one. I looked for matrices with few weight-three logical errors that could still fit this patch.

## What was searched

Consider binary CSS codes with n at most 40, k at least 28 and d at least three. Take independent check rows. For X rank r, choose k+r coordinate unit vectors independent modulo the Z row space. By distance their X columns are distinct and nonzero, so k+r is at most 2^r-1. Both ranks are at least six and sum to at most twelve, forcing both to be six, n = 40 and k = 28.

A shortest pure X stabilizer on h at most two sites would give Z column rank h-1 there, since a shorter dependency would itself be a stabilizer. The outside X rank drops to five. The outside unit vectors span 40-h-(6-h+1) = 33 dimensions modulo the Z row space, too many for five rows. The same argument applies with X and Z exchanged.

Each side therefore needs 40 distinct nonzero six-bit labels weighing at least 6 + 30 + 57 = 93 in total, forcing maximum row weight at least sixteen. A nonzero row combination weighs at least nine because at most 31 labels lie in its kernel. Thus each zero-sum triple of columns gives a pure logical of the opposite type. A common triple gives one more, with Y on all three sites.

Starting with all 41 labels of weights one through three, remove a singletons and b pairs. Add c, d and e labels of weights four, five and six. Remove 1-a-b+c+d+e triples. For cap sixteen the remaining total slack is 3-2a-b-c-2d-3e. I enumerated nonnegative cases and required the final weight of every row to be at most sixteen. Counting unordered pairs with XOR in the set and dividing by three gives the following exact minima.

| Total weight | Sets | Least triples | Minimizers |
|---:|---:|---:|---:|
| 93 | 20 | 173 | 20 |
| 94 | 705 | 170 | 15 |
| 95 | 5856 | 169 | 270 |
| 96 | 15160 | 167 | 105 |

I tried swapping the two groups of three bits simultaneously on both sides. Drop labels 18 and 36 or 6 and 48 and add 54. Sample permutations of the paired orbits and of the fixed points separately. For each match, reversing an orbit contributes a fixed parity vector. Solve the first three X rows against all six Z rows by binary elimination and enumerate the affine solutions. Symmetry gives the other three rows.

I drew 55,000 permutations per stream with NumPy default_rng, seeds 402803 through 402809 and 402830 through 402841. Seeds 402804 and 402809 use the second deletion. Among 1,951,232 commuting matches including symmetries and repeats, 228,654 met the lower bound of 334 weight-three logicals. The first match had 339, with 2,974 correctable doubles. The selected match has 334, with 2,999 of 7,020 doubles correctable after all singles. Its weight-four count is 3,536 versus 3,509 initially.

For the selected checks any two qubits have at most nine common qubits sharing no check with either. At squared diameter twelve any double site has at most four distant double sites. Translate the first site in lexicographic order to the origin. Every two sites have a common near neighbor, so all squared radii are at most 48. With r distant sites, enumerate 19-r of the 21 positive half-disk points at squared radius at most twelve, then r remaining points out to 48. For r from zero to four, only 0, 0, 0, 2 and 70 near subsets survive the four-neighbor cap, and none extends. Thus sqrt(13) is optimal for these checks on twenty fully occupied unit triangular lattice sites.

I added (3,-1) to a radius-two hexagon and assigned the tip pair, four distant sites and three pairs of opposite corners before optimizing. Of 32 ordinary, 32 initialized and 32 initialized high-penalty starts, respectively 2, 31 and 32 met the target after 18,000 swap attempts each. I refined 16 per group and ran 64 final walks. Seed 401511, then 23,000 attempts at 401701 and 31,000 at 409039 with local descent gave 333 nearest-neighbor edges summed over checks. All twelve projected check graphs stay connected after any single edge deletion.

## Evidence trail

I ran 2,100,000 surrogate trials per side. X [1, 3, 29] at seed 402813 and Z [0, 26, 28] at seed 402814 give the upper bounds in the submitted file. HiGHS MILP and an independent SAT check confirmed exact distance three on both sides. All 36 cross intersections are even and singleton labels certify both ranks.

## Dead ends

The simultaneous three-cycles on the two groups of three bits preserved 27 label sets but no minimizer. A match correcting 3,019 doubles reached diameter four in my lattice search. The lowest sampled weight-four count at 334 triples was 3,493, with a best tested lattice diameter of sqrt(19). A six-decimal basis scored 0.037278087 locally but broke spacing at five places. The chosen one scores 0.037277286 and preserves unit spacing at three through ten decimal places. Keep ten for the routing graph. Continuous optimality remains open.

## Tools

GPT-6 in Codex assisted with research, proof, code and writing. I used Python, NumPy, Numba, SciPy, the challenge kit, HiGHS and SAT. Experiments ran one at a time with up to two threads for layout table generation under light load.

## Reproduction

Number bits from zero with the low bit in row zero. Let R exchange the lower and upper three bits. Use A = [1,2,3,4,5,6,7,10,11,12,13,14,19,20,21,22,28,37,38]. The selected stream is 402838, zero-based permutation index 51906. Set p = [3, 0, 13, 1, 11, 9, 14, 5, 10, 12, 6, 8, 18, 15, 4, 17, 7, 2, 16]. At qubit 2j+t use X label R^t A[j] and Z label R^(t XOR s[j]) A[p[j]], where s[j] is bit j of 36008. Append X labels 9,54 and Z labels 54,9.

Use these indices in qubit order with basis vectors (9789949522,2039114602) and (3129049715,9497902289) divided by ten billion. Coincident qubits occupy separate layers.

```text
(3,-1) (-2,2) (-2,0) (3,-1) (0,-2) (0,2) (2,-2) (-2,2) (2,0) (-1,-1)
(-1,-1) (2,0) (1,-1) (1,-1) (-2,0) (-1,2) (-1,1) (0,0) (-2,1) (1,1)
(0,1) (1,-2) (1,-2) (2,-1) (1,0) (-1,0) (2,-1) (-2,1) (2,-2) (-1,2)
(1,1) (0,1) (0,2) (0,-2) (-1,0) (1,0) (0,0) (-1,1) (0,-1) (0,-1)
```

```sh
python verify/qldpc_verify.py codes/40-28-3.json
python verify/gate_changed.py --seed 402822 codes/40-28-3.json
python verify/gate_changed.py --seed 402823 codes/40-28-3.json
```
