# [[44,32,3]] bilayer CSS code with two qubits at every site

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

I targeted the bilayer CSS frontier at any weight. Relative to PR #19424, one more physical qubit fills the last vacancy. I wanted to keep the check cap of eighteen and the ideal triangular lattice diameter sqrt(13). The cap now determines the column sets up to row permutation. I varied the matching and tested local exchanges that preserve commutation.

## What was searched

Consider binary CSS codes with n at most 44, k at least 32 and distance at least three. Retain independent checks. If the X rank is r, choose k+r coordinate unit vectors independent modulo the Z row space. Their X columns must be distinct and nonzero, so k+r is at most 2^r-1. Both ranks must be at least six and sum to at most twelve. Thus n=44, k=32 and both ranks are six.

A shortest nonzero pure X stabilizer supported on h at most two sites would give Z column rank h-1 there. Otherwise a shorter dependency would give a shorter stabilizer. The complementary X matrix has rank at most five. The outside unit vectors span 44-h-(6-h+1)=37 dimensions modulo the Z row space. Five rows cannot supply 37 distinct nonzero columns. Exchanging X and Z excludes both types of short stabilizer.

Each side thus needs 44 distinct nonzero six-bit labels of total weight at least 6+30+60+12=108. The maximum row weight is at least eighteen. At that cap all six rows have weight eighteen. Start with the 41 labels of weights one to three. Each row needs two more ones. Add three labels of weight four whose missing pairs partition the six bits. There are fifteen choices.

Any nonzero linear functional vanishes on at most 31 nonzero labels, so all nonidentity stabilizers weigh at least thirteen. Every zero-sum triple is a pure logical of the opposite type. The 41 labels give 185 such triples. Each added label gives thirteen more via four singleton/triple, three pair/pair and six triple/triple decompositions. The three additions also sum to zero. Thus each side has 225 triples. Every common triple adds one YYY. The minimum of 450 physical weight-three logical errors up to phase is attained here.

Let R exchange the two halves of the six-bit labels. For four fixed labels add [27,39,60], for six add [27,45,54]. Permute the two-element orbits and fixed points separately. Each reversal adds a known cross parity vector. Solve X rows zero through two against all six Z rows over the binary field. R supplies the remaining equations.

With 40,000 permutations per seed, I tested ordinary starts at 443003 through 443008, preserved the group of weight-one and weight-two labels at 443020 through 443023, and preserved singletons at 443030 through 443033. Odd seeds used four fixed labels and even seeds six. Among 1,867,776 commuting matches including repeats and symmetries, 20,350 attained 450.

I also used the 22 triangular sites nearest (1/2,0), breaking ties lexicographically. Sites farther apart than sqrt(13) cannot share a check. Pair the twelve constrained outer sites by inversion through the center. Place two labels per site, using the R images opposite. Assign labels at (-2,1) and (-2,2) from one three-bit subset with one bit per R pair. Use a second such choice at (-1,-1) and (0,-2). Enforce disjoint bit supports across every distant pair, including the two remaining representatives (2,-2) and (0,2) and their images. Use each orbit once.

At each seed 443101 through 443128, with the same parity convention, I generated 4,096 admissible assignments and drew two independently with replacement for the X and Z sides. Each draw permutes the remaining orbits and fixed labels. Test all remaining orientation words after a parity filter. I used 1,800,000 draws per seed, offsetting the draw seed by 100. Of 37,680 commuting matches, 239 attained 450. The best corrected 3,252 of 8,514 double errors under ideal minimum-weight recovery.

For a swap of Z columns i and j the cross parity change is the outer product of the X label difference and Z label difference on that pair. I used two disjoint swaps with equal differences on both sides, or three disjoint swaps with a constant difference on one side and differences summing to zero on the other. Both operations preserve commutation. Require that the outer placement remain valid. Keep states with at most 452 weight-three logical errors and expand first by fewer weight-three errors, then more correctable doubles, then fewer weight-four errors, then lexicographic Z columns. Count a Z list once per start.

