# [[26,14,4]] bilayer CSS code with disjoint logical quadruples

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

I targeted fourteen logical qubits at distance four on a CSS board. My aims were to minimize the heaviest check and total check weight, avoid mixed weight-four logicals, then minimize the number of weight-five logicals subject to the weight-four minimum. I also wanted connected check supports and a layout insensitive to the loss of any single nearest-neighbor edge within a check.

Here are the final column labels in decimal. Read bit zero in the first row of each matrix.

```text
X = 37,47,7,21,57,17,3,33,9,27,50,56,16,2,46,6,20,54,30,12,32,8,26,42,60,36
Z = 6,46,54,16,50,8,36,32,60,12,41,25,11,5,53,1,23,35,45,19,20,2,30,56,26,42
```

## What was searched

Let B = {1,2,3,4,8,12} in binary four-space, and let A be its ten-point complement. Append a bit t and a constant one, giving the column p + 16t + 32. Use three blocks in order, with X labels (A,0), (A,1), (B,1) in increasing p order within each. Put Z labels (P(A),1), (Q(A),0), (R(B),1), permuting within the respective blocks. Both weight-ten row words are now fixed and their supports disjoint. The common choice of B in both t slices is a search restriction.

The sums of A and B vanish. Thus the only outstanding commutation equations say that the three sums of binary four-by-four outer products cancel. I tabulated all 720 choices of R by this 16-bit key. To cut down the P search, any permutation of B extends to an affine map because B has exactly one affine dependence, the full set. The induced group of 720 permutations of A can act independently on the input and output by changing coordinates on both sides. The other blocks remain free. This reduces 10! permutations P to 20 double cosets.

For each block record the paired differences (XOR of the two input labels, XOR of the outputs) on unordered pairs. No common zero-sum four-set can exist if all these differences are distinct across the three lists. Indeed the two t bits distinguish the three blocks, so a common four-set has even size in each block. Conversely any repeated difference gives such a set.

Eight P representatives and 996,480 of the 3,628,800 permutations Q have no internal repeat. Looking up R gave 63,488 commuting matches. Six had disjoint P and Q differences, and all six also avoided every R difference. I keep orders separately without claiming inequivalence. The first commuting match before the disjointness filter had 18 common four-sets. The submitted ordering uses this Z list before changing bases.

```text
48,53,54,57,55,58,62,63,61,59,43,45,37,47,41,46,39,32,42,38,56,49,51,60,50,52
```

For layout I tried 72 single-layer placements and 192 bilayer placements on a triangular lattice, annealing site moves and swaps with greedy selection of independent rows from the 31 row combinations of weight at most twelve on either side. I penalized excessive distances, disconnected components, leaves and check weight and rewarded short edges. I also fitted continuous coordinates from these 264 starts. On bilayer placements at squared diameter at most nine I reselected connected bases by total weight, bridges, checks containing bridges and negative edge count. I identified coincident qubits within each check for these graph diagnostics. I tried all transpositions repeatedly on the six highest-ranked placements until no further improvement.

The winner used placement seed 261017, 12,000 steps and nine improving transpositions. It retained total weight 140, increased the number of nearest-neighbor edges from 181 to 236 and had zero bridges throughout the improvement. Edges are counted separately per check. All twelve projected check graphs remain connected after deletion of any one edge. This statement concerns graph connectivity and makes no claim about circuit fault tolerance.

## Evidence trail

One million surrogate trials per side gave the X witness on [3,10,19,25] at seed 261403 and Z on [4,7,13,22] at seed 261404. These are witnessed upper bounds in the code file. The separate HiGHS MILP certificate establishes exact distance four and an independent SAT calculation agrees.

The X and Z ranks are six and all 36 cross intersections are even. Each side has one check of weight ten and five of weight twelve. The two sets of 515 zero-sum four-sets are disjoint. The physical logical counts up to phase are 1,030 at weight four and 1,640 at weight five. The first commuting match had 1,048 and 1,548 respectively.

### Bounds for binary CSS codes with n at most 26, k at least 14 and d at least 4

Choose k+r positions whose coordinate vectors form a basis modulo the Z space, where r is X rank. Their X columns are distinct, nonzero and sum-free (no three distinct points sum to zero), since every kernel word of weight at most three belongs to the Z space. A sum-free set has at most 2^(r-1) members by disjoint translation by a member. Both ranks are therefore at least six, forcing ranks six, n=26 and k=14.

