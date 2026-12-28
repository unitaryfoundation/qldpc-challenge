# [[17,7,3]] single-layer CSS code with weight-seven checks on a triangular lattice

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

I targeted weight at most eight in single-layer 2D. The shorter CSS codes in `codes/15-7-3.json` and `codes/15-7-3-b.json` have maximum check weight eight. The new trade-off uses two more qubits to bring that maximum down to seven, retaining dimension seven and distance three. I wanted connected checks of small diameter with few low-weight logical errors.

Read these decimal columns in physical qubit order, bit zero giving row zero.

```text
X = 1,2,3,4,5,7,8,9,11,13,16,18,20,22,24,26,28
Z = 2,4,9,11,3,26,16,24,7,13,1,20,5,18,28,22,8
```

## What was searched

First I placed X labels on a radius-three triangular grid with squared check diameter at most nine. I tried 48 starts using NumPy permutations and an independent Python shuffle each seeded with 170703. Site swaps used seed 170700 plus the zero-based start and at most 34000 swaps. CaDiCaL assigned Z labels with a 6000-conflict budget, requiring a bijection, even cross intersections, disjoint zero-sum triple families and no common check on distant pairs. Two calls succeeded, 20 proved infeasibility and 26 reached their budget. The first solution at start 10 had 242 logical quadruples, 689 recoverable doubles and two extra tree hops.

I then enumerated the check pairs attaining the weight and triple bounds below, up to specified permutations. The common label set is the X list above. Except for the three columns 2,4,8, each Z label has exactly one of the two outer bits (values 1 and 16) set. Choose two disjoint seven-subsets U,V of positions, each with X labels summing to zero by XOR. These are the supports of the outer Z bits. Order U,V lexicographically by exchanging the bits. Of the remaining triples C keep the lexicographically least in each orbit under permutations of the middle three X bits and the two outer X bits. Permuting the middle Z bits lets us assign 2,4,8 in order on C.

This leaves 174 partitions. On each of U and V permute the seven middle-bit values 0 through 6. For each permutation compute three five-bit XOR sums of the X labels selected by its middle bits. Store every U permutation under its tuple of sums. For each V permutation look up the tuple needed to cancel its sums and the fixed contributions on C. All five Z rows now commute with X. Of 169472 commuting assignments, 98770 have no shared triple. These counts can include equivalent codes.

## Evidence trail

Consider binary CSS codes with n at most 17, k at least seven and d at least three, including degenerate codes. Remove redundant checks. Write r,s for the X and Z ranks. With t distinct nonzero X labels, zeros and repetitions give n-t independent kernel words of weight at most two. By distance these are Z stabilizers. Thus k+r <= t <= 2^r-1 and likewise for Z. Both ranks are at least four.

At cap seven, rank four cannot have 15 distinct nonzero labels since every nonzero row would weigh at least eight. With r=4 and at most 14 labels there are at least s-3 independent short Z words. Extend these to a basis. The number of distinct nonzero Z labels is at most 2(s-3)+7, at least s+7, forcing s=6 and exactly 13 labels. Then n=17 so four short X words span the X space and cover at most eight sites, a contradiction. Thus r=s=5, n=17 and k=7.

Two independent short checks on a side imply at most 4+7 distinct nonzero labels there, below 12. Thus each side has at least 16 labels. A short check leaves at least 14 nonzero four-bit labels outside its support. Every original row independent of this word weighs at least seven there and vanishes on the support. At most one distinct nonzero label can occur on the support, leaving at least 15 outside, which forces weight eight. Hence each side has 17 distinct nonzero labels. The lightest possible total weight is 5+20+6=31 per side, proving maximum weight at least seven.

Enumerate 17-subsets in order of label weight, pruning when the lightest completion exceeds 35 ones and keeping sets with at most seven ones per bit. Each of the 15335 sets has at least 18 zero-XOR triples. No nonzero row combination weighs below four. The ten minimizing sets are bit permutations of X above. Each pure triple gives a logical, and a shared triple adds YYY, giving a lower bound of 36 weight-three logical Paulis. At equality each side has exactly five weight-seven words and no lighter one.

Count physical Paulis up to phase. Group the 1224 doubles by syndrome and count newly reached syndromes after reserving identity and all singles. Each recovers one double under minimum-weight recovery since no nonidentity stabilizer weighs at most four. Pairs of doubles sharing a syndrome total 6 L3 + 3 L4, with Lj the number of logicals at weight j. A triple has three choices of overlap and two assignments of the letters there. Each quadruple has three pairings. The minimum L4 among retained assignments is 228, attained by 484 assignments. Four also attain the maximum of 713 recoverable doubles.

Take all triangular sites with max(|i|,|j|,|i+j|)<=2 and delete two. The 171 hole pairs have 22 representatives under rotations and reflections. A displacement (a,b) has squared distance a^2+ab+b^2. Injectively map sites touching a pair at squared distance above nine to qubits, allowing no common check for such pairs. Assign remaining qubits in every order. Require each check to be connected by nearest-neighbor edges. There are 50952 connected placements across 2216 ordered matrix pairs. All have squared diameter nine. Of these, 656 attain L4=228 and 572 of those recover 710 doubles, the largest count in this compact class. I minimized the number of bridges across the ten check graphs among these ties. The selected layout has 22 bridges in 84 edges.

One million surrogate samples per side produced the X witness on [1,6,11] at seed 170703 and Z on [1,4,5] at 170704. The HiGHS MILP and independent SAT checks both exclude lighter logicals. Both distances are exactly three.

## Dead ends

No compact assignment recovered 713 doubles. Allowing squared diameter twelve gave 312 connected placements for the four assignments attaining 713. I chose the smaller diameter for the competition. The layout enumeration concerns the specified two-hole hexagon. General planar optimality is open.

## Tools

GPT-6 in Codex assisted with the search, proof and writing. I used Python, NumPy, Numba, CaDiCaL through PySAT, the challenge kit, MILP and SAT verification. Heavy stages ran in sequence on two logical processors with single-threaded numerical libraries.

## Reproduction

The integer sites in column order are

```text
(0,2) (0,-2) (2,-1) (1,1) (2,0) (0,0) (-2,2) (-1,2) (1,0)
(0,1) (2,-2) (-1,-1) (1,-2) (0,-1) (-1,1) (-1,0) (1,-1)
```

Use basis vectors of length 1.000000016 at angles 0.13510078027558767 radians and that angle plus pi/3. Round coordinates to twelve decimals. Minimum spacing is 1.000000015999 and maximum check diameter 3.000000048001. Nine through twelve decimal places preserve zero extra tree hops.

```sh
python verify/qldpc_verify.py codes/17-7-3.json
python verify/gate_changed.py --seed 170712 codes/17-7-3.json
python verify/gate_changed.py --seed 170713 codes/17-7-3.json
```