| Swaps per move | Starts | Expansion limit per start | Best double recovery |
|---|---:|---:|---:|
| 2 | 239 | 180 | 3,262 |
| 2 | 16 | 3,000 | 3,262 |
| 3 | 32 | 1,200 | 3,271 |
| 3 | 8 | 6,000 | 3,276 |

The second stage restarted the sixteen leading seeds. Both the best double-recovery state and the lowest weight-four count at 450 from each supplied the third stage. The fourth restarted the eight leading inputs. The chosen path begins at seed 443119, draw 799588 counting from zero and orientation word 475390. It uses 51 two-swap and 167 three-swap moves. The final Z order breaks the original orbit symmetry.

I found 36 admissible outer placements for these matrices. Ordinary starts and preassigned starts with penalties 250 and 15,000 attained the diameter target 1, 24 and 24 times in 24 starts each. Two further batches of 64 starts per group both gave 1, 64 and 64. After 18,000 attempts at seed 464013 and 23,000 steps at 464205 with local descent the edge count reached 334 summed over checks, up from 333. All twelve projected checks stay connected after any one edge deletion.

Any two qubits have at most nine others sharing no check with either. At squared diameter twelve each double site could have at most four distant sites. Translate the lexicographically first to the origin. At least 17 others must lie among the 21 lexicographically positive lattice points of squared norm at most twelve. None of the 5,985 subsets of size 17 has at most four distant partners per point. Thus sqrt(13) is optimal for these checks on 22 double sites of a unit triangular lattice.

## Evidence trail

The file reports witnessed upper bounds. X [2, 21, 43] at seed 443013 and Z [8, 21, 35] at seed 443014 survived 2,100,000 surrogate trials each. HiGHS MILP and an independent SAT check confirmed exact distance three on both sides. The first unrestricted sample had 456 weight-three and 5,242 weight-four logicals and corrected 3,198 doubles. The selected counts are 450, 5,260 and 3,276. Its starting orbit match had 450, 5,301 and 3,213 respectively.

## Dead ends

A compact alternative had 5,227 weight-four logicals but corrected only 3,238 doubles. A six-place basis scored 0.038730480 locally but failed spacing at five places. Rotation and a small translation gave 0.038729245 with spacing maintained when rounded to three through ten places. Keep ten for routing. Continuous optimality is open.

## Tools

GPT-6 in Codex assisted with research, proofs, software and writing. I used Python, NumPy, Numba, SciPy, the challenge kit, HiGHS and SAT. Searches ran sequentially with up to two threads for layout table generation under light load.

## Reproduction

Use the explicit X and Z column lists in the submitted JSON provenance. Convert each label to six bits with bit zero in row zero. All 36 cross intersections are even. For these indices in qubit order, multiply the first index by (9789984985,2039071847) and the second by (3129104473,9497911623). Add the two vectors and (13564,105980), then divide by ten billion. Coincident qubits occupy separate layers.

```text
(1,2) (0,-2) (3,-2) (-2,2) (3,-2) (-2,2) (2,1) (-1,-1) (2,1) (-1,-1) (3,-1)
(-2,1) (3,-1) (-2,1) (1,-2) (0,2) (-1,1) (-1,0) (1,-1) (2,-1) (1,1) (0,1)
(2,0) (2,0) (0,0) (1,0) (0,2) (1,-2) (1,2) (0,-2) (2,-1) (0,1) (-1,2)
(0,-1) (2,-2) (-1,2) (2,-2) (-1,1) (1,0) (0,0) (0,-1) (1,1) (1,-1) (-1,0)
```

```sh
python verify/qldpc_verify.py codes/44-32-3.json
python verify/gate_changed.py --seed 443022 codes/44-32-3.json
python verify/gate_changed.py --seed 443023 codes/44-32-3.json
```
