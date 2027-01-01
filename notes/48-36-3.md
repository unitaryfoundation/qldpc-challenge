# [[48,36,3]] bilayer CSS code with 24 doubly occupied sites

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

The last free position in the two-layer layout of #19465 suggested adding a physical qubit without increasing the diameter. A new column cannot simply be appended to both matrices. Its nonzero outer product would spoil commutation. I redesigned the columns for the bilayer CSS cell at any weight. The aim was maximum check weight 21, the least possible number of weight-three logical errors at that cap, and then good double-error recovery.

## What was searched

Take a binary CSS code with n at most 48, k at least 36 and distance at least three. For independent X rank r and Z rank s the coordinate unit vectors span a quotient modulo the Z row space of dimension k+r. Pick a basis from these vectors. The corresponding X columns are distinct and nonzero by distance, so k+r <= 2^r-1. Both ranks are at least six and their sum is at most twelve. Thus r=s=6, n=48 and k=36. Each nonzero row combination acts on at least 42-31=11 of the basis columns, ruling out weight-one or weight-two stabilizers. All 48 columns on each side must therefore be distinct and nonzero. This strengthens the stabilizer bound to 17.

The lightest 48 such columns weigh 124 in total. With maximum row weight 21, let U be the fifteen omitted labels and V their bitwise complements on six bits. Each bit occurs at most four times in V, since it occurs at least eleven times in U. I enumerated every V of size fifteen including the possibility of an empty label. The total weight is at most 24. After the empty label and six singletons the cheapest eight labels cost sixteen, so no member can have weight above four. Loop over zero or one empty label, subsets of singletons and the remaining distinct pairs, triples and quadruples within the budget. Filter by the six bit counts.

For each of the 19,025 sets I counted zero-XOR triples. Each missing label removes 31 triples from the full 651. Adding back pairs and subtracting internal triples leaves 291 minus the triple count in U. The minimum is 283, attained by 90 sets. In this entry, write (a,b,c,d,e,f)=(1,8,2,16,4,32), concatenation denoting OR. Then V consists of zero, all six singletons, ab, ce, cf, de, df, ef, abc and abd. I used the same set on each side. A mixed logical of weight three must be YYY on a common triple. The two index families are disjoint, attaining 566 up to phase. The bit cap matters for this optimum.

### Matching at fixed diameter

On the unit triangular lattice with 24 double sites, suppose squared check diameter is at most 13. Call sites farther apart than this far neighbors. Their row supports must be disjoint. Each site uses at least two bits on each side, leaving at most 15 labels for far sites, hence at most seven far neighbors. Two sites use at least three bits and have at most three common far neighbors.

Pick the two farthest sites. At least ten of the remaining 22 sites must be near both, so the squared separation is at most 52. By symmetry use endpoints (0,0),(i,j) with 0 <= j <= i <= 7 in the norm i*i+i*j+j*j. I enumerated the intersection of both disks at that separation in the box [-9,9] squared, adding sites in order and pruning by separation and the two far-neighbor bounds. No set of 24 survives. Squared distance 16 is next and the submitted indices attain it. This bound concerns the specified occupancy and lattice.

I sampled the 24 nearest sites to centers with both axial coordinates in {0,1/12,...,1}, resolving all ties. There were 70 shapes up to lattice symmetry. The first two sorted by far pairs above 16 and then decreasing nearest-neighbor count had 16 and 17 far pairs. I assigned distinct labels at the constrained sites, keeping bit supports disjoint across far pairs, then sampled 256 admissible orders per seed by random swaps. Two orders specify 24 pairs on each side. A reversal contributes the outer product of the two differences, so solving 36 binary equations gives all commuting orientations for that pairing.

Ten streams 483211 through 483220 each tried 2,000,000 pairings, alternating the two shapes. I kept twelve starts per stream from 4,804 commuting matches. Within a move I exchanged Z labels on two or three disjoint pairs with the same X difference and zero total Z difference, also trying the transposed criterion. Both preserve commutation. I rejected far conflicts and ranked by fewer triples, more double recoveries, then fewer weight-four logicals. Stream 483218, zero-based sample 696731, orientation word 3368417 took 60 two-pair and 104 three-pair moves. Permuting qubits between sites and scoring connectivity gave 445 nearest-neighbor edges summed across checks. Each projected check survives deletion of any one edge.

## Evidence trail

The data file reports witnessed upper bounds. X [16, 28, 41] and Z [6, 9, 39] survived 2,100,000 surrogate trials each at seeds 483013 and 483014. HiGHS MILP and a separate SAT check confirm distance three on both sides. The selected path went from 570 weight-three logicals, 7,526 weight-four logicals and 3,559 recovered doubles to 566, 7,475 and 3,641 out of 10,152. I count one representative per syndrome after prioritizing single errors. Nontrivial stabilizers have weight at least 17, so equal syndromes of distinct doubles cannot be degenerate.

## Dead ends

The best of ten symmetry-based control streams at 566 recovered 3,599 doubles. A compact alternative with 7,447 weight-four logicals recovered 3,629 doubles. Four-pair exchanges did not improve the best recovery. A six-place basis gave local g=0.026367174 but rounding to five places violated spacing. The selected g=0.026366365 keeps spacing valid at three through ten places. Retain all ten for routing. Continuous optimality remains open.

## Tools

I used NumPy, Numba, PySAT, SciPy, the QEC Challenge research kit and verifier, with GPT-6 in Codex for the search, checks and writing.

## Reproduction

The construction string in `codes/48-36-3.json` gives both ordered decimal column lists. Put bit j of each label in row j, starting at zero. To reconstruct the layout, multiply each row vector below by the integer matrix with rows (9497880614,3129189009) and (2038983132,9790000398), add (257251,-1915935), then divide both components by 10^10. Each site holds two qubits on different layers.

```text
(2,1) (-1,-1) (0,-2) (-1,3) (1,-2) (-2,3) (0,3) (0,-2) (2,1) (-2,0) (-2,2) (0,-1)
(0,0) (0,0) (-2,0) (1,2) (0,-1) (2,0) (-2,3) (2,-2) (0,1) (0,2) (1,-1) (1,0)
(1,1) (-1,0) (0,3) (2,-2) (1,2) (-1,-1) (0,2) (-2,1) (-1,1) (-1,2) (-1,3) (1,-2)
(1,0) (0,1) (-1,2) (-1,1) (2,-1) (2,0) (1,1) (1,-1) (2,-1) (-2,2) (-2,1) (-1,0)
```

```sh
python verify/qldpc_verify.py codes/48-36-3.json
python verify/gate_changed.py --seed 483022 codes/48-36-3.json
python verify/gate_changed.py --seed 483023 codes/48-36-3.json
```
