# [[28,16,4]] bilayer CSS code with nine common logical quadruples

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

I targeted sixteen logical qubits on the 28-qubit CSS board at distance four. I prioritized maximum and total check weight, then physical weight-four logicals and the number of correctable double errors. For bilayer geometry I wanted short range, no extra tree hops, nearest-neighbor connectivity after any single edge deletion within a check and some rounding margin.

Here are the final columns in decimal, with bit zero in row zero.

```text
X = 51,19,3,35,8,56,40,24,52,4,36,20,18,2,34,50,14,30,46,62,21,5,37,53,9,41,57,25
Z = 61,26,33,38,40,58,4,6,45,24,17,20,3,1,36,22,13,10,35,52,29,56,51,54,8,42,19,49
```

## What was searched

Write the five-bit point labels as (p,a) on X and (q,b) on Z. The high three bits are nonzero, the low two arbitrary. Append a constant bit on both sides before changing bases. I sought a commuting pairing of the 28 labels minimizing I, the number of four-sets summing to zero on both sides.

I first rotated both low bits and the low two bits of each quotient label by the order-three cycle (1,2,3). Each side had one fixed point and nine triples. I matched triples with cyclic offsets, fixing the image of 17 to 4 or 20 and forbidding repeated (p,q). Among 110,481,408 leaves, 279,792 commuted and 6,768 attained I=9. The first commuting pairing had I=45. The unrestricted calculation below drops the rotation condition.

### Why nine is the minimum

Consider binary CSS codes with n at most 28, k at least 16 and d at least four, allowing degeneracy. Let X rank be r. Choose k+r positions whose coordinate vectors form a basis modulo the Z space. Their X columns are distinct, nonzero and sum-free since any kernel word of weight at most three belongs to the Z space. Translation by a member shows that a sum-free set has at most 2^(r-1) elements. Thus both ranks are at least six, forcing n=28, k=16 and ranks six.

If a shortest nonzero X word had weight h at most four, the corresponding Z columns would form a minimal dependence by distance and minimality. The Z space supported outside those positions has dimension 6-(h-1). Outside positions span dimension 28-h-(7-h)=21 modulo Z. Choosing 21 independent ones gives 21 sum-free X columns in dimension five, impossible. By symmetry both full sets are sum-free.

On either side let F(u) sum (-1)^(u dot x) over the columns. Character orthogonality gives sum F^2 = 64*28 and sum F^3 = 0. Unless some functional is constant one, each nonzero u has a column in its kernel. Translating by this column shows that at most 16 columns have u dot x one. Thus F(u) >= -4 and the cubic sum is at least 28^3-4*(64*28-28^2)>0, impossible.

Both column sets lie in affine five-spaces. Both row spaces contain the all-ones word, so all weights are even. The four omitted points sum to zero, hence form a plane. Translate it to the origin and use p and q for quotient labels. The seven nonzero quotient characters give words of weight 16 and complements of weight 12. The other 24 nonzero characters and their complements weigh 14. The weight-twelve words span dimension four, so each basis weighs at least 76 and some check at least 14.

Three nonzero differences within the omitted plane each give 14 retained pairs. The other 28 differences each give twelve. Counting pairs of equal difference and dividing by three gives 707 four-sets per side. Neither side has a stabilizer this light. Thus d=4 and the weight-four logical count up to phase is 1414+I.

### Joint moment calculation

Let M count occurrences of (p,q) and let t count unordered pairs with equal (p,q). Let H(u,v) be half the sum over positions of (-1)^(u dot x + v dot z) using the five-bit points. Split nonzero characters into seven quotient characters S and 24 others T. The origin is 14 and the margins are -2 on S, zero on T. In the interior, even intersections force H to equal 2 modulo four on same-type blocks and zero modulo four on cross-type blocks.

Interior sums of H^2 and H^4 are 6916 and 108304+1536I. Before subtracting the margins and origin, orthogonality gives 1024*28/4 and 1024*(3*28^2-2*28+24I)/16 from equal pairs and zero-sum quadruples. The S by S squared sum is 196+32t by the same calculation on M. Every S row or column has interior squared sum 220. The cross-type squared sum is thus 2688-64t. Substituting gives

```text
sum_same (H^2-4)(H^2-36) + sum_cross H^2(H^2-16) = 1536(I-9-t).
```

All terms are nonnegative. At I=9, M is binary, same-type magnitudes are 2 or 6, and cross-type magnitudes 0 or 4.

### Finite search at I=9

The XOR of the four neighbors q of p is Kp for a linear K. Indeed each bit of this XOR is orthogonal on the seven nonzero labels to the constant and all three coordinate functions by commutation. Their orthogonal complement consists of linear functions. By independent basis changes make K diagonal with its first k entries one, k=0 through 3.

