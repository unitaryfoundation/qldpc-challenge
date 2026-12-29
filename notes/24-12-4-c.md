# [[24,12,4]] single-layer CSS code with 732 weight-four logical Paulis

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

I targeted twelve logical qubits at distance four on the single-layer CSS board. The existing CSS entries `codes/24-12-4.json` and `codes/24-12-4-b.json` from @enk100 have no planar layout. I wanted distinct check spaces with as few physical weight-four logical operators as possible and connected checks of weight ten. The submitted code differs from both earlier entries even under qubit permutations and single-qubit Clifford operations, since these preserve physical logical weight counts.

Read the decimal column labels in position order, with bit zero in the first row of each matrix.

```text
X = 25,33,1,17,41,9,49,20,44,12,52,28,36,4,18,42,10,50,26,34,2,31,39,7
Z = 10,38,4,13,41,5,24,40,52,39,32,22,12,16,2,17,3,50,11,25,33,58,53,30
```

## What was searched

On each side I began with the six unit columns and the eighteen weight-three labels other than 7 and 56, sorted by integer value. I permuted the Z columns to impose commutation. The goal was to avoid any shared zero-sum four-set. Each such set supports an extra logical YYYY.

For each unit-to-unit match count from six down to zero, I sampled 1,200 partial assignments with NumPy inside Numba at seed 241200 plus the match count. I shuffled units and triples separately on each side, exchanged some Z units and triples to set the match count, and fixed the first twelve pairings. For the remaining twelve Z labels I split them into two groups of six. For each choice of six X positions for the first group I enumerated the 720 permutations per group. I joined on the XOR sum of outer products of the low five bits including the fixed contribution. The remaining commutation equations follow since every column initially has odd weight and all row weights are even.

This produced 117,479 completions counting multiplicity. I retained all 62 with at most three shared four-sets, including four with one shared set. None had zero. To move between permutations, group position pairs by the XOR of the two X labels. In each group pairs are disjoint. For a subset of pairs whose Z differences sum to zero, swap the Z labels on each pair. The change in the commutation matrix vanishes because it is the common X difference times this zero sum.

I expanded newly retained orders for three rounds. The shared-set limits were three, three and zero. This added 1,983, 31,325 and 511 distinct orders respectively. After round two, 17 had zero shared sets. Of the final 528 with zero, 491 had 1,056 weight-five logicals and 37 had 1,064. The two kernels contain only even words, so a weight-five logical has two weight-four components meeting in three positions. I count physical Paulis separately up to phase, excluding stabilizers.

I placed the 24 columns on 37 triangular sites with max(|i|,|j|,|i+j|) at most three. I annealed moves and swaps, greedily taking independent bases from the twelve weight-ten row combinations on each side at each move. The cost penalized excess diameter, extra components and leaves and rewarded edges. I used 160 starts at squared diameter target 13, 240 at 16, 240 with a smaller penalty for pairs at exactly 16 than beyond it, and 240 with a stronger preference for small diameter over connectivity. I also fitted continuous coordinates from all 880 starts using SLSQP.

Two placements in the second group and four in the third connected all checks at squared diameter at most 16. I reevaluated bases for the connected cases by minimizing bridges, then checks containing bridges and finally maximizing edge count. I tried single transpositions and pairs of moves involving occupied and vacant sites. The selected placement has 47 bridges in 145 nearest-neighbor edges summed over checks, down from 51 bridges in the first connected case. Its Z order before basis changes is at zero-based index 49 after sorting the 528 by weight-five count and then lexicographically. The placement used seed 244089 and 27,000 steps. A final rotation improves tolerance to decimal rounding.

## Evidence trail

One million surrogate samples on each side gave an X witness on [0,8,9,19] at seed 241203 and a Z witness on [1,2,12,13] at seed 241204. The submitted file records upper bounds. A separate HiGHS MILP certificate gives exact distance four on each side. Independent SAT calculations agree.

There are six independent checks on each side and all 36 cross intersections are even. Both row spaces have weight enumerator 1 + 12 t^10 + 38 t^12 + 12 t^14 + t^24. Neither matrix has a zero sum of one to three columns. Each side has 366 zero-sum four-sets. Their intersection is empty. This yields exactly 732 weight-four logical Paulis. The first commuting completion had nine common sets and 741 such Paulis. The two earlier unrestricted CSS codes have 798 and 771 respectively, counting the two pure families and their intersection.

