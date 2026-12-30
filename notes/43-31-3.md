# [[43,31,3]] bilayer CSS code from a constrained outer ring

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

I targeted the bilayer CSS track with any check weight. Adding a physical and a logical qubit to the parameter point in PR #19412 requires a 22nd site. I aimed to retain the ideal triangular lattice diameter sqrt(13), at the smallest possible maximum check weight.

## What was searched

Consider binary CSS codes with n at most 43, k at least 31 and distance at least three. Use independent checks. If the X rank is r, take k+r coordinate unit vectors independent modulo the Z row space. Their X columns must be distinct and nonzero, so k+r is at most 2^r-1. Both ranks must be at least six and sum to at most twelve. This forces n=43, k=31 and ranks six.

A shortest pure X stabilizer on h at most two sites would give Z column rank h-1 there. Otherwise a shorter dependency would give a shorter stabilizer. The complementary X matrix has rank at most five. The outside unit vectors span 43-h-(6-h+1)=36 dimensions modulo the Z row space. Five rows cannot supply 36 distinct nonzero columns. Exchanging X and Z excludes both types of short stabilizer.

Each side thus needs 43 different nonzero six-bit labels of total weight at least 6+30+60+8=104, forcing a check of weight at least eighteen. Any nonzero linear functional vanishes on at most 31 nonzero labels. Hence all nonidentity stabilizers weigh at least twelve. Each zero-sum triple gives a pure logical of the opposite type. Mixed support at weight three can only add a YYY on a triple common to both sides.

Start with all 41 labels of weights one to three. Delete a singles, b pairs and t triples. Add c, d and e labels of weights four, five and six. Require c+d+e=2+a+b+t and 3a+2b+t+d+2e at most four. Enumerate these changes and retain sets with row weights at most eighteen. Of the 651 zero-sum triples on 63 labels, each point lies on 31, each pair on one. By inclusion-exclusion the number in each set equals 221 minus the number in its 20-point complement.

| Total weight | Sets | Minimum triples | Minimizers |
|---|---:|---:|---:|
| 104 | 105 | 211 | 45 |
| 105 | 3,170 | 209 | 90 |
| 106 | 29,535 | 206 | 15 |
| 107 | 115,476 | 205 | 1,440 |
| 108 | 173,600 | 203 | 1,460 |

Use R to exchange the two three-bit halves. I compared three minimizers with three fixed points each. Given the orbit permutation, each orientation reversal adds a known vector of cross parities. I solved X rows zero to two against all six Z rows over the binary field. The symmetry supplies the other rows.

The first search used 40,000 permutations for each of twelve seeds. At 433003 through 433008 I sampled freely, at 433020 through 433022 I preserved the labels of weight at most two as a group, and at 433030 through 433032 I preserved singletons. Among 2,060,288 commuting matches counting repeats, 77,720 attained 406 weight-three logical errors up to phase. A connected placement reached ideal diameter four and corrected 3,275 double errors.

I then reversed the search order. Take the 22 triangular sites closest to the midpoint of (0,0) and (1,0), breaking ties lexicographically. The twelve outer sites have pairs farther apart than sqrt(13). Such sites cannot share any check. I used six representatives with their images under (i,j) going to (1-i,-j). Put two labels at each representative and their R images at the opposite site. For each side independently, put the labels at (-2,1) and (-2,2) in a three-bit subset with one bit from each pair exchanged by R. Do the same for (-1,-1) and (0,-2) with another subset. Enforce disjoint bit supports across every distant pair, including the two remaining representatives (2,-2) and (0,2) and their images. Use each label orbit only once.

For each seed from 433101 through 433142 I generated 4,096 admissible outer assignments. I drew two independently with replacement, permuted the eight remaining orbits and the three fixed points, then tested the 256 remaining orientation words after a parity filter. I used 1,800,000 draws per seed with the draw seed offset by 100. Among 76,020 commuting matches including repeats, 1,204 attained 406. The highest double-error recovery count among these was 3,266 of 8,127. Relative to the first unrestricted sample, weight-three and weight-four counts fell from 414 and 4,768 to 406 and 4,749. Correctable doubles rose from 3,204 to 3,266 under ideal minimum-weight recovery.

For this candidate I compared ordinary starts against preassigning distant sites with penalties 250 and 15,000 per shared check. At 24 starts each the diameter target was met 0, 24 and 24 times. Two more batches of 64 per group gave 1, 64, 64 and 3, 64, 64. The best edge count rose from 309 to 310 over the twelve checks. All remain connected after any one projected edge deletion. The selected hard start used 18,000 swap attempts at 444041, then 23,000 steps at 444300 and 31,000 at 439020 with local descent.

For these matrices any two qubits have at most six other qubits sharing no check with either. At squared diameter twelve each double site could have at most three distant double sites. Ignore the single site and translate the lexicographically first double site to the origin. At least 17 of the other 20 must come from the 21 lexicographically positive lattice points of squared norm at most twelve. None of the 5,985 subsets of size 17 has at most three distant partners per point. Thus sqrt(13) is optimal for these matrices on a unit triangular lattice with 21 double sites and one single site.

## Evidence trail

The submitted upper bounds use X [22, 35, 42] at seed 433013 and Z [3, 19, 23] at seed 433014, with 2,100,000 surrogate trials per side. HiGHS MILP and an independent SAT check confirmed exact distance three. The labels contain all six singletons on each side and the 36 cross intersections are even.

## Dead ends

My first layout screen tried 1,024 distinct Z lists and found no placement of ideal diameter sqrt(13). The version correcting 3,296 doubles had ideal diameter sqrt(21) in my comparison. A six-decimal basis scored 0.038392714 but failed unit spacing at five places. The selected basis scores 0.038391291 locally and maintains spacing when rounded to three through ten places. Keep ten for routing. Optimality in the continuous plane remains open.

## Tools

GPT-6 in Codex assisted with research, proofs, code and writing. I used Python, NumPy, Numba, SciPy, the challenge kit, HiGHS and SAT. Layout table generation used up to two threads under light load. The searches ran sequentially.

## Reproduction

Use low bit first and A = [1,2,3,4,5,6,7,10,11,12,13,14,19,21,22,23,28,37,38,46]. This set of orbits deletes 20 and 34 and adds 23, 46, 53 and 58 to the labels of weights one to three. At stream 433112, draw 200537 counting from zero, use p = [18,4,17,0,1,6,2,5,15,9,10,3,11,13,16,19,12,14,8,7]. At qubit 2j+t take X label R^t A[j] and Z label R^(t XOR s[j]) A[p[j]], where s[j] is bit j of 397576. Append [9,18,36] to X and [9,36,18] to Z.

Use these indices in qubit order with basis vectors (9789987703,2039122554) and (3129061918,9497939330) divided by ten billion. Coincident qubits occupy different layers.

```text
(2,-2) (-1,2) (3,-1) (-2,1) (2,-2) (-1,2) (1,2) (0,-2) (3,-2) (-2,2) (3,-1)
(-2,1) (3,-2) (-2,2) (2,1) (-1,-1) (0,0) (2,-1) (1,2) (0,-2) (2,0) (-1,0)
(2,1) (-1,-1) (1,-2) (0,2) (1,0) (1,0) (0,2) (1,-2) (0,1) (1,-1) (-1,0)
(2,0) (-1,1) (0,1) (2,-1) (0,0) (1,1) (0,-1) (-1,1) (1,1) (1,-1)
```

```sh
python verify/qldpc_verify.py codes/43-31-3.json
python verify/gate_changed.py --seed 433022 codes/43-31-3.json
python verify/gate_changed.py --seed 433023 codes/43-31-3.json
```
