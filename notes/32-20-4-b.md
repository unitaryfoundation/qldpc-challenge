# [[32,20,4]] bilayer CSS code from the cubic map on GF(32)

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

I targeted the bilayer CSS board at distance four with twenty logical qubits. The existing unrestricted CSS entry by @mathysrennela in `codes/32-20-4.json` has the same parameters and maximum check weight. My design adds a two-layer placement and has a different physical logical weight distribution. I counted Paulis up to phase, without quotienting by the stabilizer.

I used the 32 field elements in binary order with low bit for the constant coefficient, modulo t^5+t^2+1. My starting X and Z columns are 32+x and 32+x^e, with 0 <= x < 32. For e=3,5 the products of X and Z coordinates have binary degree at most three, so they sum to zero modulo two. Both label lists are permutations of an affine five-space. Each kernel has no word of weight one through three and 1,240 words of weight four. Each nonconstant affine check has weight 16.

Two pairs with the same nonzero difference h have the same cubic difference only if they coincide as unordered pairs. Indeed equality gives h(x+y)(h+x+y)=0. Thus the two kernels share no quadruple. At weight four a mixed logical would need a common quadruple. This leaves 2,480 pure logicals, the minimum for these affine label sets.

## What was searched

Of the thirty powers e=1 through 30, 25 commuted. Five gave 1,240 common quadruples and twenty gave none. I compared the identity, cubic and quintic pairings. For each of two 16-site triangular patches I tried six identity and 36 placements per nonlinear power. Each site holds two qubits. I started with shuffled pairs of site labels and used up to 8,500 swap trials. I reselected independent checks by cost on each side, penalizing disconnected graphs, bridges, missing short edges and, in some runs, pairs beyond squared lattice distance 12. I also fit continuous coordinates with SLSQP.

I tried 48 more 20,000-step starts per nonlinear power on the patch with three consecutive outer corners. I checked all one-swap neighbors of eight promising placements per power. I selected a cubic solution at seed 323342 with zero long-pair penalty. The projected graph of each check stays connected after removal of any one nearest-neighbor edge. Counting separately across the twelve checks, the edge total rose from 304 for the unoptimized cubic example to 367. The routing diagnostic gives zero extra hops.

## Evidence trail

One million surrogate trials per side found X [12,22,23,29] at seed 322003 and Z [5,8,19,30] at seed 322004. These are upper bounds in the code file. HiGHS MILP and independent SAT checks each establish exact distance four on both sides. All 36 cross intersections are even.

The identity, existing unrestricted entry and selected cubic design respectively have 3,720, 2,760 and 2,480 physical weight-four logicals. They have 0, 3,840 and 4,960 at weight five. I prioritized weight four. Under perfect readout, minimum-weight recovery corrects 3,069, 3,324 and 3,534 of the 4,464 weight-two errors respectively.

## Dead ends

Neither nonlinear power gave a complete single-layer basis in 12,000 sampled placements each at radius four. I did not reach squared radius 12 with the disjoint quadruples on the two triangular patches. A continuous quintic fit scored 0.063162727 but left 17 bridges. A precision-oriented cubic basis scored 0.059171567 and lost unit spacing at five decimals. I selected 0.059162470 with zero bridges and valid spacing at four, five and six decimals. These comparisons do not establish a global geometric optimum.

## Tools

GPT-6 in Codex assisted with search, proof and writing. I used Python, NumPy, SciPy, Numba, the challenge kit, HiGHS and SAT. Local searches ran sequentially on two logical processors.

## Reproduction

For each side replace a column v by the six bits parity(v AND mask), ordered from least significant to most significant. Use masks [19,51,8,44,47,41] for X and [18,50,38,1,11,5] for Z. Place the qubits at the following indices in the basis (813811,581196), (-96425,995379) divided by one million. Coincident qubits go on separate layers. Keep all six decimals to preserve the graph.

```text
(-2,2) (0,-1) (2,0) (0,1) (1,-2) (-1,1) (1,1) (-1,-1)
(-2,1) (-1,0) (-1,2) (1,0) (0,2) (1,-1) (2,-1) (-1,1)
(-2,1) (-1,0) (-1,2) (0,0) (0,2) (2,-1) (1,-1) (1,-2)
(-2,2) (0,-1) (2,0) (0,1) (1,0) (0,0) (1,1) (-1,-1)
```

```sh
python verify/qldpc_verify.py codes/32-20-4-b.json
python verify/gate_changed.py --seed 322012 codes/32-20-4-b.json
python verify/gate_changed.py --seed 322013 codes/32-20-4-b.json
```
