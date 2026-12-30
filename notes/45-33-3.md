# [[45,33,3]] bilayer CSS code with one singleton site

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

The parameter point in PR #19431 fills all 22 sites. The next physical qubit needs a new site, and twelve checks of weight eighteen would leave too little capacity. I set out to keep the largest check weight at nineteen, minimize weight-three logicals at that cap and retain the ideal triangular lattice diameter sqrt(13).

## What was searched

Consider binary CSS codes with n at most 45, k at least 33 and distance at least three. Take independent checks. For X rank r there are k+r coordinate vectors independent modulo the Z row space. Their X columns must be nonzero and distinct. Hence k+r <= 2^r-1. Both ranks are at least six and sum to at most twelve. This forces n=45, k=33 and both ranks six.

A shortest nonzero pure X stabilizer supported on h at most two coordinates would give Z column rank h-1 there. A second dependency would yield a shorter stabilizer by distance. On the outside the X column rank is then at most five, but the outside unit vectors span 45-h-(6-h+1)=38 dimensions modulo the Z row space. Five rows cannot supply 38 distinct nonzero columns. Interchanging sides excludes both kinds of short stabilizer.

Each side needs 45 distinct nonzero six-bit labels of total weight at least 6+30+60+16=112. Thus some check weighs at least nineteen. At that cap start with all 41 labels of weights one through three. Remove b pairs and t triples, add c,d,e labels of weights four, five and six. Then c+d+e=4+b+t and 2b+t+d+2e<=2. A singleton removal would cost three units. Enumerate these choices subject to the row cap.

| Total weight | Feasible sets | Minimum zero-sum triples | Minimizers |
|---|---:|---:|---:|
| 112 | 330 | 239 | 90 |
| 113 | 3030 | 237 | 180 |
| 114 | 7495 | 235 | 210 |

For the complement T among 63 nonzero labels the triple count of the selected set equals 651-31*18+153 minus the triple count in T, by inclusion and exclusion. Every nontrivial stabilizer has weight at least fourteen because at most 31 labels lie in the kernel of a nonzero linear functional. Each zero-sum triple therefore gives a pure logical. Each triple common to both index families adds one YYY. The minimum physical weight-three logical count up to phase is 470 and the two families here are disjoint.

For both label sets remove 7 and 56, then add 63 XOR (2^i + 2^(3+j)) for i,j from 0 through 2 excluding j=pi(i). I used the identity pi at odd seeds and the transposition (01) at even seeds. Swapping the low and high three bits pairs columns, leaving three or five fixed points. The first search permuted the pairs and fixed points separately and solved linear cross parity equations for all orientation words. Seeds 453003 through 453008 were unrestricted within those groups, 453020 through 453023 preserved the combined weight-one and weight-two group, and 453030 through 453033 preserved the singletons. Each used 24,000 permutations. Of 1,957,888 commuting matches including repeats and symmetries, 47,384 reached 470.

Take the 22 lattice points closest to (1/2,0) and add a singleton at (3,0). No two sites at squared distance above thirteen may share a check. Nineteen distant pairs involve fourteen sites. I assigned the two sides independently. Use these four groups of two sites each, in this order.

```text
A,B  (-2,1)  (-2,2)
C,D  (-1,-1) (0,-2)
a,b  (3,-1)  (3,-2)
c,d  (2,1)   (1,2)
```

Choose triples of bits U,V sharing two bits. The four groups use subsets of U,V,complement(U),complement(V), respectively. At A,C,a,c take submasks with at least two bits, disjoint across A,c and C,a. At B,D,b,d independently draw submasks of size two or three. Use the two bits outside the union of U,V as the singleton label. Each of the five remaining constrained sites is far from exactly one of B,D,b,d or the singleton. Give it the complementary mask. Randomize the permitted labels for each slot. Match the 27 slots in order of increasing choice count by augmenting paths.

Seeds 453211 through 453220 each produced 96 feasible assignments. With the seed incremented by 100, draw two assignments independently with replacement and randomly pair the 18 interior columns. For each of 2,000,000 draws per seed, solve all 36 cross parity equations for the 22 binary choices of Z order within double sites. Reversing one pair adds the outer product of the X and Z differences. I found 1,356 commuting matches, 195 with at most 472 weight-three errors, 32 with exactly 470. At 470 the best corrected 3,361 double errors.

