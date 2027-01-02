# [[39,27,3]] bilayer CSS code with a singleton at the tip

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

Can the [[38,26,3]] check cap of fifteen accommodate one more physical and one more logical qubit without increasing the ideal triangular check diameter? Here 39 qubits need at least twenty projected sites on two layers. Placing the lone unpaired qubit at the outermost site makes the diameter constraints tractable.

## What was searched

For binary CSS codes with n at most 39, k at least 27 and distance at least three, the X and Z ranks are both six. To see this, choose k+r coordinate unit vectors with independent images modulo the Z row space, where r is the X rank. Their X columns must be distinct and nonzero by distance. This requires k+r at most 2^r-1, forcing r at least six. The same holds on Z and the two ranks sum to at most twelve.

Even a stabilizer of weight one or two is impossible. A shortest pure X stabilizer on h such sites gives Z column rank h-1 there. Off those sites X rank drops to five. Projecting the outside unit vectors modulo the Z row space gives 39-h-(6-h+1) = 32 independent images, too many for five rows. Exchanging X and Z proves the other case.

Each side therefore needs 39 distinct nonzero six-bit labels. The minimum total weight is 6 + 30 + 54 = 90. With each row capped at fifteen the labels are all singletons, all pairs and eighteen triples. The omitted triples must be complementary. Each side has 161 zero-sum triples of columns. Classified by column weights they contribute 15 of type (1,1,2), 54 of type (1,2,3), 20 of type (2,2,2) and 72 of type (2,3,3). For the last count, six pairs lie in three retained triple labels and nine pairs in four. Any nonzero row combination has weight at least eight since a nonzero functional vanishes on only 31 nonzero labels. Thus at least 322 physical weight-three logical Paulis occur up to phase. Equality means no triple support is common to both sides.

I omitted labels 7 and 56, leaving thirteen orbits of size three. X rows zero and three against all Z rows generate the cross parities by rotation. I fixed the last shift to zero by a cyclic permutation of Z rows and joined two groups of six ternary shifts by parity. NumPy default_rng seeds 392703 through 392706 drew 1,800 permutations each. Of 1,013,497 commuting matches including repetitions and symmetries, 272,822 had disjoint triple supports. Among these I maximized the number of correctable doubles and then minimized the weight-four count. The first commuting match had 325 weight-three logicals, 3,222 weight-four logicals and 2,796 correctable doubles. The selected match has 322, 3,198 and 2,874 of 6,669 respectively.

For the chosen checks any two distinct qubits have at most four common qubits sharing no check with either. At squared diameter twelve a doubly occupied site can have at most two distant double sites. Of the other eighteen double sites, at least sixteen would have to be inside the positive lexicographic half-disk about the first. Each of the 20,349 choices of sixteen among its 21 lattice points has a point with more than two far neighbors. Hence the minimum diameter for these checks on twenty unit triangular lattice sites is at least the square root of thirteen.

I added site (3,-1) to the radius-two hexagon. Only seven site pairs exceed the bound. Three are antipodal corners, and the tip has four distant sites. I placed one qubit at the tip, chose the four distant pairs of qubits from its non-neighbors and enforced the opposite-corner exclusions. On this patch, 64 ordinary starts, 64 tip starts and 64 tip starts with a stronger diameter penalty met the target 1, 59 and 64 times respectively at 18,000 swap attempts each. After 32 refinements per group I ran 64 further walks. Seed 396038 followed by 23,000 attempts at seed 396201 and 31,000 at seed 399056, with local descent after each stage, yielded 286 nearest-neighbor edges summed across checks. All twelve projected check graphs stay connected after any one edge deletion.

## Evidence trail

I ran 2,100,000 surrogate trials per side. X [16, 34, 36] at seed 392713 and Z [8, 13, 34] at seed 392714 give the upper bounds in the submitted file. HiGHS MILP and an independent SAT check confirmed exact distance three on both sides. All 36 cross intersections are even and the six singleton labels certify rank on each side.

## Dead ends

None of 420 initial bilayer placements on two triangular patches met the ideal diameter target. None of 42 single-layer controls achieved diameter four. The lowest weight-four count in the sample was 3,156, with 2,853 correctable doubles. That alternative achieved diameter four in ideal lattice units. A six-decimal basis scored 0.036868438 locally but broke spacing at five decimal places. The chosen one scores 0.036867646 and preserves unit spacing from three to ten decimal places. Keep ten for the routing graph. Continuous optimality remains open.

## Tools

GPT-6 in Codex assisted with research, proof, code and writing. I used Python, NumPy, Numba, SciPy, the challenge kit, HiGHS and SAT. Experiments ran one at a time. Layout table generation could use two threads under light load.

## Reproduction

Number bits from zero with the low bit in row zero. Let R cycle bit positions (0,1,2) and (3,4,5) forward. Use representatives A = [1,3,8,9,10,11,12,13,14,24,25,26,28]. The selected stream is 392704, zero-based permutation index 855. Set p = [7, 3, 0, 1, 12, 10, 4, 9, 8, 5, 11, 6, 2] and s = [2, 2, 1, 0, 0, 2, 2, 2, 2, 2, 1, 0, 0]. At qubit 3j+t use X label R^t A[j] and Z label R^(t+s[j]) A[p[j]].

Use these indices in qubit order with basis vectors (9789949522,2039114602) and (3129049715,9497902289) divided by ten billion. Coincident qubits occupy separate layers.

```text
(2,-1) (2,-2) (-1,2) (1,0) (-1,-1) (-2,2) (0,2) (3,-1) (-2,0) (-2,1) (2,0) (0,-2) (1,-2)
(1,-2) (0,0) (1,-1) (-1,0) (-2,2) (-2,0) (0,2) (0,-2) (-1,2) (2,0) (-2,1) (-1,1) (1,1)
(0,1) (0,0) (0,-1) (1,1) (0,-1) (2,-1) (1,0) (2,-2) (1,-1) (-1,0) (0,1) (-1,1) (-1,-1)
```

```sh
python verify/qldpc_verify.py codes/39-27-3.json
python verify/gate_changed.py --seed 392722 codes/39-27-3.json
python verify/gate_changed.py --seed 392723 codes/39-27-3.json
```
