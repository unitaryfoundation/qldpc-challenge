# [[50,38,3]] bilayer CSS code with 25 sites

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

The layout in #19503 uses 24 double sites and one single site. I wanted 25 double sites without increasing the ideal check diameter. Appending nonzero columns to both sides violates commutation. Instead I chose the lightest possible set of 50 column labels, then matched the two sides while controlling which sites may share checks.

## What was searched

Take a binary CSS code with n at most 50, k at least 38 and distance at least three. For independent X rank r and Z rank s, the unit vectors span a quotient modulo the Z row space of dimension k+r. Pick a basis from these vectors. The corresponding X columns are distinct and nonzero by distance, so k+r <= 2^r-1. Both ranks are at least six and their sum is at most twelve. Thus r=s=6, n=50 and k=38. Each nonzero row combination acts on at least 44-31=13 of the basis columns, ruling out weight-one or weight-two stabilizers. All 50 columns on each side must therefore be distinct and nonzero. This strengthens the stabilizer bound to 19.

The 50 lightest such columns weigh 132 in total. At maximum check weight 22 each row weighs exactly 22. Keep every label of weights one through three and nine labels of weight four. Each bit occurs in 16 of the first 41 labels, so it occurs six times in the nine selected four-subsets. The complements of the six omitted four-subsets form a simple two-regular graph. Enumerating six edges among fifteen gives 60 six-cycles and ten pairs of triangles.

Each omitted label removes 31 triples of zero XOR from the full 651. Adding back pairs of omitted labels and subtracting triples of omitted labels leaves 326 minus the number of such triples among the omissions. The omitted nonzero labels are the six-bit complements of zero, the unit labels and the six edges. Three of these complements sum to zero exactly when the three edges form a perfect matching. There are two for a six-cycle and none for two triangles. Hence each side needs at least 324 triples. I used the cycle 0,1,2,3,4,5,0 on bit indices for both sides. The index triple families are disjoint. A mixed weight-three logical must be YYY on a common triple, so this attains 648 logical errors of weight three up to phase.

### Matching at fixed diameter

For a lower bound retain any 24 of the double sites. On the unit triangular lattice with 24 double sites, suppose squared check diameter is at most 13. Call sites farther apart than this far neighbors. Their row supports must be disjoint. Each site uses at least two bits on each side, leaving at most 15 labels for far sites, hence at most seven far neighbors. Two sites use at least three bits and have at most three common far neighbors.

Pick the two farthest sites. At least ten of the remaining 22 sites must be near both, so the squared separation is at most 52. By symmetry use endpoints (0,0),(i,j) with 0 <= j <= i <= 7 in the norm i*i+i*j+j*j. I enumerated the intersection of both disks at that separation in the box [-9,9] squared, adding sites in order and pruning by separation and the two far-neighbor bounds. No set of 24 survives. Squared distance 16 is next and the submitted indices attain it. This bound concerns the specified occupancy and lattice.

I generated patches of 25 nearest sites to centers with both axial coordinates in {0,1/12,...,1}, resolving ties. I obtained 93 patches up to symmetry. For squared diameter 16, mark pairs at larger squared separation as forbidden. Far-neighbor screens left 14 patches. SAT gave feasible starting assignments on nine. For each site incident to a forbidden pair require two distinct labels, use each label at most once and forbid common bits across a forbidden pair. The patch used here has 27 forbidden pairs, 54 nearest-neighbor edges and 18 constrained sites.

I generated 256 legal label orders per stream by swaps. For each trial take two orders, shuffle the unconstrained part of the second order and solve the 36 binary commutation equations for 25 reversal bits. Reversing a pair adds the outer product of its two label differences. Streams 503211 through 503222 tried two patches, giving 10,240 matches and 56 retained starts. Streams 503230 through 503247 covered all nine, giving 21,056 matches and 104 more starts. Each stream sampled two million pairings. Odd seeds use the permuted cycle 0,1,2,5,4,3,0.

Exchange two, three or four disjoint pairs of Z columns with equal X differences and zero total Z difference, or apply the transposed condition. This keeps all cross inner products even. I rejected far conflicts, prioritizing fewest triples, more doubles corrected and fewer weight-four logicals. Mixing all three move sizes in a priority queue and expanding 190, 2,000, 12,000 and 28,000 states per start at most gave 3,630, 3,638, 3,641 and 3,641 recoveries at the triple minimum.

The chosen path used stream 503244, zero-based sample 584263 and orientation word 26322231. It took 28 two-pair, 29 three-pair and 11 four-pair exchanges. Site reassignment with seeds 510010, 510105 and 509002 gave 369 nearest-neighbor edges summed over checks. Every projected check is connected. There is one bridge. For these checks on the nine patches, a separate SAT test found no diameter-four assignment with minimum degree two in every projected check.

## Evidence trail

The file reports witnessed upper bounds. X [10, 20, 25] and Z [12, 22, 44] survived 2,100,000 surrogate trials each at seeds 503013 and 503014. HiGHS MILP and a separate SAT check confirm distance three on both sides. The chosen path went from 657 weight-three logicals, 8,997 weight-four logicals and 3,594 recovered doubles to 648, 8,977 and 3,641 out of 11,025. I count one representative per syndrome after prioritizing single errors. Nontrivial stabilizers have weight at least 19, so distinct doubles with equal syndromes cannot be degenerate.

## Dead ends

A symmetric matching corrected 3,661 doubles but the placement I found needed diameter about 5.29. A wider layout of the selected checks has zero bridges and local g=0.015509714. At diameter four a six-decimal basis gave g=0.026718736 but rounding to five decimals violated spacing. The selected local g=0.026717906 keeps spacing valid at three through ten decimals. Retain all ten for routing. Continuous optimality remains open.

## Tools

I used NumPy, Numba, PySAT, SciPy, the QEC Challenge research kit and verifier, with GPT-6 in Codex for the search, checks and writing.

## Reproduction

The construction string in `codes/50-38-3.json` gives both ordered decimal column lists. Put bit j of each label in row j, starting at zero. To reconstruct the layout, multiply each row vector below by the integer matrix with rows (9497931910,3129036503) and (2039140854,9789968569), add (346364,1042349), then divide both components by 10^10. Each site holds two qubits in different layers.

```text
(4,-4) (3,-1) (-2,0) (-1,-3) (2,-4) (3,-3) (2,-5) (0,1) (4,-4) (0,1)
(1,-4) (-1,-2) (1,-3) (1,-1) (-1,0) (3,-4) (0,0) (1,-2) (3,-2) (1,0)
(3,-2) (1,0) (2,-3) (2,-3) (0,-2) (-1,-1) (2,-5) (-2,0) (3,-4) (-1,0)
(1,-4) (-1,-2) (2,-4) (-1,-1) (2,-2) (0,0) (3,-3) (0,-1) (2,-1) (2,-1)
(0,-3) (0,-2) (1,-2) (2,-2) (3,-1) (-1,-3) (0,-1) (0,-3) (1,-1) (1,-3)
```

```sh
python verify/qldpc_verify.py codes/50-38-3.json
python verify/gate_changed.py --seed 503022 codes/50-38-3.json
python verify/gate_changed.py --seed 503023 codes/50-38-3.json
```
