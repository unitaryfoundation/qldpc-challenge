# [[22,12,3]] single-layer CSS code minimizing the first two logical counts in order

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), solver, Huazhong University of Science and Technology

## Direction & hypothesis

The unrestricted CSS entry in `codes/22-12-3.json` uses checks of weight ten and has no planar placement. Its column lists have 52 zero-XOR triples each, four shared. I targeted the single-layer any-weight CSS frontier. Can we attain the lightest possible check cap, reduce the 108 weight-three logical Paulis, and still connect every support on one plane?

## What was searched

I enumerated the admissible column sets, chose the two representatives minimizing pure logical triples up to a permutation of the five bits, and generated X placements on 22 of 37 triangular lattice sites. With random streams seeded at 221203 and 221204, 160 starts per representative used up to 34,000 swap proposals each at squared lattice diameter 13.

For each placement a SAT solver assigned a permutation of one of the two label sets to Z. Pairs too far apart cannot share a bit. Parity constraints impose commutation, and Z must have nonzero XOR on every zero-XOR X triple. With a limit of 4,500 conflicts per call, I obtained 37 seed lists and connected all ten supports in 35 of these cases after reassignment.

If four sites have zero XOR on each side, the differences of their X labels within the first and second pairs agree. So do their Z differences. Swapping both pairs of Z labels thus adds the same outer product twice, leaving the cross matrix unchanged over the binary field. I used these moves to explore 165,003 and 165,010 Z lists for the two X representatives, rejecting common triples. I prioritized correcting double errors, fitting shortlisted lists to previous site shapes by pruning assignments with too few distant partners and then improving connectivity. Further neighborhood searches of about 210,000 lists per X representative found no improvement on 889 correctable doubles. A final site-swap search penalized degree-one vertices and favored extra nearest-neighbor edges.

## Evidence trail

Both ranks are five. All 25 cross intersections have even size. Searches with seeds 221203 and 221204 used one million trials per side and gave X witness (3,12,17) and Z witness (2,7,8), indexed from zero. These witness records are upper bounds. HiGHS MILP and CryptoMiniSat independently excluded lower weights on both sides. The accompanying certificate records the MILP result.

### Three sharp bounds in order

Let L3 and L4 count physical logical Paulis of weights three and four up to phase, excluding stabilizers. Take any binary CSS code with n at most 22, k at least 12 and distance at least three. Select independent X and Z check rows of ranks r and s. If X has m distinct nonzero columns, the n-m independent weight-one or weight-two relations from zero and repeated columns must be Z stabilizers. Thus 2^r-1 >= m >= n-s = k+r. Hence r >= 5 and likewise s >= 5. This forces n=22, k=12 and r=s=5.

Both sides have at least 17 distinct nonzero columns. If X had a zero or repeated column, a nonzero Z row combination would have weight at most two. A nonzero linear functional vanishes on at most 15 nonzero five-bit labels, so Z would have exactly 17 distinct nonzero columns. The resulting five independent low-weight relations would span the entire X row space on at most ten sites, contradicting the 17 distinct nonzero X columns. Interchange X and Z for the converse. Every nonzero row combination now has weight at least seven. The 22 lightest distinct nonzero columns have total weight 46, forcing maximum check weight at least ten.

Impose this cap. The nine omitted labels D must have at least six ones per bit. Enumerate subsets of two through six labels of weight at least four, then fill the nine omissions from lighter labels. Fewer than two heavy labels would give total weight below 30. Testing the five bit counts leaves 10,560 sets. For T counting zero-XOR triples, inclusion-exclusion gives 155 - 9*15 + 36 - T(D) = 56 - T(D) retained triples. The frequencies of T(D) from zero through six are 45, 240, 2310, 3890, 3675, 360 and 40. Every retained triple gives a pure logical. A mixed logical triple must be YYY on a shared triple. Thus L3 >= 100. Here each side has 50 and none are shared.

Now fix L3=100. For each of the 40 minimizing sets, the 31 nonzero row combinations have weights 10, 12, 16 with counts 12, 18, 1. This follows directly by testing the 31 nonzero five-bit linear forms. Every stabilizer therefore has even weight since the two component supports intersect evenly.

For a uniformly random stabilizer of weight w, put t = 66 - 4w. This is the sum of the 66 commutation signs against single-site Pauli errors. A product of signs averages to one exactly when the product of errors centralizes the stabilizer, and otherwise to zero. Expanding gives

```
E[t]   = 0
E[t^2] = 66
E[t^3] = 6(22 + L3) = 732
E[t^4] = 3*66^2 - 2*66 + 24(3*L3 + L4).
```

In the cubic moment, use X,Y,Z on one site or one error on each site of a logical triple. In the fourth moment repetitions require paired errors. Four distinct errors either form a logical quadruple or split a letter of a logical triple into two different letters at that site, in three possible locations.

For integer z = (16-w)/2 = (t-2)/8 the product P(z) = (z+2)(z+1)z(z-1) is nonnegative. Substitution gives a sum over the 1,024 stabilizers of 8784 + 6(L4-685). Identity and pure stabilizers alone contribute 5040 + 24*120 + 36*24 = 8784. Hence L4 >= 685, with equality precisely when all mixed stabilizers weigh 14, 16, 18 or 20. The submitted code attains equality.

## Dead ends

At squared diameter 12 the two sweeps of 90 and 450 starts per representative yielded 297 connected X placements, but none admitted a Z assignment in the tested SAT instances. On the 107 connected designs at 13, local constrained relaxation did not reduce the diameter appreciably. I do not claim optimal geometry or optimal double-error coverage.

## Tools

GPT-6 in Codex assisted the search, analysis and writing. The computation took a few CPU minutes on at most two logical processors, using Python, NumPy, Numba, SciPy, PySAT with CaDiCaL and the QEC Challenge tools.

## Reproduction

The following decimal columns use the least significant bit in row zero.

```
X = 1 2 3 4 5 6 8 9 10 12 14 15 16 17 18 19 20 21 24 25 30 31
Z = 1 9 31 18 2 6 8 25 16 17 4 21 12 10 3 14 20 30 24 5 19 15
```

Use the coordinates in `codes/22-12-3-b.json`. Minimum spacing is 1.000000129809, maximum support diameter 3.605551745617 and local single-layer geometric score 0.116191440. All ten supports have zero spanning-tree overhead at the verifier's hop tolerance.

Group all 2,079 weight-two Pauli errors by syndrome. Reserve the identity and 66 single-error syndromes. The remaining 889 occupied syndromes permit one correctable double each under perfect syndrome measurement, since distinct doubles cannot differ by a stabilizer.

Run `python verify/certify.py codes/22-12-3-b.json` and `python verify/sat_certify.py codes/22-12-3-b.json` for the distance tests.