If a shortest nonzero X row word has weight h at most four, the corresponding Z columns form a minimal dependence by distance and minimality. The Z space supported outside those positions has dimension 6-(h-1). The remaining positions span dimension 26-h-(7-h)=19 modulo Z. Choosing 19 independent ones would give 19 sum-free X columns in dimension five, impossible. By symmetry both full column sets are sum-free.

On one side let F(u) sum (-1)^(u dot x) over all columns. Character orthogonality gives sum F^2 = 64*26 and sum F^3 = 0. Unless a linear functional equals one on every column, translation by a column in the kernel of any nonzero u bounds the number with u dot x one by 16. Then F(u) >= -6 and the cubic sum is at least 26^3-6*(64*26-26^2)>0, impossible.

Both column sets thus lie in affine five-spaces. Both row spaces contain the all-ones word, making every weight even. The six omitted points sum to zero and have no proper affine dependence by distinctness and complementation. The affine functions on them give every even six-bit pattern twice. Subtract the weights of these patterns from 16 for nonconstant functions to obtain the full row enumerator 1 + t^10 + 30 t^12 + 30 t^14 + t^16 + t^26. Hence each basis weighs at least 70 and some check at least twelve.

The 15 pair differences among omitted points are distinct. Among retained points, 15 translations give 11 unordered pairs each, and 16 give ten each. Counting two pairs of equal difference and dividing by three gives 515 four-sets. No stabilizer weighs four. Thus the number of weight-four logicals is 1030+I where I counts common four-sets.

Under perfect readout XX and ZZ each reach 31 syndromes, XZ, XY and YZ each reach 26*25, and YY reaches at most 325. The affine parity and zero components distinguish these types. YY reaches 325 exactly for I=0. Minimum-weight recovery corrects 2,337 of 2,925 doubles here, up from 2,288 in the first match.

### Weight five at I=0

For each of 32 linear parts per side choose the affine word with weight divisible by four. Write its signs as X_u(i) or Z_v(i). Let h(u,v) be half their inner product, and a,b its zero column and row. The marginals are 13, one -3 and thirty ones. By orthogonality of checks h is 1 modulo four. The entry q at the two special indices is 2L-7, where L is the even intersection size of the two weight-ten words.

Over the 961 mixed entries the sums of h, h^2 and h^4 are -67+32L, 6409 and 97681. For the first sum use that the nonconstant signs sum at a position to eight times its weight-ten indicator minus one. For the other sums expand and apply character orthogonality, counting equal pairs and repeated-index quadruples only. Thus the sum of (h+3)^2(h-1)(h-5) is 768(2-L). Every term is nonnegative. Hence L is zero or two, and the q term exhausts the sum in either case. All other mixed entries lie in {-3,1,5}.

The number of ordered triples whose two column sums both occur is sum(a b h^3)/32 by character orthogonality. On mixed entries the sums weighted by a b of 1,h,h^2 are 729,117,4817+16q^2. Use h^3=3h^2+13h-15 except at q, and add 374179 from the zero row and column to the weighted cube. This yields 11816 or 11864 triples. Remove 1976 triples with a repetition and divide by six. The remaining triples index two different four-set completions meeting in three positions, exactly the weight-five logicals since both kernels are even. The counts are 1640 for L=0 and 1648 for L=2.

## Dead ends

No single-layer trial met radius four. A continuous bilayer fit reached 2.962243 but added five extra tree hops. I chose zero extra hops and no bridges. I make no geometric optimality claim.

## Tools

GPT-6 in Codex assisted with the search, proof and writing. I used Python, NumPy, Numba, SciPy, the challenge kit, HiGHS and SAT. Searches ran sequentially on two logical processors.

## Reproduction

Use these site indices with basis vectors (784910,619610) and (-144143,989557) divided by one million. Each duplicate site uses two layers. Retain six decimals.

```text
(0,1) (0,-1) (-1,-1) (0,-1) (-1,0) (1,-2) (1,0) (0,-2) (0,0) (1,-1) (-2,0) (-1,-1) (-2,1)
(-2,2) (-2,1) (-1,2) (-1,1) (0,0) (-1,0) (-2,2) (-2,0) (-1,2) (0,1) (-1,1) (1,0) (1,-1)
```

```sh
python verify/qldpc_verify.py codes/26-14-4.json
python verify/gate_changed.py --seed 261412 codes/26-14-4.json
python verify/gate_changed.py --seed 261413 codes/26-14-4.json
```
