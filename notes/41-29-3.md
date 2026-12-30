# [[41,29,3]] bilayer CSS code with two outer sites

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

Can a 41st qubit fit the [[40,28,3]] ideal triangular check diameter of sqrt(13)? The new qubit requires a twenty-first site. At maximum check weight sixteen all column labels are forced, but the pairing between the two sides remains free.

## What was searched

For binary CSS codes with n at most 41, k at least 29 and d at least three, take independent check rows. For X rank r, choose k+r coordinate unit vectors independent modulo the Z row space. Distance forces the corresponding X columns to be distinct and nonzero. Thus k+r is at most 2^r-1. Both ranks are at least six and sum to at most twelve. Both must be six and n = 41, k = 29.

A shortest pure X stabilizer on h at most two sites would give Z column rank h-1 there, since a shorter dependency would be a stabilizer. Outside those sites X rank drops to five. The outside unit vectors span 41-h-(6-h+1) = 34 dimensions modulo the Z row space, too many for five rows. The same argument with X and Z exchanged excludes a short Z stabilizer.

The 41 lightest distinct nonzero six-bit labels are the six singletons, fifteen pairs and twenty triples. They weigh 96 in total, so maximum check weight is at least sixteen. Equality forces these labels on both sides and all twelve checks have weight sixteen. A nonzero row combination weighs at least ten because a nonzero functional vanishes on only 31 nonzero labels. Each zero-sum triple of columns therefore gives a pure logical of the opposite type. The four possible column-weight patterns (1,1,2), (1,2,3), (2,2,2) and (2,3,3) give 15, 60, 20 and 90 supports. For the last pattern each of fifteen index pairs lies in four triple labels, and any two of the four give one support. Each common support on both sides contributes an additional Y logical. Hence 370 physical weight-three Paulis modulo phase is a lower bound.

I used two symmetries to pair the labels. First, cycle the low and high triples of rows in parallel. The fixed labels 7 and 56 map to themselves. Permute the thirteen remaining orbits and shift them independently, fixing the last shift to zero by a global Z rotation. X rows zero and three against all Z rows determine all cross parities. Join two groups of six ternary shifts by those twelve bits of parity, including the two fixed columns. I used 1,200 permutations per NumPy default_rng seed, 412903, 412905, 412907 and 412930 through 412937. Second, exchange the upper and lower halves of the labels. Permute nineteen paired orbits and three fixed labels separately. Solve for orbit orientations by binary elimination. I used 55,000 permutations each at seeds 412904, 412906 and 412908.

Including repeats and symmetries, the cyclic search gave 1,557,087 commuting matches with 351,715 attaining 370. The exchanges gave 342,016 with 15,076 attaining 370. The first cyclic match had 373 weight-three logicals, 3,998 weight-four logicals and 2,931 correctable doubles after all singles. The selected counts are 370, 3,935 and 3,021 of 7,380.

I tested seven extensions of the radius-two triangular hexagon, one doubly occupied tip at (3,-1) and one singleton. At (1,2) the singleton and the tip each have four distant sites, two in common. Assign these and three opposite-corner pairs by backtracking, requiring that sites farther apart than sqrt(13) share no check. Fill the remaining slots at random.

The first twelve partial assignments gave 45 successes in 48 starts, versus zero ordinary starts. Increasing the long-pair penalty from 250 to 15,000 gave 48 successes. With 630 partial assignments and a fresh set of 48 seeds per group, the counts were 47, zero and 48 respectively. Each start used 18,000 swap attempts. I refined 24 placements per successful group, then ran 64 walks from the top eight. The best edge count rose from 296 to 304 summed over the twelve projected checks. The selected run used seed 413042 with the higher penalty, then 23,000 steps at seed 413315 and 31,000 at seed 419002, with local descent. All projected checks stay connected after any one edge deletion.

For these matrices two qubits have at most nine common qubits sharing no check with either. Restrict to the twenty doubly occupied sites. At squared diameter twelve every site can have at most four distant sites. Every two sites then have a common near neighbor, so the squared radius about the lexicographically first site is at most 48. If it has t distant sites, choose 19-t of the 21 positive half-disk lattice points at squared radius at most twelve. For t from zero through four, only 0, 0, 0, 2 and 70 subsets respect the degree cap. No assignment of the remaining t sites out to squared radius 48 completes them. Thus sqrt(13) is optimal for these checks on 21 unit triangular lattice sites of capacity two.

## Evidence trail

I ran 2,100,000 surrogate trials per side. X [1, 6, 25] at seed 412913 and Z [5, 16, 22] at seed 412914 give the upper bounds in the submitted file. HiGHS MILP and an independent SAT check confirmed exact distance three on both sides. All 36 cross intersections are even and singleton labels certify both ranks.

## Dead ends

Among matches attaining 370 triples, the best double recovery corrected 3,051 but reached diameter four in my lattice search. The lowest weight-four count was 3,902 with a tested lattice diameter of sqrt(19). A six-decimal basis scored 0.037667753 locally but broke spacing at five places. The selected one scores 0.037666583 and preserves spacing from three to ten places. Keep ten for the routing graph. Continuous optimality remains open.

## Tools

GPT-6 in Codex assisted with research, proof, code and writing. I used Python, NumPy, Numba, SciPy, the challenge kit, HiGHS and SAT. Experiments ran one at a time with up to two threads for layout table generation under light load.

## Reproduction

Number bits from zero with the low bit in row zero. Let R cycle bit positions (0,1,2) and (3,4,5) forward. Use representatives A = [1,3,8,9,10,11,12,13,14,24,25,26,28]. The selected stream is 412935, zero-based permutation index 189. Set p = [3, 11, 2, 0, 12, 9, 7, 4, 10, 6, 5, 1, 8] and s = [0, 0, 2, 0, 0, 0, 1, 2, 0, 0, 2, 0, 0]. At qubit 3j+t use X label R^t A[j] and Z label R^(t+s[j]) A[p[j]]. Append 7 and 56 to both sides.

Use these indices in qubit order with basis vectors (9789968569,2039140854) and (3129036503,9497931910) divided by ten billion. Coincident qubits occupy separate layers.

```text
(-2,0) (-2,2) (3,-1) (-2,1) (2,0) (2,-1) (0,-2) (-2,0) (1,2) (0,-2) (-2,2)
(3,-1) (-1,2) (-1,2) (1,1) (-2,1) (1,1) (2,-2) (1,0) (-1,1) (0,0) (1,-2)
(-1,-1) (0,2) (-1,1) (0,0) (1,0) (1,-2) (1,-1) (2,0) (0,-1) (0,-1) (2,-1)
(-1,-1) (0,2) (2,-2) (1,-1) (-1,0) (-1,0) (0,1) (0,1)
```

```sh
python verify/qldpc_verify.py codes/41-29-3.json
python verify/gate_changed.py --seed 412922 codes/41-29-3.json
python verify/gate_changed.py --seed 412923 codes/41-29-3.json
```
