# [[42,30,3]] bilayer CSS code with weight-seventeen checks

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

The existing codes/42-30-3.json by @mathysrennela has maximum check weight 21 and no layout. I sought a distinct solution at the smallest possible check cap and with all 21 triangular lattice sites occupied on both layers. The additional qubit relative to codes/41-29-3.json changes the feasible labels.

## What was searched

For binary CSS codes with n at most 42, k at least 30 and d at least three, take independent check rows. For X rank r, choose k+r coordinate unit vectors independent modulo the Z row space. Distance forces the corresponding X columns to be distinct and nonzero. Thus k+r is at most 2^r-1. Both ranks are at least six and sum to at most twelve, forcing both to be six, n = 42 and k = 30.

A shortest pure X stabilizer on h at most two sites would give Z column rank h-1 there, since a shorter dependency would itself give a stabilizer. The outside X rank drops to five. The outside unit vectors span 42-h-(6-h+1) = 35 dimensions modulo the Z row space, too many for five rows. The same proof excludes a short Z stabilizer.

Each side needs 42 distinct nonzero six-bit labels weighing at least 6 + 30 + 60 + 4 = 100 in total. This forces maximum check weight at least seventeen. Every nonzero functional vanishes on at most 31 nonzero labels, so nonidentity stabilizers weigh at least eleven. Each zero-sum triple of columns gives a pure logical of the opposite type. A support common to both sides gives one more logical, Y on all three qubits.

Start with all 41 labels of weights one through three. Remove a singletons and b pairs, add c, d and e labels of weights four, five and six. Also remove c+d+e-a-b-1 triples. At cap seventeen the remaining total slack is 3-2a-b-c-2d-3e. I enumerated all nonnegative choices and enforced the row cap. Counting unordered pairs whose XOR belongs to the set and dividing by three gives the following minima.

| Total weight | Sets | Fewest triples | Minimizers |
|---:|---:|---:|---:|
| 100 | 15 | 198 | 15 |
| 101 | 246 | 195 | 6 |
| 102 | 976 | 194 | 45 |

All 45 minimizers delete one pair and insert its unions with the two pairs of a partition of the remaining four indices. I deleted label 9 and inserted either 15 and 57 or 27 and 45. Exchanging the high and low three bits leaves two or four fixed labels respectively. Permute the paired orbits and fixed points separately. Reversing an orbit changes the cross parities by a fixed binary vector. Solve X rows zero through two against all six Z rows by elimination and enumerate the affine solutions. Symmetry gives the other three rows.

Each NumPy default_rng seed gave 40,000 draws. Seeds 423004, 423006 and 423008 use the four-fixed case. Seeds 423003, 423005, 423007 and 423030 through 423037 use the two-fixed case. Among 1,964,032 commuting matches with repetitions and symmetries, 120,662 met the lower bound of 388 physical weight-three logicals up to phase. Correctable doubles under ideal minimum-weight recovery rose from 3,108 to 3,113 of 7,749 relative to the first match. Weight-three logicals fell from 390 to 388. Weight-four logicals increased from 4,336 to 4,357.

I tested seven extensions of a radius-two triangular hexagon and a patch centered between two sites. On the chosen patch the two new sites (3,-1) and (-3,1) are farther than sqrt(13) from each other and each has four other distant sites. All twelve distant pairs must share no check between their endpoints. I assigned qubit pairs by backtracking on these exclusions, then randomly filled the interior. In the initial 32 trials per group, ordinary starts met the target zero times and initialized starts met it 32 times at both long-pair penalties, 250 and 15,000. With a wider pool of 768 partial assignments and 48 trials per group the counts were 1, 48 and 48.

Each start used 18,000 swap attempts. After refining 24 placements per successful group in the second round, I ran 64 walks from the top eight. The best layout arose from the sole successful ordinary start, seed 426046, followed by 23,000 steps at 426122 and 31,000 at 429008, with local descent. The best edge count rose from 304 to 313 summed over checks. All projected checks stay connected after any single edge deletion.

For these matrices two qubits have at most eleven common qubits sharing no check with either. At squared diameter twelve every site can thus have at most five distant sites. Any two sites have a common near neighbor, bounding the squared radius about the lexicographically first site by 48. For t from zero to five distant sites choose 20-t of the 21 positive half-disk lattice points of squared radius at most twelve. Only 0, 0, 0, 2, 64 and 702 subsets respect the five-neighbor cap. No assignment of the remaining t sites out to squared radius 48 completes them. Hence sqrt(13) is optimal for these checks on 21 fully occupied unit triangular lattice sites.

## Evidence trail

I ran 2,100,000 surrogate trials per side. X [23, 29, 37] at seed 423013 and Z [20, 21, 41] at seed 423014 give the upper bounds in the submitted file. HiGHS MILP and an independent SAT check confirmed exact distance three on both sides. All 36 cross intersections are even and singleton labels certify both ranks.

## Dead ends

The two simultaneous three-cycles preserved four feasible label sets, none attaining 194 triples. The first 594 distinct Z lists screened yielded no target layout in the eight-patch search. Among matches with 388 triples, examples correcting 3,153 doubles or having just 4,283 weight-four logicals reached diameter sqrt(19) in my comparison. A six-decimal basis scored 0.038038864 locally but broke spacing at five places. The selected one scores 0.038038047 and preserves spacing from three through ten places. Keep ten for the routing graph. Continuous optimality remains open.

## Tools

GPT-6 in Codex assisted with research, proof, code and writing. I used Python, NumPy, Numba, SciPy, the challenge kit, HiGHS and SAT. Experiments ran one at a time with up to two threads for layout table generation under light load.

## Reproduction

Number bits from zero with the low bit in row zero. Let R exchange the lower and upper three bits. Use A = [1,2,3,4,5,6,7,10,11,12,13,14,15,19,20,21,22,28,37,38]. The selected stream is 423037, zero-based permutation index 37705. Set p = [10, 3, 17, 7, 8, 1, 14, 15, 13, 0, 4, 9, 11, 16, 6, 18, 12, 2, 19, 5]. At qubit 2j+t use X label R^t A[j] and Z label R^(t XOR s[j]) A[p[j]], where s[j] is bit j of 106438. Append 18 and 36 to both sides.

Use these indices in qubit order with basis vectors (9789949522,2039114602) and (3129049715,9497902289) divided by ten billion. Coincident qubits occupy separate layers.

```text
(0,1) (1,0) (3,-1) (-3,1) (2,-1) (-1,-1) (2,0) (-2,0) (1,1) (-2,1) (3,-1) (-3,1) (2,0) (-2,0)
(2,-2) (-2,2) (1,-2) (0,0) (2,-2) (-2,2) (2,-1) (-1,-1) (1,1) (-2,1) (0,-1) (0,-1) (1,0) (0,1)
(0,2) (0,-2) (-1,0) (-1,0) (-1,1) (1,-1) (0,2) (0,-2) (-1,1) (1,-1) (0,0) (1,-2) (-1,2) (-1,2)
```

```sh
python verify/qldpc_verify.py codes/42-30-3-b.json
python verify/gate_changed.py --seed 423022 codes/42-30-3-b.json
python verify/gate_changed.py --seed 423023 codes/42-30-3-b.json
```
