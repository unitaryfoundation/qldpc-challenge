# [[20,10,3]] a single-layer CSS code attaining three conditional bounds

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

I targeted the single-layer 2D CSS cell at maximum check weight eight. The unrestricted CSS entry `codes/20-10-3-b.json` by @enk100 and Eliya Nachmani already has these parameters. My question was whether a different code could attain a fourth-moment lower bound on weight-four logical errors and still connect each check by nearest-neighbor steps on one layer.

## What was searched

Represent each side by 20 distinct nonzero binary five-bit columns. The lightest possible selection has 40 ones. A cap of eight per row forces every label of weight one and two, and five of weight three. Each bit occurs three times among the latter five. Their complements form a simple 2-regular graph on five vertices, necessarily a five-cycle. Thus the 12 admissible sets differ only by row permutations. Each contains 40 zero-XOR triples.

I placed one such X list on a 37-site triangular grid. At squared diameter limits 12 and 13 in lattice units I tried 150 and 135 starts respectively. Both batches used seed 201003 for NumPy permutations and for an independent Python shuffle of the Z labels. The X placement used up to 34,000 swaps per start with seed 201000 plus the zero-based index. CaDiCaL assigned Z labels bijectively, enforcing even X/Z intersections, forbidding shared zero-XOR triples and forbidding a common Z check on far pairs. At 4,500 conflicts per call this gave 3 and 49 solutions respectively, 34 infeasible cases in total and 199 cutoffs.

I then exchanged two disjoint pairs of Z labels on four positions whose X and Z labels both XOR to zero. Each position receives the same XOR increment, so commutation is preserved. I rejected new shared triples. Successive searches from the seeds and promising descendants visited 420,000, 540,008 and 620,007 ordered Z lists, with possible overlap between passes. I screened by weight-four logical count and coverage of double errors. I fit far pairs by backtracking and used further site swaps to connect checks and reduce bridges. The selected matrix is 14 paired exchanges from start 78 at squared diameter 13.

Of 132 retained connected placements covering 62 ordered matrix pairs, 94 reached the weight-four bound below. The selected design corrects 761 of 1,710 double errors, up from 729 initially. This count reserves identity and all singles first, then assigns one double per newly reached syndrome under perfect syndrome readout. Nonidentity stabilizers have weight at least eight, so distinct doubles in one syndrome cannot be corrected together. Across the ten nearest-neighbor graphs the selected placement has 23 bridges. Another design has 22 and corrects 757 doubles. These comparisons are limited to the sample.

## Evidence trail

For binary CSS codes with n at most 20, k at least 10 and d at least three, let the X and Z ranks be r and s. In X, each zero or repeated column yields a kernel word of weight at most two. Pair each repeat with a fixed representative. These words are independent and must be Z stabilizers. Thus the number of distinct nonzero X labels lies between k+r and 2^r minus one, and similarly on Z. Both ranks are at least four. If r=4 then at most 15 labels occur, giving at least s minus one short Z words. In an extended basis they cover at most 2(s-1) sites, and the last row adds at most one distinct nonzero label outside. This contradicts the required 10+s for s at most six. By symmetry r=s=5, n=20 and k=10 follow.

A zero or repeat on X would give a nonzero Z row combination of weight at most two. A nonzero functional vanishes on just 15 nonzero labels, so Z would have at most 17 distinct nonzero labels. That forces at least three independent short X words. Their combined supports cover at most six sites, and the two other basis rows add at most three labels elsewhere, contradicting the required 15. Both sides therefore have distinct nonzero columns. This proves the weight-eight lower bound by the 40-one count above. Each pure stabilizer space then has 5, 16 and 10 nonidentity elements of weights 8, 10 and 12 respectively. A mixed logical triple can only be YYY on a shared zero-XOR triple. With no shared triples the code attains the minimum of 80 weight-three logical Paulis at this cap.

Here is a further bound, conditional on attaining both preceding minima. Count physical Paulis up to phase. Let W be the weight of a uniform stabilizer and T = 60 - 4W. T sums its commutation signs against the 60 single errors. By character orthogonality the j-th moment counts ordered j-tuples of single errors whose product centralizes the group. The first five moments starting at order zero are 1, 0, 60, 600 and 16440 + 24 L4, where L4 counts weight-four logical Paulis. At order three the identity contributes 120 and the 80 logical triples contribute six each. At order four identity pairings contribute 3 times 60 squared minus 120. A logical triple has three choices of site to split its letter into the other two, then 24 orderings. A logical quadruple has 24 orderings.

All stabilizer weights are even by commutation. Put z = (14 - W)/2. The polynomial P = (z+2)(z+1)z(z-1) is nonnegative on integers. Since 4096 P = T^4 - 160 T^2 + 2304, its sum over all 1024 stabilizers is 2286 + 6 L4. The identity and pure terms contribute 4992. Writing M(w) for the number of mixed stabilizers of weight w yields

    L4 = 451 + 4 (5 M(8) + M(10) + M(20)).

All three mixed counts vanish here. The initial assignment had L4 = 475. The full selected stabilizer histogram in increasing weight order is 0:1, 8:10, 10:32, 12:64, 14:344, 16:469, 18:104. In particular there are 64 weight-12 stabilizers, versus 65 in `codes/20-10-3-b.json`. This invariant distinguishes the two codes even under local Clifford gates and permutations.

The X and Z witnesses from one million surrogate trials per side were [7, 9, 15] with seed 201003 and [4, 8, 11] with seed 201004, using zero-based indices. The HiGHS MILP and SAT checks independently excluded lighter logicals on both sides, so the distance is exactly three. All ten weight-eight checks are connected at nearest-neighbor spacing within routing tolerance. The minimum spacing is 1.000000129809 and largest check diameter is 3.605551745617.

## Dead ends

At squared diameter 12, none of the first three SAT solutions led to a fully connected layout in the placement search. I separately tried assembling the five Z rows from connected weight-eight supports on 420 X placements, matching the intersection counts of the target columns. This also found none. An algebraic candidate correcting 765 doubles had 459 weight-four logicals. I prioritized the sharp weight-four bound. No global layout or decoding optimum is claimed.

## Tools

GPT-6 in Codex assisted with the mathematics, code and writing. The search took several CPU minutes with the heavy stages run sequentially on a two-logical-processor affinity mask. It used Python, NumPy, Numba and CaDiCaL via PySAT. The challenge kit supplied witnesses. The repository verifier and the independent MILP and SAT checks confirmed the result.

## Reproduction

Read the columns in qubit order, using bit zero for the first row.

```text
X = 1,2,3,4,5,6,7,8,9,10,11,12,16,17,18,20,21,24,26,28
Z = 20,16,10,3,9,11,7,21,5,17,1,8,2,18,26,4,6,24,28,12
```

The coordinates in `codes/20-10-3-c.json` use the lattice basis (0.144143, 0.989557) and (-0.784910, 0.619610). Preserve six decimal places. Enumerating the zero-syndrome Pauli errors at weights one through four gives counts 0, 0, 80 and 451. The stabilizer histogram follows by taking all 32 X and 32 Z row combinations and counting their union weights. Run the following from the repository root.

```sh
python verify/qldpc_verify.py codes/20-10-3-c.json
python verify/gate_changed.py --seed 201012 codes/20-10-3-c.json
python verify/gate_changed.py --seed 201013 codes/20-10-3-c.json
```
