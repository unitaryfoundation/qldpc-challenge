# [[46,34,3]] bilayer CSS code on 23 double sites

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

PR #19453 uses 22 double sites and a singleton. Can we fill the 23rd site while keeping the squared check diameter at thirteen in the unit triangular lattice? I sought the smallest maximum check weight, then as few weight-three logical errors as possible at that cap, then a compact layout without bridges and good double-error recovery.

## What was searched

Consider binary CSS codes with n at most 46, k at least 34 and distance at least three. Take independent checks. For X rank r there are k+r coordinate vectors independent modulo the Z row space. Their X columns must be nonzero and distinct. Hence k+r <= 2^r-1. Both ranks are at least six and sum to at most twelve. This forces n=46, k=34 and both ranks six.

A shortest nonzero pure X stabilizer supported on h at most two coordinates would give Z column rank h-1 there. A second dependency would yield a shorter stabilizer by distance. On the outside the X column rank is then at most five, but the outside unit vectors span 46-h-(6-h+1)=39 dimensions modulo the Z row space. Five rows cannot supply 39 distinct nonzero columns. Interchanging sides excludes both kinds of short stabilizer.

Each side needs 46 distinct nonzero six-bit labels. At least 6+30+60+20=116 ones force some check to weigh at least twenty. At this cap start with all 41 labels of weight at most three. Remove a,b,t labels of weights one, two and three and add c,d,e labels of weights four, five and six. Then c+d+e=5+a+b+t and 3a+2b+t+d+2e<=4. I enumerated these choices, indexing omitted triples by their six row degrees and rejecting rows over twenty.

| Total weight | Feasible sets | Minimum zero-sum triples | Minimizers |
|---|---:|---:|---:|
| 116 | 1581 | 254 | 60 |
| 117 | 23810 | 252 | 180 |
| 118 | 134895 | 250 | 60 |
| 119 | 361590 | 248 | 420 |
| 120 | 402417 | 246 | 270 |

For the complement T among 63 nonzero labels the triple count of the selected set equals 651-31*17+136 minus the triple count in T, by inclusion and exclusion. Every nontrivial stabilizer weighs at least fifteen because at most 31 labels lie in the kernel of a nonzero functional. Each triple gives a pure logical. A mixed logical on three coordinates must use all three on both sides, so each common index triple adds one YYY. The minimum physical count up to phase at this cap is 492. Here the two triple families are disjoint.

For a control remove 22,36,50 and add 23,30,39,46,51,53,58,60 to the 41 short labels. Swapping the two three-bit halves leaves two fixed columns. Permute the pairs and fixed points separately and solve the linear cross parity equations for orientation words. Seeds 463003 through 463006 allowed all pair permutations. Seeds 463020 through 463022 preserved the weight-at-most-two class, and 463030 through 463032 preserved the weight-one class. Each used 16,000 permutations. Of 2,588,672 commuting matches including repetitions, 143,896 attained 492.

For a unit triangular lattice, call sites far when their squared distance exceeds the target bound. A double site uses at least two bits on either side. Its far neighbors must use the remaining bits, so there are at most fifteen possible labels or seven other sites. Two double sites together use at least three bits, leaving room for at most three common far neighbors.

I enumerated 23-site sets obeying these necessary conditions. Translate one end of a diametral pair to zero. At least nine of the other 21 sites must be near both ends. Thus the squared site diameter D is at most four times the bound. By lattice symmetry the other end (i,j) has 0<=j<=i<=7 for bounds 12 and 13. Enumerate the remaining 21 points from the intersection of the two squared-radius-D disks, using norm i*i+i*j+j*j and coordinates in [-9,9]. Prune subsets violating D, either far-degree bound or the required number of sites. At bound 12 no sets survive. At 13 there are 283 before identifying equivalent sets, 93 up to translation and dihedral symmetry. This proves the lower bound sqrt(13) for ideal check diameter with 23 double sites. The construction attains it before decimal adjustment.

I screened perimeter patterns using complementary triples of bits on opposite sides of complete bipartite far subgraphs with two or more sites per side. For both matrices replace 14,22,26,37 among the 41 short labels with 15,23,27,29,39,46,54,58,60. I used two SAT-derived assignments as starts. Random swaps must keep the supports disjoint between far sites. Make 256 cards per seed with 160 attempted swaps per card. For seeds 463211 through 463220 alternate the two starts. With seed increased by 100, draw two cards independently with replacement, randomly permute the internal Z columns and solve the 36 cross equations for 23 within-site orientations. Reversing a pair adds the outer product of its X and Z differences.

