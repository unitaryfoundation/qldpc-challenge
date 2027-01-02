# [[30,20,3]] bilayer CSS code with disjoint logical triples

Feng-Yuan Kuang ([@fykuang02](https://github.com/fykuang02)), solver, Huazhong University of Science and Technology

## Direction & hypothesis

Can 30 physical qubits encode 20 logical qubits at distance three with five X and five Z checks, all of weight 15? I targeted the any-weight bilayer CSS frontier. A column permutation within each pair of stacked qubits preserves the set of planar sites touched by every Z check. That gives a way to remove common zero-sum triples from the two check matrices while retaining a compact placement.

## What was searched

I paired the 30 distinct labels into 15 planar sites, two qubits per site. I alternated pair and site reassignments with coordinate relaxation under a smooth spacing and diameter penalty, followed by SLSQP refinement. The geometry search used seeds 301 and 302 with 430,000 proposals each and a diameter target of 2.96. Seeds 303 through 305 used 560,000 each at target 2.875. Several runs reached the same diameter to nine decimals.

For the selected geometry, seed 302 at proposal 118809, the initial Z assignment exchanged labels 9 and 22. I then optimized assignments on fixed sites. Every third step with a nontrivial proposed move and at most two excess nearest-neighbor components on the X checks, I examined the compatible sets of Z switches. A triangular basis of binary outer products gives one switch mask and a basis of the null space. Enumerating that affine space tests every compatible subset for the sampled placement. I required full syndrome coverage through weight two, targeted zero common triples, and used the count of weight-four logical operators to resolve ties.

The final sweep used nine seeds, 0 through 8, for each of five placements, with 300,000 proposals per run. The chosen result came from seed 0, proposal 52789, using zero-based counting. On the same planar sites this reduced the weight-three logical count from 392 to 280 and the weight-four count from 2695 to 2615. The spanning-tree routing estimate fell from six to four in total, with a maximum of one per check. It gives a routing lower bound. Circuit performance would require a separate test.

## Result

The 30 X columns are the five-bit labels 1 through 30 in increasing order, lowest bit first. The Z columns start in the same order and exchange these pairs of labels:

    (1,5) (2,10) (3,7) (4,6) (8,24) (9,23)
    (12,14) (15,30) (16,17) (18,26) (19,29) (22,25)

Each listed pair shares one planar site. Write J = 31 and Q(v) = v v^T for a five-bit column over the binary field. Summing Q over all nonzero columns gives zero because a bit occurs 16 times and each pair of bits occurs eight times. Omitting J leaves Q(J). A transposition of labels a and b adds Q(a XOR b) to the cross product. The differences in order are

    4, 8, 4, 2, 16, 30, 2, 17, 1, 8, 14, 15.

The repeated terms cancel and Q(16) + Q(30) + Q(17) + Q(1) + Q(14) + Q(15) = Q(31). Hence the two matrices commute. Each contains all five unit columns, has rank five, and has distinct nonzero columns. This excludes undetected errors of weight one or two. Every nonzero row combination has weight at least 15, so the reported weight-three witnesses are logical. The JSON records upper bounds. The witness searches used 1,000,000 trials per side with seeds 302003 and 302004. HiGHS MILP and CryptoMiniSat independently excluded smaller weights on both sides. The accompanying certificate records the MILP result.

### Two tight lower bounds

Consider any binary CSS code with n at most 30, k at least 20 and distance at least three, allowing degeneracy. Choose independent subsets of the supplied checks, of ranks r and s. If the first matrix has m distinct nonzero columns, each zero column and each duplicate relative to a fixed representative gives an independent kernel vector of weight one or two. These must all be stabilizers of the opposite type. Thus

    2^r - 1 >= m >= n - s = k + r.

It follows that r and s are each at least five, forcing r = s = 5, n = 30 and k = 20. Each matrix contains at least 25 distinct nonzero labels. A nonzero linear functional vanishes on only 15 nonzero five-bit columns, so a nonzero row combination has weight at least ten. This rules out zero and duplicate columns on either side. Each matrix therefore consists of the 31 nonzero labels with one omitted. Every nonzero row weighs at least 15 and the construction attains maximum weight 15.

There are 31 times 30 divided by 6 unordered zero-sum triples before deletion. Removing a single label deletes 15 triples, leaving 140 on each side. A nonzero component of an undetected weight-three Pauli must occupy the whole triple. Consequently the physical logical count up to phase is 280 plus the number of common triples. Direct enumeration for the listed permutation gives no common triple. This attains the lower bound of 280.

### Double errors and weight-four count

The ten independent checks give 1024 syndromes. The identity and single errors occupy 91. With perfect readout at most 933 double errors can be corrected while retaining all single-error corrections, since no two distinct errors through weight two can differ by a stabilizer.

All syndromes are attained through weight two. If neither half equals J, two pure errors suffice, possibly on one qubit. For (J,b) with b neither zero nor J, take Y on the qubit with Z label b and add a pure Z to complete the X-check syndrome J. Two pure Z errors with complementary X labels realize (J,0). The other order is symmetric. Labels 11 and 20 are complementary in both matrices, so two Y errors realize (J,J). This proves attainability of all 933 corrections under ideal syndrome decoding.

## Dead ends

The connected alternative at diameter 3.000006 also has 280 weight-three logical operators and reaches 933 correctable doubles. It has 2599 weight-four logical operators and zero estimated routing overhead. I chose the higher geometric score of the more compact layout. Neither the geometry nor the weight-four count has a global optimality proof.

## Tools

GPT-6 in Codex assisted the search, analysis and writing. The computation used Python, NumPy, SciPy, Numba, CryptoMiniSat and the QEC Challenge tools on CPU.

## Reproduction

Read the ordered coordinates in `codes/30-20-3.json`. The minimum distance between distinct sites is 1.000002000009. The largest distance within a check is 2.909318729833, giving a two-layer geometric score of 0.08375023586.

Test all triples for zero XOR in each column list. For the weight-four count, group all 3915 double errors by syndrome and sum the number of unordered pairs within each group. Two such errors on overlapping supports multiply to a weight-three logical, with six decompositions per logical. On disjoint supports they multiply to a weight-four logical, with three decompositions per logical. Subtract six times the weight-three count and divide by three. Stabilizers have weight at least 15, so all these nontrivial products are logical.

For the independent distance tests run `python verify/certify.py codes/30-20-3.json` and `python verify/sat_certify.py codes/30-20-3.json`.
