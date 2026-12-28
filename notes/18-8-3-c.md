# [[18,8,3]] single-layer CSS code from a finite search over paired column labels

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

I targeted weight seven in single-layer 2D. The earlier bilayer entries are Gideon Lee's CSS code in `codes/18-8-3.json` and @Ming-yuan-Liang's stabilizer code in `codes/18-8-3-b.json`. Their heaviest checks have weights nine and eight. Both have minimum nonidentity stabilizer weight eight. The present code has ten weight-seven stabilizers, so it differs under qubit permutations and local Clifford operations.

The construction has five X and five Z rows. Decimal labels give columns with row zero in the least significant bit.

```text
X = 1,2,3,4,5,6,7,8,9,10,12,16,17,18,20,25,26,28
Z = 1,16,25,10,9,12,18,6,26,20,2,5,8,4,3,17,7,28
```

## What was searched

I first tried a 37-site triangular grid. For 60 placements at squared diameter nine and 160 at twelve I placed the X labels by swaps and asked CaDiCaL to assign Z labels. I required even cross intersections, disjoint zero-sum triple families and no common check for any distant pair. NumPy permutations and a Python shuffle each used seed 180903. The swap seed was 180900 plus the zero-based start number. Each SAT call had a 6000-conflict budget. There were 14 successes, 30 infeasibility results and 176 budget stops. The first compact solution had 292 logical quadruples and corrected 664 doubles, with four extra tree hops. A preliminary walk over paired column exchanges visited 210000 ordered assignments including starts.

I then replaced sampling by the following finite enumeration. For binary CSS codes with n at most 18, k at least eight and d at least three, remove redundant checks and write r,s for the ranks. With t distinct nonzero X labels, zero columns and repetitions give n-t independent kernel words of weight at most two. By distance they are Z stabilizers. Thus k+r <= t <= 2^r-1, and likewise on the opposite side. Both ranks are at least four. If r=4 there are at least s-3 independent short Z words. In a basis starting with those, the number of different nonzero Z labels is at most 2(s-3)+7, smaller than k+s for s<=6. This excludes rank four on either side. Hence r=s=5, n=18 and k=8.

Two independent short checks on a side would leave at most 4+7 distinct nonzero labels there, below 13. A single short check gives at most 2+15=17, forcing a short check on the other side too. Both sides must then have exactly 17 distinct nonzero labels. Outside a two-site support all 15 nonzero four-bit labels occur, so any row independent of the short word weighs at least eight. At cap seven both sides therefore have 18 distinct nonzero labels. They require at least 5+20+9=34 ones, proving the maximum row weight is at least seven.

Enumerate all 18-subsets of the 31 nonzero five-bit labels, pruning when the lightest completion exceeds 35 ones. At cap seven there are 115 sets with 28, 29 or 30 zero-sum triples in counts 10, 60 and 45. Each nonzero row combination has weight above four. Undetected weight-three Paulis are pure triples or YYY on a shared triple. The minimum count is thus at least 56. The ten minimizing sets are bit permutations of X above. Equality requires no shared triple.

## Evidence trail

Fix X in the order shown. Permute the same labels for Z. Split positions by the high two Z bits into C, U, V, W for 11, 01, 10, 00 with sizes 3, 4, 4, 7. Commutation requires the X labels in C, U, V to have equal XOR. Keep the lexicographically first C under X bit permutations preserving the first three and last two bits as sets. Use the smaller site mask first for U,V, and assign 25,26,28 to C in site order by permuting the low Z bits. This gives 27491 partitions. Independently permute low labels 0,1,2,4 within U and V. Each low row needs four sites in W whose X labels cancel its XOR outside W. Choose all such subsets with pair intersections two and triple intersection one. These conditions give exactly the seven nonzero low labels. Of 2351360 commuting assignments, 1261500 have no shared triple. Counts after this partial symmetry reduction can include equivalent codes.

Reserve identity and all single-qubit errors. Count newly reached syndromes among the 1377 doubles. This gives the number corrected by a minimum-weight table since no stabilizer weighs one through four. If a syndrome contains c doubles it contributes c(c-1)/2 collisions. Summing gives 6 L3 + 3 L4, where Lj counts physical logical Paulis of weight j up to phase. A logical triple has three choices of shared site and two letter assignments, and a quadruple has three pairings. At cap seven and L3=56 the minimum L4 is 278. The largest double count is 688 at L4=280.

For compact layouts take all triangular lattice sites (i,j) with max(|i|,|j|,|i+j|)<=2 except one. Use squared distance a^2+ab+b^2 for displacement (a,b). Try the four hole representatives (-2,0), (-2,1), (-1,0), (0,0). Map sites at distance above three to qubits sharing no check by injective backtracking. Permute the remaining qubits on the isolated vertices of this distance constraint graph. Require nearest-neighbor connectivity within every row. There were 980 retained assignments. The smallest L4 was 288, with 670 recoverable doubles. Among ties I minimized the sum of bridge counts in the ten check graphs, obtaining 35.

Each witness used one million surrogate samples. X on [7,8,17] used seed 180803 and Z on [4,12,14] used seed 180804. Independent HiGHS MILP and SAT checks exclude lighter logicals. The exact distance is three.

## Dead ends

No assignment gave squared check diameter seven or less in this one-hole hexagon. The connected layouts retained for L4=278 and for 688 correctable doubles have squared diameter 13. These observations leave general planar optimality open. The compact assignment improves geometry at a cost in decoding. The best double count among the 980 was 672, at L4=292.

## Tools

GPT-6 in Codex assisted with the search, proof and writing. I used Python, NumPy, Numba, PySAT with CaDiCaL, the challenge research kit, MILP and SAT verification. Local heavy stages ran serially on two logical processors with single-threaded numerical libraries.

## Reproduction

The integer sites in column order are

```text
(-2,2) (2,-2) (0,0) (0,2) (-1,2) (1,0) (0,1) (2,-1) (1,1)
(1,-2) (2,0) (-1,-1) (-2,1) (0,-2) (-1,1) (0,-1) (1,-1) (-1,0)
```

The basis vectors have length 1.000000016 at angles 0.13510078027558767 radians and that angle plus pi/3. Round the resulting points to twelve decimals. The minimum spacing is 1.000000015999 and maximum check diameter 3.000000048000. Rounding to nine through twelve decimals preserves zero extra tree hops. Run the following from the repository root.

```sh
python verify/qldpc_verify.py codes/18-8-3-c.json
python verify/gate_changed.py --seed 180812 codes/18-8-3-c.json
python verify/gate_changed.py --seed 180813 codes/18-8-3-c.json
```
