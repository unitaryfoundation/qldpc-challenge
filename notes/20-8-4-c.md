# [[20,8,4]] single-layer CSS code with weight-eight checks

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

I targeted the weight-at-most-eight single-layer CSS frontier. The self-orthogonal CSS entry in `codes/20-8-4.json` has a weight-ten check. The entry in `codes/20-8-4-b.json` competes on the general stabilizer board. I wanted a CSS pair of distinct check spaces with weight at most eight and few physical weight-four logical Paulis.

Read these decimal column labels in position order with bit zero in the first row of each matrix.

```text
X = 32,37,58,51,41,44,21,16,10,6,3,28,23,18,13,8,4,1,34,56
Z = 2,6,31,33,42,14,10,48,20,9,16,41,19,24,5,37,52,1,56,38
```

## What was searched

I first tested six cyclic pairings of unit columns and triples in six bits. Each had 29 common zero-sum quadruples. I then chose all six unit columns and 14 distinct triples with each bit set seven times among the triples. The 330 possible sets form four orbits under bit permutations. I retained the three orbit representatives with no nonzero row combination of weight less than eight.

For each of 6, 5, 4, 3 and 2 matched unit positions, I sampled 12,000 partial assignments with seed 200804 plus the match count. I used the same three orbit representatives on both sides, choosing them independently. I permuted units and triples within each side, crossed a few units with triples on the Z side to set the match count, and fixed the first ten pairings. To solve the remaining ten, split the ten Z labels into two groups of five. For each choice of the five positions occupied by the first group, enumerate 120 permutations per group. Join on the XOR sum of the outer products of the low five bits, canceling the fixed contribution. This enforces 25 commutation constraints. The last row and column follow since the initial labels have odd weight and each check has even weight.

I obtained 7,184 commuting assignments counting multiplicity. Five had no common zero-sum quadruples. The submission comes from the run with five matched units, zero-based trial 9878. For that pair I found a connected placement using seed 203211 and then chose a new basis. The resulting columns need not have odd weight.

I used the 37 triangular sites with max(|i|,|j|,|i+j|) at most three. Annealed swaps and moves penalized distances beyond the limit and extra connected components. I also tried adapting the basis at each move. Each side has 15 combinations of weight eight. For each side, sort these by a cost for diameter violations, extra components, leaves and negative edge count, then take an independent basis greedily. Finally restrict to connected checks of squared diameter at most 13 and greedily minimize the total number of bridges, breaking ties by the number of checks with bridges and then edge count. Across the five pairs I tested 500 fixed-basis placements at squared diameter limit 13 and 540 adaptive placements (180 at 12, 360 at 13). I then tried all site transpositions on each of the best 15 connected results until no improving transposition remained. The best placement found has 29 bridges in 119 nearest-neighbor edges, counting separately for each check.

## Evidence trail

One million surrogate samples on each side gave the X witness on [1,2,9,10] at seed 200803 and the Z witness on [1,4,8,9] at 200804. The submitted code carries these upper bounds. The separate solver certificate establishes equality.

All twelve checks have weight eight. Both row spaces have weight enumerator 1 + 15 t^8 + 32 t^10 + 15 t^12 + t^20. The 36 X/Z intersections are even. On either side no sum of one to three distinct columns vanishes. There are 165 zero-sum quadruples per side. Their two support families are disjoint, excluding mixed weight-four logicals. This gives exactly 330 physical logical Paulis of weight four, ignoring phase. The HiGHS MILP and independent SAT certificates both give exact distance four.

At ideal syndrome readout, two different doubles with the same syndrome multiply to a pure weight-four logical. This leaves only XX and ZZ collisions. Each of these two types reaches 31 syndromes, so minimum-weight recovery corrects 1710 - 380 + 62 = 1392 doubles. The cyclic reference with phase zero corrected 1323.

### Bounds for binary CSS codes with n at most 20, k at least 8 and d at least 4

Let X and Z ranks be r and s. Choose k+r positions whose unit vectors form a basis modulo the Z row space. Their X columns are distinct, nonzero and have no zero-sum triples, since any kernel word of weight at most three belongs to the Z row space. Call such a column set sum-free. Its size in dimension r is at most 2^(r-1) by disjoint translation by any member. Thus both ranks are at least five.

