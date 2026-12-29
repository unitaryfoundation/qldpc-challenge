# [[22,10,4]] single-layer CSS code with disjoint logical quadruples

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

I targeted ten logical qubits at distance four in a single layer. I wanted both check spaces to have few four-column dependencies, with no support shared by X and Z. This also removes mixed weight-four logicals. I then looked for a basis with small total weight that permits connected checks.

These are the final decimal column labels, with bit zero in the first row on each side.

```text
X = 17,36,2,8,27,46,56,13,30,33,20,50,24,45,11,1,52,18,49,4,34,40
Z = 12,2,5,32,61,58,10,25,38,40,41,24,33,22,52,16,60,3,50,4,11,17
```

## What was searched

I started each side with six unit columns and 16 of the 20 triples on six bits. I omitted four triples of combined degrees 3,3,3,1,1,1. The 120 choices are equivalent under bit permutations. I took the first such omission in lexicographic order of sorted decimal labels and sorted the remaining columns. This restricts the search to one seed family.

I sampled 2,000 partial assignments for each of 6, 5, 4, 3 and 2 unit-to-unit matches, seeding NumPy inside Numba with 221000 plus the match count. After shuffling the units and triples separately on each side I exchanged some Z units with triples to set the match count and fixed the first ten pairs. I split the remaining Z labels into two groups of six. For each choice of six X positions for the first group, I enumerated the 720 permutations of each group and joined on the XOR sum of the low five bits' outer products, including the ten fixed pairs. The other commutation equations follow since each column initially has odd weight and every row has even weight.

Of 133,551 completions counted with multiplicity, ten had no common zero-sum four-set. I generated neighbors by grouping pairs of X columns with equal XOR. Within a group the pairs are disjoint. Swapping the corresponding Z columns for a subset of pairs preserves commutation when their Z differences sum to zero. I retained only assignments with disjoint four-set families. Two rounds added 114 and 359 distinct Z orders. Of these 483 orders including the seeds, 102 had the fewest observed weight-five logicals among the disjoint cases, 642. I count physical Paulis up to phase. A weight-five logical needs two four-sets meeting in three sites, since both kernels contain only even words and neither side has a short stabilizer.

I used 37 triangular sites with max(|i|,|j|,|i+j|) at most three. I annealed site moves and swaps, greedily choosing independent checks per side among the 31 row combinations of weight at most ten. I penalized excess diameter, extra components and leaves and rewarded edges. The initial eleven designs including the first completion gave 69 connected results in 88 trials at squared diameter limit 13. For the 102 orders I ran two starts each at 18,000 steps and two at 23,000 steps, adding penalties of 12 and 110 respectively per incidence above weight eight. I found 137 and eight connected results respectively. I reselected connected bases by weight, bridges, checks with bridges and edge count, then tried single site transpositions on the strongest candidates.

The selected Z order has zero-based index one when sorting the 483 orders by weight-five count then by label sequence. I used seed 227010 in the stronger penalty run. Swapping positions 6 and 18 (zero-based) and choosing bases reduced the bridge count from 43 to 41 at 108 incidences. Every check connects by nearest-neighbor edges. There are 129 such edges summed over checks.

## Evidence trail

One million surrogate samples per side gave the X witness on [10,11,17,18] at seed 221003 and Z on [12,15,18,21] at seed 221004. The file records upper bounds. A separate HiGHS MILP certificate establishes exact distance four and an independent SAT calculation agrees.

All 36 cross intersections are even. Each side has rank six, with three weight-eight and three weight-ten generators. There are no zero sums of one to three columns. Both sides have 252 zero-sum four-sets, with no common support. This yields 504 weight-four logical Paulis, down from 513 in the first completion.

Under ideal syndrome readout two different doubles with equal syndrome multiply to a pure weight-four logical. Hence only XX and ZZ have collisions. Each of these types reaches 31 syndromes since any 22 points in an affine binary five-space intersect every translate within it. Minimum-weight recovery therefore corrects 2079 - 462 + 62 = 1679 doubles, up from 1654.

### Bounds for binary CSS codes with n at most 22, k at least 10 and d at least 4