In 2,000,000 draws per seed there were 19,008 commuting matches. Only one already attained 492. It corrected 3,474 double errors. Retain at most 30 matches per seed with at most 498 weight-three errors, ordered by that count, decreasing double recovery, weight-four count, draw index and orientation word.

Swapping two disjoint pairs with equal differences on each side cancels their parity changes. For three disjoint pairs require a constant difference on one side and zero sum of differences on the other. Preserve perimeter constraints. Allow up to 494 weight-three errors or the current count if higher during two-pair search. Cap the three-pair search at 494. Expand each Z list once per start, preferring fewer weight-three errors, more correctable doubles, fewer weight-four errors and then Z order.

| Pairs swapped | Starts | Maximum expansions each | Best doubles corrected at 492 |
|---:|---:|---:|---:|
| 2 | 134 | 650 | 3517 |
| 2 | 16 | 4000 | 3522 |
| 3 | 32 | 1200 | 3528 |
| 3 | 8 | 6000 | 3528 |
| 2 | 12 | 3000 | 3528 |

Restart the leading sixteen inputs and retain both recovery and weight-four leaders from each. Restart the top eight inputs for the longer three-pair search. The selected path starts at seed 463214, draw 1720121 counting from zero, orientation word 5009790. It uses 86 two-pair and 40 three-pair moves.

For this pairing, ordinary starts and preassigned starts with penalties 250 and 15000 attained the target diameter 0,24,24 times in 24 trials per group. Two more rounds each gave 0,48,48 in 48 trials per group. The selected layout uses 18000 proposals at seed 481002 then 23000 at 481204 with local descent. All twelve projected checks remain connected after any one edge deletion.

## Evidence trail

The file reports witnessed upper bounds. X [24, 29, 39] at seed 463013 and Z [18, 26, 41] at seed 463014 survived 2,100,000 surrogate trials each. HiGHS MILP and SAT confirmed exact distance three on both sides. The first control had 496 weight-three and 6,283 weight-four logicals and corrected 3,462 of 9,315 doubles. The selected counts are 492, 6,330 and 3,525. Its own initial perimeter match had 497, 6,334 and 3,456.

## Dead ends

The best recovery match had one bridge in its compact layout. I traded three correctable doubles for a bridge-free design. A compact alternative with 6,298 weight-four errors recovered 3,484 doubles and had three bridges. A six-place layout scored 0.039361955 locally but violated spacing at five places. The selection gives 0.039360685 and passes spacing at three through ten places. Keep ten for routing. Continuous optimality is open.

## Tools

GPT-6 in Codex assisted with research, proofs, software and writing. I used Python, NumPy, Numba, SciPy, the challenge kit, HiGHS, PySAT and SAT. The searches ran serially with at most two threads for layout table generation under light load.

## Reproduction

Read the submitted X and Z column lists in provenance with bit zero in row zero. For the following sites in qubit order multiply the first index by (9789998198,2039013315) and the second by (3129161769,9497893800). Add the vectors and (-5761,199165), then divide by ten billion. Coincident qubits occupy different layers.

```text
(0,-2) (3,-2) (0,-2) (2,1) (1,-2) (3,-2) (1,-2) (1,2) (-2,1) (2,-2) (-1,0)
(2,-2) (2,-1) (2,-1) (-2,3) (-2,2) (2,0) (-1,1) (2,1) (0,-1) (0,0) (1,2)
(-1,2) (1,0) (2,0) (1,-1) (-2,0) (-2,0) (-1,-1) (-1,-1) (0,0) (1,0) (0,1)
(0,2) (-2,1) (-1,1) (0,2) (1,-1) (-2,3) (-2,2) (0,-1) (1,1) (-1,0) (-1,2)
(1,1) (0,1)
```

```sh
python verify/qldpc_verify.py codes/46-34-3.json
python verify/gate_changed.py --seed 463022 codes/46-34-3.json
python verify/gate_changed.py --seed 463023 codes/46-34-3.json
```