A sum-free set of size at least 11 in dimension five lies in an affine hyperplane f=1. In dimension six a size-20 sum-free set does too unless some coordinate has weight ten. To see this, inconsistency of f=1 gives a shortest odd dependency of size five or seven. A seven-circuit spans dimension six and any further point represented by two or three circuit members gives a shorter odd dependency, using the complement in the latter case. For a five-circuit C with four-dimensional span H, translate any occupied coset intersection to include zero. All other translated points are pair sums from C. Their pairs must intersect, since two disjoint pairs sum to a member of C. Hence at most five points occur per coset, with equality only for a translated C (a star of four pairs). This proves the dimension-five claim. In dimension six equality holds in all four cosets. The three translations outside H sum to zero because every nonzero element of H is a sum of three members of C with repetition allowed. A nonzero sum would give a forbidden triple across three cosets. The translations with zero thus form a plane. A coordinate nonzero on this plane has weight ten.

When 11 or more X basis columns lie in dimension five, all nonzero X columns there lie in the same 16-point affine hyperplane. A nonzero column outside it would be a sum of at least three disjoint pairs of basis columns by translation. Two such pairs would force dependence of the basis positions modulo Z.

If r=5, the at most 16 nonzero labels force at least n-16 >= s-3 independent Z words of weight at most two from zeros and repeats. Start a Z basis with s-3 such words. Outside their supports at least k+s-2(s-3) >= 7 Z basis columns lie in dimension three, impossible. Thus both ranks are six and n=20, k=8. Two independent X words of weight at most two leave at least ten X basis columns in dimension four, impossible. One such word leaves at least 18 positions including 12 basis columns in dimension five, forcing two short Z words. A weight-three word similarly leaves 17 positions including 11 basis columns, forcing one short Z word. By symmetry no such words exist. All 20 columns on each side are therefore distinct and sum-free.

At check cap eight both sides must lie in affine hyperplanes f=1. If f uses h bits, at most h units and h(6-h) pairs occur. Thus six rows contain at least 60-2h-h(6-h) >= 44 ones and the cap cannot be seven. Both row spaces contain the all-ones word, so all weights are even.

On each side let a,b,c count complementary word pairs of weights 4/16, 6/14 and 8/12. On the affine five-space the 31 nonconstant character sums have magnitudes 12,8,4,0. Orthogonality gives 9a+4b+c=15. Their fourth moment including the trivial term, divided by 32, counts ordered zero-sum quadruples. Subtract 20+6*choose(20,2) repeated-index tuples and divide by 24 to obtain 165+24a+4b four-sets. The number of pure stabilizers of weight four on this side is a. Mixed logicals can only increase the total. Hence 330 is a lower bound, attained here.

## Dead ends

None of the triangular placements tested at squared diameter twelve connected all checks. A continuous fit achieved diameter 3.504346 but incurred 23 extra tree hops. I kept all twelve checks connected instead. I do not claim planar optimality.

## Tools

GPT-6 in Codex assisted with the search, proof and writing. I used Python, NumPy, Numba, SciPy, the challenge kit, HiGHS and SAT. Searches ran sequentially on two logical processors with single-threaded numerical libraries.

## Reproduction

Use these grid indices in column order.

```text
(1,2) (2,0) (-1,1) (-1,0) (0,0) (1,1) (1,0) (-2,0) (-1,2) (1,-2)
(-1,-1) (1,-1) (0,-1) (-2,2) (2,-1) (2,-2) (0,2) (0,-2) (-2,1) (0,1)
```

The basis vectors are (144143,989557) and (-784910,619610) divided by one million. Retain six decimals. The minimum spacing is 1.000000129809 and the maximum check diameter is 3.605551745617. The extra tree-hop count is zero.

```sh
python verify/qldpc_verify.py codes/20-8-4-c.json
python verify/gate_changed.py --seed 200812 codes/20-8-4-c.json
python verify/gate_changed.py --seed 200813 codes/20-8-4-c.json
```
