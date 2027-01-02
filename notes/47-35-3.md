# [[47,35,3]] bilayer CSS code on 24 sites

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

PR #19459 fills 23 double sites. The next qubit needs another site. I wanted to keep maximum check weight twenty, attain the minimum weight-three count at that cap and see how much diameter this costs. I used 23 double sites and one singleton, with nearest-neighbor redundancy and spacing stable under coordinate rounding.

## What was searched

Consider binary CSS codes with n at most 47, k at least 35 and distance at least three. Take independent checks. For X rank r there are k+r coordinate vectors independent modulo the Z row space. Their X columns must be nonzero and distinct. Hence k+r <= 2^r-1. Both ranks are at least six and sum to at most twelve. This forces n=47, k=35 and both ranks six.

A shortest nonzero pure X stabilizer supported on h at most two coordinates would give Z column rank h-1 there. A second dependency would yield a shorter stabilizer by distance. On the outside the X column rank is then at most five, but the outside unit vectors span 47-h-(6-h+1)=40 dimensions modulo the Z row space. Five rows cannot supply 40 distinct nonzero columns. Interchanging sides excludes both kinds of short stabilizer.

Each side needs 47 distinct nonzero six-bit labels of total weight at least 6+30+60+24=120. Thus some check weighs at least twenty. Equality in the maximum forces all rows to have weight twenty. Take all 41 labels of weights one through three and six labels of weight four. The two missing bits of each added label form an edge. Every bit is omitted twice, so the graph is two triangles or a six-cycle. Across the 70 labelled choices the counts per side are as follows.

| Omitted pairs | Sets | Zero-sum triples | Zero-sum quadruples |
|---|---:|---:|---:|
| Two triangles | 10 | 269 | 2927 |
| Six-cycle | 60 | 271 | 2921 |

For a direct count, look up the XOR of each pair in the set and divide the hit count by three. Pairs of pairs with equal XOR count quadruples three times each. Every nonidentity stabilizer weighs at least sixteen since at most 31 labels lie in a kernel of a nonzero linear functional. Each triple gives a pure logical. A mixed weight-three logical must be YYY on an index triple common to both sides. Here both sides use triangles on bits 0,1,2 and 3,4,5 and share no index triple. The minimum of 538 physical weight-three logicals up to phase follows.

Swapping the two three-bit halves leaves three fixed columns and 22 pairs. For the control, permute the pairs and fixed points separately and solve the linear cross parity equations for orientation words. Seeds 473003 through 473006 allowed all pair permutations. Seeds 473020 through 473022 preserved the group of weights one and two. Seeds 473030 through 473032 preserved the weight-one group. For 16,000 permutations per seed I counted 2,392,064 commuting matches with repetitions. Of these 47,978 attained 538 and the best of those corrected 3,515 doubles.

### Why the diameter increases on this lattice

On the unit triangular lattice call sites far if their squared distance exceeds thirteen. If all checks have squared diameter at most thirteen, far sites must have disjoint row supports on each side. A double site uses at least two bits, leaving room for at most fifteen nonzero labels or seven far double sites. Two double sites use at least three bits, so they have at most three common far double sites.

First ignore the singleton. Translate one endpoint of a diametral pair of sites to zero. At least nine of the remaining 21 double sites are near both ends. Thus the squared site diameter D is at most 52. The other endpoint (i,j) can have 0<=j<=i<=7 by symmetry. Choose 21 sites in order in both squared-radius-D disks using norm i*i+i*j+j*j, coordinates in [-9,9], the diameter restriction and both far-neighbor bounds. There are 283 sets and 93 after lattice symmetry and translation.

Any row meeting the singleton uses nineteen more qubits, so at most thirteen double sites are far from it. Consequently it shares a near neighbor with the origin, and [-9,9] covers its coordinates too. The singleton and a double site have at most seven common far sites. The singleton and two doubles have at most three. Applying these bounds and identifying symmetries fixing the singleton gives 2,901 extensions.

Assign six Boolean row bits to each site with far neighbors. Require at least two bits per double, one per singleton and disjoint masks across far pairs. With f far qubits a site uses at most six minus the bit length of f bits. At most one double site's mask can lie in any pair of bits, at most three in any triple. Where two pairs of doubles form a complete bipartite far graph their sides occupy complementary triples. Fix the first such split by bit symmetry.

For each SAT model try to match every constrained qubit to a distinct nonzero submask of its site's bits, allowing all 63 labels. If an augmenting path fails, the reached sites have fewer available labels than qubits. Add a clause requiring some reached site to use a bit outside its current mask. Repeat to exhaustion. Every extension failed, with no undecided case. Since the next squared lattice distance after thirteen is sixteen, the ideal check diameter is at least four in this occupancy model at maximum weight twenty.

