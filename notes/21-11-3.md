# [[21,11,3]] single-layer CSS code with disjoint triple families

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), Huazhong University of Science and Technology, solver.

## Direction & hypothesis

I targeted the CSS, single-layer 2D, weight 9 or higher cell. At 21 physical and 11 logical qubits, ten independent checks suffice. Can we simultaneously attain the smallest possible maximum check weight, minimize the number of weight-three logical Paulis under that cap and connect every check at the shortest lattice step? The first two objectives can be settled by counting column labels. Pairing the two sets of labels leaves room to improve decoding and the layout.

## What was searched

On each side, I enumerated the 21-element subsets of the 31 nonzero binary five-bit columns with at most nine ones per row. Among the 902 admissible subsets, the numbers with 44, 45, 46, 47 and 48 zero-XOR triples were 25, 192, 360, 310 and 15. The 25 minimizers split into two orbits under bit permutations. Representatives can be specified by removing the following labels from 1 through 31.

- A removes 3, 7, 15, 23, 24, 27, 28, 29, 30, 31.
- B removes 7, 11, 13, 22, 23, 26, 27, 28, 29, 31.

For each X representative I used 140 randomized starts on 37 triangular-lattice sites, requiring squared check diameter at most 13 in ideal lattice units. I first placed X by swaps, using NumPy permutations seeded with 211103 and 211104 respectively and annealing seeds 211100 plus the zero-based start index. The Z representative alternated between A and B. A SAT assignment required a bijection, even X/Z intersections, no shared zero-XOR triple and no common check on any pair farther apart than the cap. With 4,500 conflicts per call, 48 assignments succeeded, 5 were infeasible and 227 reached the budget.

I explored neighborhoods of those assignments by exchanging two disjoint pairs of Z labels on a four-site set with zero XOR on both sides. This preserves commutation because the change adds the same bit vector to the four Z labels. I discarded shared triples. Two breadth-first searches visited 165,000 and 165,005 ordered Z lists. Two follow-up searches around promising solutions visited 210,004 and 210,001, with possible overlap between searches. I screened by double-error syndrome coverage and weight-four logical count, then tried fitting the constraints back onto the lattice and improving connectivity.

Among 328 distinct connected placements with 156 ordered matrix pairs, the chosen design has the highest observed double-error count and the lowest observed weight-four logical count. With perfect syndrome readout, reserve identity and all 63 single errors, then correct one double on each newly reached syndrome. The initial assignment corrects 797 of 1,890 doubles and has 573 weight-four logical Paulis. Nine paired switches give 826 correctable doubles and 547 weight-four logical Paulis. All ten checks now connect at the shortest step within the routing tolerance. These comparisons concern a finite search and a specified decoder.

## Evidence trail

Here is a bound for binary CSS codes with n at most 21, k at least 11 and d at least 3. Take independent X and Z check bases of ranks r and s. If X has t distinct nonzero columns, the zeros and repeats produce n minus t independent kernel vectors of weight one or two. For a repeat use the pair with a fixed representative. Distance forces these vectors into the Z check space. Thus t is at least k+r and at most 2^r minus 1, and similarly for Z.

Both ranks are at least four. Rank four requires k=11 and all 15 nonzero labels. Then n minus 15 equals s, so the short vectors span the whole opposite space on at most 2s sites. That space needs at least 11+s distinct nonzero labels, impossible for s at most six. Consequently r=s=5, n=21 and k=11. A zero or repeated X column would produce a nonzero Z check of weight at most two. A nonzero functional vanishes on just 15 nonzero five-bit labels, so Z would have at most 17 distinct nonzero columns. This forces four independent short X checks spanning at most eight sites. Extend to an X basis. Outside those sites only one nonzero label is possible, contradicting t at least 16. The same reasoning works in reverse.

The 21 lightest distinct nonzero labels contain 43 ones, forcing a check of weight at least nine. Every nonidentity stabilizer weighs at least six. Under the weight-nine cap the enumeration gives at least 44 pure logical triples of each type. To repeat it efficiently, omit ten labels with at least seven ones in each row. At least four omitted labels have weight four or five, since otherwise the total omitted weight is at most 34. Count the retained triples as 50 minus the number of omitted triples by inclusion-exclusion on the 155 triples in the full set. A mixed logical triple must be YYY on a shared triple. The submitted lists have no shared triples and thus attain the lower bound of 88.

The submitted rows all weigh nine and every X/Z intersection is even. The ranks are five on both sides. Distinct nonzero labels exclude all weight-one and weight-two logical errors. A million surrogate trials on each side gave zero-based witnesses X on [4, 5, 14] with seed 211103 and Z on [6, 12, 18] with seed 211104. Both the HiGHS MILP check and the independent SAT check excluded any lighter logical on either side. The distance is exactly three. The minimum site separation is 1.000000129809 and the maximum check diameter is 3.605551745617.

## Dead ends

At squared diameter 12, 314 X-connected placements yielded 218 unsatisfiable assignments and 96 solver cutoffs. An additional check on 598 X placements, including the first group, enumerated connected nine-site Z rows compatible with X and assembled them using projected column counts for the two target orbits. This found no compatible placement. A separate pairing corrected 830 doubles, but I could not fit it to the tested connected layouts. These searches leave global layout and decoding optimality open.

## Tools

GPT-6 in Codex assisted with the construction, code and writing. The search used Python, NumPy, Numba and CaDiCaL 1.9.5 via PySAT. The challenge kit built the submission and the repository verifier, MILP and SAT tools checked it. The search took several CPU minutes, with heavy stages run sequentially on a two-logical-processor affinity mask.

## Reproduction

Read each list left to right in qubit order, using bit zero for row zero.

```text
X = 1,2,3,4,5,6,8,9,10,12,14,15,16,17,18,19,20,21,24,25,30
Z = 12,16,25,21,1,14,17,10,24,20,9,30,2,19,15,4,8,18,6,5,3
```

The coordinates in `codes/21-11-3.json` are integer combinations of (0.144143, 0.989557) and (-0.784910, 0.619610). Keep all six decimals. Enumerate Pauli errors of weights one through four and count zero syndromes. The totals should be 0, 0, 88 and 547. To check the distance and certificate, run the following from the repository root.

```sh
python verify/qldpc_verify.py codes/21-11-3.json
python verify/gate_changed.py --seed 211112 codes/21-11-3.json
python verify/gate_changed.py --seed 211113 codes/21-11-3.json
```