When Kp=0 the neighbors are the four points with v(p) dot q one. Otherwise they are Kp and the three nonzero points orthogonal to v(p), with v(p) dot Kp one. The normals v form a permutation. To see this sum (-1)^(w dot q) over the neighbors for any nonzero w. A zero row sum Kp gives -4 times the indicator of v(p)=w. Other rows give -2 times the indicator of w dot Kp one plus 4 times the indicator of v(p)=w. Summing over p gives -4. Each nonzero w in the kernel of K transpose must occur exactly once among the Kp=0 rows, exhausting them. Each remaining w then occurs once too.

I scanned 7! permutations per rank, marking equivalent normals v'(Ap)=B^(-T)v(p) for invertible A,B with BK=KA. This left 4,3,4,4 ordered representatives. For each side a low bit must contain two ones per quotient class. Add an affine function of that quotient to fix the first bit in each class numbered 1,2,3,4 to one. These labels are affinely independent. This leaves 3^7*8 normalized words. For each word add all 64 linear functions of (p,q) and require every weight to be 10,14 or 18 by the cross-type test. Form unordered triples of surviving words summing to all ones. Any two give the low bits and the third complements their sum. Balance guarantees four distinct values per class. For each of the nine cross-side word pairs apply the 64 shifts to their XOR and require weights 8,12,16 or 20 by the same-type test.

The numbers of normalized configurations reaching 351,352,353,354 distinct YY syndromes were 88,785, 29,980, 2,856 and 302. No larger value occurred. These are counts before removing all equivalences. XX and ZZ reach 31 each. XZ, XY and YZ each reach 28*27. Constant bits and zero components separate the types. Distinct double errors cannot differ by a stabilizer, so 2,684 of 3,402 is the maximum correctable under ideal readout conditional on I=9.

### Layout

I tested 24 single-layer and 204 bilayer placements by annealing qubit moves with basis reselection and fitting continuous coordinates. Then I fixed 14 triangular sites, each holding two qubits. Their long pairs at squared distance above nine form two disjoint complete bipartite graphs with two and four qubits per part. I enumerated centers and leaves, retaining masks avoiding both ends of every long pair. For each side I required four independent weight-twelve rows and two weight-fourteen rows with different nonzero plane restrictions.

For the 302 top configurations this gave 7,139 assignments of the two groups before permutations within groups. I annealed each for 6,000 steps with a penalty for disconnected sites and bridges and a reward for nearest-neighbor edges. I rechecked the six best configuration winners by transpositions. The selected seed 294716 gave 235 edges summed over the twelve checks. Each projected graph remains connected after deleting any one edge. This geometric property makes no circuit-level claim.

## Evidence trail

One million surrogate trials per side gave the X witness [0,15,18,24] at seed 281603 and Z [0,11,19,27] at seed 281604. The file records upper bounds. A separate HiGHS MILP certificate gives exact distance four on each side and an independent SAT computation agrees. Each side has four rows of weight twelve and two of weight fourteen. All 36 cross intersections are even. The first commuting pairing and selected pairing have respectively 1,459 and 1,423 weight-four logicals and correct 2,609 and 2,684 doubles under minimum-weight recovery. Weight-five logicals increased from 2,256 to 2,400. I prioritized weight four.

## Dead ends

No single-layer trial met radius four. A sharper bilayer basis scored 0.112874721 but lost unit spacing at five decimals. I chose 0.112867069 with valid spacing at four through six decimals. I make no geometric optimality claim.

## Tools

GPT-6 in Codex assisted with search, proof and writing. I used Python, NumPy, SciPy, Numba, the challenge kit, HiGHS and SAT. Local searches ran serially on two logical processors.

## Reproduction

Use these indices with basis vectors (999279,38414) and (466372,884608) divided by one million. Put coincident qubits on separate layers. Keep six decimals for connectivity.

```text
(1,-1) (2,-1) (1,-2) (-1,1) (-1,-1) (0,-1) (-1,2) (-1,2) (2,-1) (1,-2) (2,0) (1,1) (1,1) (2,-2)
(0,1) (2,0) (1,0) (1,-1) (0,0) (-1,0) (0,0) (2,-2) (0,-1) (1,0) (-1,-1) (-1,0) (0,1) (-1,1)
```

```sh
python verify/qldpc_verify.py codes/28-16-4.json
python verify/gate_changed.py --seed 281612 codes/28-16-4.json
python verify/gate_changed.py --seed 281613 codes/28-16-4.json
```
