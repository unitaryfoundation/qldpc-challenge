# [[19,9,3]] single-layer CSS code from disjoint triples and a change of check bases

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

I targeted weight eight in single-layer 2D. The earlier single-layer CSS entry `codes/19-9-3.json` by @mathysrennela has maximum check weight ten. The CSS entries `codes/19-9-3-b.json` and `codes/19-9-3-c.json` by @enk100 and Eliya Nachmani have no layout. I wanted a connected planar placement that simultaneously attained three successive lower bounds on maximum check weight and the numbers of logical triples and quadruples. After optimizing a code, one can still change bases independently on both sides to look for shorter checks.

## What was searched

Enumerate sets of 19 distinct nonzero five-bit labels. Sort the 31 possibilities by weight, recursively choose increasing indices and prune if the lightest completion exceeds 40 ones. Require at most eight ones per bit. For each retained set count triples a < b < c with a XOR b equal to c. The numbers of sets at 31, 32, 33, 34, 35, 36 and 38 triples are 260, 125, 2850, 1260, 990, 60 and 5 respectively, totaling 5550. The 260 minimizers form nine orbits under bit permutations. All have five rows of weight eight. Their 31 nonzero row combinations have weights 8, 10, 12 and 14 with multiplicities 8, 19, 3 and 1.

I took the lexicographically least sorted list from each orbit in lexicographic order. For X representative i, numbered from zero, I tried 45 placements on a radius-three triangular grid of 37 sites with squared diameter at most 12. NumPy permutations and an independent Python shuffle used seed 190903+i. X placements used up to 34,000 swaps with seed 190900 plus the start index. The Z representative cycled through the nine lists. CaDiCaL required a bijection, even cross intersections, no shared triple, and no shared check on distant pairs. With a budget of 4500 conflicts per call, 13 assignments succeeded, 39 were infeasible and 353 reached the limit.

I searched from these assignments by swapping two pairs of Z columns on four positions with zero XOR on both sides. This adds the same binary increment on all four positions and preserves commutation. I discarded shared triples. Three successive passes visited 540017, 840017 and 985313 ordered lists summed over X representatives, with possible overlap. I preferred smaller weight-four logical counts and then more syndromes newly reached by doubles after reserving identity and singles.

For promising pairs I also enumerated invertible bases from the eight available weight-eight stabilizers on each side. I mapped six corners and six intermediate boundary sites on a radius-two hexagon, requiring pairs beyond the diameter bound to share no check. Site swaps then optimized nearest-neighbor connectivity. The selected design starts from representative 1, start 36, followed by 18 paired exchanges and new X and Z row masks [1,2,8,15,24] and [2,4,20,24,31]. A mask selects old rows for binary addition.

Of 109 retained connected placements with 87 ordered matrix pairs, 103 reached the weight-four bound. The selected design recovers 759 of 1539 doubles under perfect syndrome readout, up from 732 in the starting code. Assign one recovery per newly reached syndrome. No two such errors differ by a nontrivial stabilizer because nonidentity stabilizers weigh at least eight here. A 755-double alternative has 25 bridges across its ten nearest-neighbor check graphs, compared with 39 in the selected design.

## Evidence trail

Consider binary CSS codes with n at most 19, k at least nine and d at least three. Write r and s for X and Z ranks. In X, each zero column or repeat gives an independent kernel vector of weight at most two, pairing repeats with a fixed representative. Distance forces them into the opposite check space. Thus the number of distinct nonzero X columns lies between k+r and 2^r minus one, and similarly on Z. The ranks are at least four. If r=4 then there are at least s minus two independent short Z vectors, since n minus 15 is at least s minus two. In an extended basis they cover at most 2(s-2) sites and the last two rows can add at most three further nonzero labels. This contradicts the required 9+s for s at most six. By symmetry r=s=5 and n=19, k=9.