Let the X and Z ranks be r,s. Choose k+r positions whose unit vectors form a basis modulo the Z row space. Their X columns are nonzero, distinct and sum-free (no zero-sum triple), since any kernel word of weight at most three belongs to the Z space. A sum-free set in dimension r has at most 2^(r-1) elements by disjoint translation by any member. Both ranks are at least five and their sum is at most twelve.

A sum-free set in dimension five of size at least 11, or in dimension six of size at least 21, lies in an affine hyperplane f=1. Otherwise a shortest odd dependency has length five or seven. A seven-circuit spans dimension six. Each further point equals a sum of two or three circuit members, giving a shorter odd dependency using the complement in the latter case. For a five-circuit C, translate any occupied coset intersection of its four-dimensional span to include zero. All remaining points are pair sums from C. The pairs must intersect since two disjoint pairs sum to a member of C. At most four pairs are possible, giving at most five points per coset.

If a dimension-five subspace contains at least 11 of the X basis columns then all nonzero X columns in it belong to the same 16-point affine hyperplane. A nonzero outside label in the subspace would be a sum of at least three disjoint pairs of those basis columns by translation. Two such pairs give two kernel triples whose sum contradicts independence modulo Z.

If r=5, zeros and repeats give at least n-16 >= s-1 independent Z words of weight at most two. Start a Z basis with s-1 such words. Outside their supports at least k+s-2(s-1) >= 5 Z basis columns lie in dimension one, impossible. Symmetry gives r=s=6, n=22 and k=10. An X word of weight at most three leaves 19 or more positions in dimension five including at least 13 X basis columns. That gives three independent Z words of weight at most two, leaving at least ten Z basis columns in dimension three, impossible. The symmetric argument rules out short Z words. Thus both full column sets are sum-free.

Both row spaces contain the all-ones word, so all weights are even. If f uses h bits, at most h unit columns and h(6-h) pairs occur. The six rows therefore contain at least 66-2h-h(6-h) >= 50 ones and the maximum check weight is at least ten.

On either affine five-space the nonconstant affine functions restrict to complementary pairs of weights 6/16, 8/14 or 10/12. Call their counts a,b,c. Their character sums have magnitudes 10,6,2. Orthogonality gives 100a+36b+4c=32*22-22^2, so 3a+b=3. The fourth moment including the trivial character divided by 32 counts ordered zero-sum quadruples. Subtracting 22+6*231 repeated-index tuples and dividing by 24 gives 252+8a four-sets. No stabilizer weighs four. The two pure contributions alone give at least 504 logicals. For a=0 a basis weighs at least 3*8+3*10=54, and for a=1 at least 6+5*10=56. The submitted checks attain 108 in total.

## Dead ends

None of 132 trials at squared diameter limit twelve gave connected checks. Continuous fits from those starts and eight connected placements did not improve on the ideal lattice diameter sqrt(13) within numerical accuracy. A connected alternative with 22 bridges required 120 incidences. I prioritized 108 incidences. I make no optimality claim for the layout or the weight-five count.

## Tools

GPT-6 in Codex assisted with search, proof and writing. I used Python, NumPy, Numba, SciPy, the challenge kit, HiGHS and SAT. Computations ran sequentially on two logical processors with single-threaded numerical libraries.

## Reproduction

Use these indices in column order with basis vectors (144143,989557) and (-784910,619610) divided by one million.

```text
(1,2) (-1,-1) (2,1) (0,-2) (1,1) (1,-1) (1,0) (2,0) (0,0) (-1,2) (2,-1)
(0,2) (3,-1) (-1,1) (0,1) (-2,1) (0,-1) (3,-2) (-1,0) (-2,2) (2,-2) (1,-2)
```

Retain six decimals. Minimum spacing is 1.000000129809, maximum check diameter 3.605551745617 and extra tree hops zero.

```sh
python verify/qldpc_verify.py codes/22-10-4.json
python verify/gate_changed.py --seed 221012 codes/22-10-4.json
python verify/gate_changed.py --seed 221013 codes/22-10-4.json
```