### Matching on the new patch

For centers (i/12,j/12) with i,j from 0 through 12, take the nearest 24 lattice points including all ways of breaking ties. Try each singleton with a far partner at bound sixteen. Identify symmetries and translations. There are 999 marked patches in this sample. Sort by far pairs, decreasing unit edges and then pairs at squared distance sixteen. I tried two patches with 16 and 17 far pairs respectively. The latter has 55 unit edges, nine constrained doubles and a constrained singleton.

Use fixed feasible starts and make 256 assignments per seed by 160 attempted swaps each, rejecting support intersections across far pairs. Alternate the patches at seeds 473211 through 473220. With each seed increased by 100, draw two assignments independently, shuffle the internal Z labels and solve 36 cross parity equations for 23 within-site orientation bits. Reversing a pair adds the outer product of the two label differences. With 2,000,000 draws per seed I found 2,621 commuting matches. The smallest weight-three count was 539.

Keep up to twelve matches per seed with at most 545 weight-three errors. Two disjoint transpositions cancel their parity changes when differences agree on each side. For three pairs require constant differences on one side and zero sum on the other. Preserve all far exclusions. Cap weight-three errors at 540 or the current count if higher during two-pair search, and 540 in three-pair search. Expand each Z list once per start, preferring fewer weight-three errors, more correctable doubles, fewer weight-four errors and then Z order.

| Pairs swapped | Starts | Maximum expansions each | Best doubles corrected at 538 |
|---:|---:|---:|---:|
| 2 | 120 | 360 | 3515 |
| 2 | 16 | 2300 | 3522 |
| 3 | 32 | 550 | 3531 |
| 3 | 8 | 2600 | 3541 |
| 2 | 8 | 1800 | 3541 |

Restart the leading sixteen inputs and retain both recovery and weight-four leaders from each. Restart the top eight inputs for longer three-pair walks. The selected path starts at seed 473216, draw 588902 from zero, orientation word 7221556. It uses 137 two-pair and 197 three-pair moves.

Random starts attained squared diameter sixteen in 6 of 24, 6 of 48 and 5 of 48 runs. Preassigned starts succeeded in every run with either penalty 250 or 15000. The selected layout came from 18000 random-start proposals at seed 480018 then 23000 at seed 480105, with local descent. Every projected check remains connected after deleting any one nearest-neighbor edge.

## Evidence trail

The file reports upper bounds. X [1, 22, 25] at seed 473013 and Z [7, 14, 31] at seed 473014 survived 2,100,000 surrogate trials each. HiGHS MILP and SAT confirmed exact distance three on both sides. The first control had 539 weight-three and 6,892 weight-four logicals and corrected 3,448 of 9,729 doubles. The selected counts are 538, 6,852 and 3,541. Its initial perimeter match had 540, 6,888 and 3,466.

## Dead ends

A compact alternative with 6,829 weight-four errors recovered 3,518 doubles. A six-place layout scored 0.026180173 locally but failed spacing at five places. The selection gives 0.026179369 and passes spacing at three through ten places. Keep ten for routing. Continuous optimality is open.

## Tools

GPT-6 in Codex assisted with research, proofs, software and writing. I used Python, NumPy, Numba, SciPy, the challenge kit, HiGHS, PySAT and SAT. The searches ran serially with at most two threads for layout table generation under light load.

## Reproduction

Read the submitted X and Z column lists in provenance with bit zero in row zero. For the following sites in qubit order multiply the first index by (9497880614,3129189009) and the second by (2038983132,9790000398). Add the vectors and (257251,-1915935), then divide by ten billion. Coincident qubits occupy different layers.

```text
(2,1) (-2,3) (0,3) (2,1) (0,3) (1,0) (0,-2) (1,-2) (-2,1) (-2,0) (-1,0)
(2,-2) (0,1) (0,0) (-2,3) (1,2) (-1,3) (-1,2) (-1,-1) (1,-1) (-1,1) (1,1)
(-2,2) (2,0) (2,0) (-1,0) (0,-1) (-2,1) (2,-2) (2,-1) (2,-1) (0,1) (-1,1)
(-1,2) (1,-1) (0,2) (-2,2) (0,2) (0,0) (-2,0) (1,1) (1,-2) (1,0) (0,-1)
(-1,3) (1,2) (-1,-1)
```

```sh
python verify/qldpc_verify.py codes/47-35-3.json
python verify/gate_changed.py --seed 473022 codes/47-35-3.json
python verify/gate_changed.py --seed 473023 codes/47-35-3.json
```