### Bounds for binary CSS codes with n at most 24, k at least 12 and d at least 4

Write r,s for the X,Z ranks. Choose k+r positions whose unit vectors form a basis modulo the Z row space. Their X columns are distinct, nonzero and sum-free (no three distinct members sum to zero) because any X-kernel word of weight at most three belongs to the Z space. By disjoint translation by a member, such a set in dimension r has at most 2^(r-1) points. Thus both ranks are at least six, forcing r=s=6, n=24 and k=12.

Suppose a shortest nonzero X row word has weight h at most four. Its positions give a minimal dependence of Z columns by distance and minimality. Hence the Z space supported outside them has dimension 6-(h-1). The outside positions span dimension 24-h-(6-h+1)=17 modulo Z. Picking 17 independent ones gives 17 sum-free X columns in dimension five, impossible. Symmetry now makes both full sets sum-free.

For either side let F(u) be the sum over columns x of (-1)^(u dot x). By character orthogonality the sums of squares and cubes over u are 64*24 and zero respectively, since no triple sums to zero. If no linear functional equals one on all columns, for each nonzero u translate by a column with u dot x zero. In the half with u dot x one at most 16 columns can occur. Hence F(u) >= -8. Then the cubic sum is at least 24^3 - 8*(64*24-24^2) > 0, a contradiction.

Both sets thus lie in affine five-spaces. Both row spaces contain the all-ones word, so all weights are even. The eight omitted points B on a side sum to zero and have affine dimension b in {3,4,5}. Their affine dependencies have dimension 7-b. Apart from zero and the full set, these are all four-sets, by distinctness and complementation. Thus B splits into two disjoint affine planes.

A nonconstant row word has weight 16 minus its weight on B. For b=5 all nonconstant rows weigh at least ten. For b=3 there are three words of weight eight and others weigh at least twelve. For b=4 one word weighs eight. The two planes have a common nonzero direction. Rows of weight eight or ten are constant on at least one of the planes, so their linear parts vanish on this direction and cannot span six dimensions. A basis then needs a row of weight at least twelve. In all cases each basis weighs at least 60 and the maximum check weight is at least ten.

For each nonzero translation g, write m(g) for the number of unordered pairs in B with difference g. In the retained set the count is 8+m(g). Two distinct pairs with equal difference form a zero-sum four-set, counted three times. Therefore the number of four-sets is the sum of choose(8+m(g),2) divided by three. This is 364 plus the number in B, at least 366 per side. No weight-four stabilizers occur. Thus 732 is a lower bound.

With ideal readout, XX and ZZ each reach 31 syndromes. Each of XZ, XY and YZ reaches 24*23. YY reaches all 276 pair syndromes exactly when the two four-set families are disjoint. The affine parity and zero components separate all types. No two doubles differ by a stabilizer. Minimum-weight recovery therefore corrects 1,994 doubles out of 2,484 here, up from 1,968 in the first completion.

## Dead ends

No connected layout was found at squared diameter 13. A continuous fit reached diameter 3.931452416 but incurred 23 extra tree hops. I chose diameter four and zero extra hops. I claim no global optimum for geometry or weight five.

## Tools

GPT-6 in Codex assisted with research, programming and writing. I used Python, NumPy, Numba, SciPy, the challenge kit, HiGHS and SAT. I ran the searches sequentially on two logical processors with single-threaded numerical libraries.

## Reproduction

Use the following indices in column order.

```text
(0,1) (0,-1) (2,1) (1,1) (2,0) (1,2) (1,-2) (0,-2) (2,-1) (1,0) (-1,-1) (-1,0)
(2,-2) (-2,-1) (-3,1) (-2,1) (-1,3) (-2,0) (0,2) (-1,2) (-2,2) (0,0) (-1,1) (1,-1)
```

Map (i,j) to (i/2+j, sqrt(3)*i/2), then rotate counterclockwise by 1565786*pi/4000000. Keep the submitted precision. The ideal spacing is one and maximum check diameter four. Rounding the rotated coordinates to eight through twelve decimals passes the verifier tolerances. Seven fails the spacing test.

```sh
python verify/qldpc_verify.py codes/24-12-4-c.json
python verify/gate_changed.py --seed 241212 codes/24-12-4-c.json
python verify/gate_changed.py --seed 241213 codes/24-12-4-c.json
```