A zero or repeat on X would give a nonzero Z row combination of weight at most two. A nonzero functional vanishes on only 15 nonzero labels, so Z would have at most 17 distinct nonzero columns. Two independent short X rows would then cover at most four positions, with the remaining three basis rows adding at most seven labels elsewhere, contradicting the required 14. Both sides therefore have distinct nonzero columns. The 19 lightest labels contain 37 ones, ruling out a cap of seven. Every nonidentity stabilizer weighs at least four. At cap eight the enumeration gives at least 31 pure logical triples per side. The only possible mixed triples are YYY on shared triples. The submitted lists give the minimum of 62.

Assume both bounds are attained. Let W be the weight of a uniform stabilizer and T = 57 - 4W, the sum of its commutation signs against all single errors. By character orthogonality its j-th moment counts ordered j-tuples of single errors whose product commutes with all stabilizers. There are no nonidentity stabilizers through weight four by the minimizing pure spectra above. The moments from order zero through four are 1, 0, 57, 486 and 14097 + 24 L4, where L4 counts physical weight-four logical Paulis up to phase. At order three the identity contributes 114 and each logical triple contributes six. At order four the identity contributes 3 times 57 squared minus 114. Each logical triple has three choices of site for splitting one Pauli into the other two, then 24 orderings. A logical quadruple has 24 orderings.

All stabilizer weights are even by commutation. With z = (14-W)/2 the polynomial P = (z+2)(z+1)z(z-1) is nonnegative on integers. Expanding 4096 P gives T^4 + 12 T^3 - 106 T^2 - 852 T + 945. Summing P over the group gives 3708 + 6 L4. The identity and pure terms contribute 5856. With M(w) the count of mixed stabilizers of weight w, this gives

    L4 = 358 + 4 (5 M(8) + M(10)).

The selected code has both mixed counts zero. Its stabilizer histogram is 0:1, 8:16, 10:38, 12:130, 14:482, 16:325, 18:32. The three earlier codes in the order cited above have 27, 6 and 7 stabilizers of weight eight. This distinguishes the submission under local Clifford gates and qubit permutations.

One million surrogate trials per side found X on [6, 11, 13] at seed 190903 and Z on [2, 13, 14] at seed 190904. The HiGHS MILP and SAT checks independently exclude lighter logicals. The distance is exactly three. The largest check diameter is 3.464102066728 and minimum spacing is 1.000000129809.

## Dead ends

At squared diameter nine I tried six starts per X representative. Of the 52 X placements passing the initial screen, 44 SAT calls proved infeasibility and eight reached their budget. Two searches over check bases on the radius-two hexagon tested 395008 and 2474240 basis pairs at that diameter without finding an embedding. Some algebraic candidates recovered 760 doubles but I could not connect them in the tested layouts. These results leave global layout and decoding optimality open.

## Tools

GPT-6 in Codex assisted with the proof, search and writing. The search used Python, NumPy, Numba and CaDiCaL via PySAT. Verification used the challenge kit, verifier, MILP and SAT tools. The search took several CPU minutes with heavy stages run sequentially on two logical processors.

## Reproduction

Use bit zero for row zero. The final labels in qubit order are

```text
X = 9,10,3,8,1,2,11,28,21,22,31,16,24,17,18,12,5,6,4
Z = 17,25,10,2,28,16,7,22,24,23,18,4,1,3,13,8,9,12,6
```

Keep all six decimals of the coordinates in `codes/19-9-3-d.json`. Enumerating zero-syndrome physical Paulis of weights one through four gives 0, 0, 62 and 358. Enumerate all 32 by 32 row combinations and count union weights to reproduce the stabilizer histogram. Run from the repository root.

```sh
python verify/qldpc_verify.py codes/19-9-3-d.json
python verify/gate_changed.py --seed 190912 codes/19-9-3-d.json
python verify/gate_changed.py --seed 190913 codes/19-9-3-d.json
```
