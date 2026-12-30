# [[49,37,3]] bilayer CSS code with 25 sites

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

The layout of #19488 filled all 24 sites, so adding one physical qubit needs at least one more site at two layers. Can we keep maximum check diameter four on a unit triangular lattice? I sought the smallest maximum row weight in the bilayer CSS cell at any weight, then the fewest weight-three logical errors at that cap, then more double errors corrected.

## What was searched

Take a binary CSS code with n at most 49, k at least 37 and distance at least three. For independent X rank r and Z rank s the unit vectors span a quotient modulo the Z row space of dimension k+r. Pick a basis from these vectors. The corresponding X columns are distinct and nonzero by distance, so k+r <= 2^r-1. Both ranks are at least six and their sum is at most twelve. Thus r=s=6, n=49 and k=37. Each nonzero row combination acts on at least 43-31=12 of the basis columns, ruling out weight-one or weight-two stabilizers. All 49 columns on each side must therefore be distinct and nonzero. This strengthens the stabilizer bound to 18.

The lightest 49 such labels weigh 128 in total. At maximum check weight 22, let U be the fourteen missing nonzero labels and V their bitwise complements in six bits. Each bit occurs at most four times in V, since it occurs at least ten times in U. Enumerate zero or one empty label, subsets of singleton labels, then all selections of distinct labels of weights two to five within the remaining total budget of 24. Keep the sets of fourteen satisfying all six bit budgets. This covers 708,845 sets.

Count zero-XOR triples for each set. Each missing label removes 31 triples from the full 651. Adding back pairs and subtracting internal triples leaves 308 minus the number of triples in U. The minimum is 299 and 510 sets attain it. I used V = {0,1,2,4,8,10,16,17,18,27,32,36,37,44} on both sides. A mixed weight-three logical must be YYY on a common triple. The two families of index triples are disjoint, attaining 598 up to phase.

### Matching at fixed diameter

Discard just the singly occupied site for this lower bound. Distinct nonzero labels on the other sites remain distinct and nonzero. On the unit triangular lattice with 24 double sites, suppose squared check diameter is at most 13. Call sites farther apart than this far neighbors. Their row supports must be disjoint. Each site uses at least two bits on each side, leaving at most 15 labels for far sites, hence at most seven far neighbors. Two sites use at least three bits and have at most three common far neighbors.

Pick the two farthest sites. At least ten of the remaining 22 sites must be near both, so the squared separation is at most 52. By symmetry use endpoints (0,0),(i,j) with 0 <= j <= i <= 7 in the norm i*i+i*j+j*j. I enumerated the intersection of both disks at that separation in the box [-9,9] squared, adding sites in order and pruning by separation and the two far-neighbor bounds. No set of 24 survives. Squared distance 16 is next and the submitted indices attain it. This bound concerns the specified occupancy and lattice.

I sampled the 25 nearest sites to centers with both axial coordinates in {0,1/12,...,1}, resolving ties. I marked one site to hold one qubit, requiring it to have a neighbor beyond squared distance 16. There were 1,307 marked patches up to lattice symmetry. I used two with 21 far pairs and 57 nearest-neighbor edges each. At the constrained sites I assigned distinct labels disjoint in bits across far pairs, then sampled 256 admissible orders per seed using random swaps. Two orders specify 24 pairs plus one unpaired qubit per side. Each reversal contributes the outer product of two label differences, so solving 36 binary equations gives all commuting orientations for that pairing.

Twelve streams 493211 through 493222 each tried 2,000,000 pairings. I selected the patch by the parity of the integer part of seed/2. Odd seeds use V = {0,1,2,4,6,8,9,16,18,29,32,36,43,48}. I kept ten starts per stream from 5,544 commuting matches. I exchanged Z labels on disjoint pairs with the same X difference and zero total Z difference, or the transposed condition. Both preserve commutation. I rejected far conflicts and ranked by fewer triples, more double recoveries and fewer weight-four logicals, in that order.

Stream 493212, zero-based sample 1731303, orientation word 1841292 took 103 two-pair and 164 three-pair moves. Placing the constrained qubits first, I tried 18,000 site swaps with seed 500012 and 23,000 further moves with seed 500205. The final layout has 445 nearest-neighbor edges summed across checks. Each projected check survives deletion of any one edge.

## Evidence trail

The data file reports witnessed upper bounds. X [8, 31, 41] and Z [4, 36, 38] survived 2,100,000 surrogate trials each at seeds 493013 and 493014. HiGHS MILP and a separate SAT check confirm distance three on both sides. The selected path went from 599 weight-three logicals, 8,190 weight-four logicals and 3,622 recovered doubles to 598, 8,165 and 3,688 out of 10,584. I count one representative per syndrome after prioritizing single errors. Nontrivial stabilizers have weight at least 18, so distinct double errors with equal syndromes cannot be degenerate.

## Dead ends

Ten symmetry-based controls reached 3,671 recovered doubles at 598 triples. None of the 5,544 constrained matches attained 598 before exchanges. A compact alternative with 8,113 weight-four logicals recovered 3,665 doubles. Four-pair moves did not improve recovery, but extending the three-pair search added two. A six-place basis gave local g=0.026546542 but rounding to five places violated spacing. The selected g=0.026545664 keeps valid spacing at three through ten places. Retain all ten for routing. Continuous optimality remains open.

## Tools

I used NumPy, Numba, PySAT, SciPy, the QEC Challenge research kit and verifier, with GPT-6 in Codex for the search, checks and writing.

## Reproduction

The construction string in `codes/49-37-3.json` gives both ordered decimal column lists. Put bit j of each label in row j, starting at zero. To reconstruct the layout, multiply each row vector below by the integer matrix with rows (9497917886,3129095051) and (2039083138,9789985698), add (833964,-1176285), then divide both components by 10^10. Site (0,-2) holds a single qubit. Each other site holds two on different layers.

```text
(1,2) (-2,0) (3,-1) (-2,3) (1,-2) (-2,3) (0,-2) (0,3) (2,-2) (-1,3)
(1,-2) (0,3) (2,-2) (-1,3) (-1,-1) (2,1) (1,-1) (0,1) (-2,0) (2,1)
(-2,1) (2,-1) (-1,-1) (1,2) (1,1) (-1,0) (-2,1) (3,-1) (-1,2) (-1,2)
(2,-1) (2,0) (-1,0) (-1,1) (-2,2) (0,2) (0,-1) (0,0) (0,2) (1,0)
(-1,1) (1,0) (0,1) (1,1) (2,0) (0,0) (-2,2) (0,-1) (1,-1)
```

```sh
python verify/qldpc_verify.py codes/49-37-3.json
python verify/gate_changed.py --seed 493022 codes/49-37-3.json
python verify/gate_changed.py --seed 493023 codes/49-37-3.json
```