Swapping two disjoint pairs with equal differences on each side cancels the parity changes. For three disjoint pairs require a constant difference on one side and zero sum of differences on the other. Preserve the perimeter constraints. Allow intermediate states up to 472 and expand once per Z list per start, prioritizing fewer weight-three errors, more correctable doubles, fewer weight-four errors and then Z order. The first two stages used two pairs, the next two used three.

| Starts | Expansions per start at most | Best doubles corrected at 470 |
|---:|---:|---:|
| 195 | 650 | 3394 |
| 16 | 4000 | 3394 |
| 32 | 1200 | 3397 |
| 8 | 6000 | 3398 |

Restart the leading sixteen inputs, retain both leaders by double recovery and by weight-four count from each and finally restart the leading eight inputs. The selected path starts at seed 453212, draw 689899 counting from zero, orientation word 1479008. It uses 119 two-pair and 119 three-pair moves.

From ordinary starts and preassigned starts with distance penalties 250 and 15000, the target diameter was attained 0,24,24 times in 24 trials per group. Two further batches with 48 per group gave 0,47,48 and 0,48,48. The chosen layout used 18000 swaps at seed 480006 then 23000 and 31000 proposals at 480309 and 479031, with local descent. All twelve projected checks remain connected after any one edge deletion.

For these checks any two qubits have at most nine others sharing no check with either. If squared diameter were at most twelve, each double site could have at most four distant double sites. Ignore the singleton. Translate the lexicographically first double site to zero. At least 17 others would have to be among the 21 positive lattice points in lexicographic order with squared norm at most twelve. Each of the 5,985 subsets of size 17 contains a point with at least five distant partners. This proves optimal ideal diameter sqrt(13) for the fixed checks on 22 double sites and one singleton in the unit triangular lattice.

## Evidence trail

The file reports witnessed upper bounds. X [11, 18, 32] at seed 453013 and Z [26, 31, 44] at seed 453014 survived 2,100,000 surrogate trials each. HiGHS MILP and SAT confirmed exact distance three on both sides. The first sample had 475 weight-three and 5,739 weight-four logicals and corrected 3,338 of 8,910 doubles. The selected counts are 470, 5,728 and 3,398. Its own initial perimeter match had 471, 5,770 and 3,345.

## Dead ends

Pairing the entire perimeter by inversion left too few labels for the five remaining sites in the samples. Independent assignments solved this. A compact alternative had 5,701 weight-four errors but corrected 3,379 doubles and had four bridges. A six-place layout scored 0.039053234 locally but violated spacing at five places. My selection gives 0.039051989 and passes spacing at three through ten places. Keep ten for routing. Continuous optimality is open.

## Tools

GPT-6 in Codex assisted with research, proofs, software and writing. I used Python, NumPy, Numba, SciPy, the challenge kit, HiGHS and SAT. The searches ran serially with at most two threads for layout table generation under light load.

## Reproduction

Read the submitted X and Z column lists in provenance with bit zero in row zero. For the following sites in qubit order multiply the first index by (9789984985,2039071847) and the second by (3129104473,9497911623). Add the vectors and (13564,105980), then divide by ten billion. Coincident qubits occupy different layers.

```text
(2,1) (1,2) (2,1) (-2,2) (3,0) (-2,2) (-1,-1) (3,-2) (2,-2) (-1,0) (-1,2)
(0,-2) (1,2) (1,0) (0,2) (0,0) (-2,1) (3,-2) (0,-1) (2,0) (-1,2) (1,-1)
(1,1) (-1,1) (-1,-1) (3,-1) (1,-2) (0,0) (1,-1) (0,-1) (-2,1) (3,-1) (1,1)
(1,0) (2,-1) (2,-1) (2,-2) (-1,0) (2,0) (1,-2) (0,2) (0,1) (0,-2) (0,1)
(-1,1)
```

```sh
python verify/qldpc_verify.py codes/45-33-3.json
python verify/gate_changed.py --seed 453022 codes/45-33-3.json
python verify/gate_changed.py --seed 453023 codes/45-33-3.json
```
