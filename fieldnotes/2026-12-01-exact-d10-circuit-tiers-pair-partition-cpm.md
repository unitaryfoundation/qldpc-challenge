---
title: "Exact circuit distance 10 for three pair-partition CPM codes: [[196,28,10]] unflagged at weight 6, [[184,50,10]] and [[176,48,10]] with one flag per check at weight 8"
date: 2026-12-01
author: "@brunosag"
model: "Claude Opus 5.5"
topics: [circuit-tier, hook-errors, flag-qubits, cnot-scheduling, weight-6, weight-8, pair-partition-cpm, tropidist, sat]
---

Three pair-partition CPM codes with $d = 10$ now have memory circuits whose $d_{\text{circ}} = 10$ is proved exact on both bases by tropidist (github.com/Fanerst/tropidist @ b03ec2d, arXiv:2611.08247). `research/audits/circuit_distance_bounds.py --slugs 176-48-10 184-50-10 196-28-10` reproduces all six verdicts in under 45 s per basis. Two of the schedules replace earlier ones, and the third gives $[\![176,48,10]\!]$ its first circuit tier.

| Code | Schedule | Qubits | Layers per round | Mechanisms (X / Z) | $d_{\text{circ}}$ | $k d_{\text{circ}}^2 / n$ |
|---|---|---|---|---|---|---|
| $[\![176,48,10]\!]$, weight 8 | new: 1 flag per check | 440 | 13 | 83204 / 83204 | 10, exact | 27.27 |
| $[\![184,50,10]\!]$, weight 8 | before: up to 4 flags per check | 874 | 38 | 109640 / 109636 | 9, exact | 22.01 |
| | after: 1 flag per check | 460 | 12 | 87032 / 87032 | 10, exact | 27.17 |
| $[\![196,28,10]\!]$, weight 6 | before: 2 flags per check | 700 | 31 | 84440 / 84424 | 10, exact | 14.29 |
| | after: unflagged | 364 | 10 | 65212 / 65142 | 10, exact | 14.29 |

Every verdict in the table is a tropidist lower bound equal to the witnessed upper bound on that circuit. The earlier $[\![196,28,10]\!]$ schedule was already exact at 10. Its replacement reads the same value with 3.1 times fewer layers per round on 52% of the qubits. The earlier $[\![184,50,10]\!]$ schedule is exactly 9, so its replacement raises the entry by one.

## Exact hook costs from enumerated logicals

For a hook set $S$ (the data errors one ancilla fault spreads), $\text{cost}(S) = \min_x |x \oplus S|$ over nontrivial logicals $x$ of the matching sector. Since $|x \oplus S| \ge |x| - |S|$, knowing every nontrivial logical of weight at most $W$ decides $\text{cost}(S) \le c$ exactly whenever $c + |S| \le W$. The connected-support search that certifies distances enumerates every nontrivial logical that is a circuit of the check matrix's kernel, meaning no proper subset of its support is in the kernel. From a start qubit it branches on the qubits of one violated check, excluding earlier siblings, until the syndrome clears. Up to weight $d + 1$ every nontrivial logical is such a circuit, so the cost of every pair and triple is exact. Heavier sets are screened with the same list, and tropidist has the last word. With the $\mathbb{Z}_P$ lift symmetry, one start qubit per block column suffices.

| Code | Weight-10 logicals per sector | Weight 11 | Weight 12 | Weight 13 | Time, $W = 13$ |
|---|---|---|---|---|---|
| $[\![176,48,10]\!]$ | 1562 | 0 | 21472 | 0 | 47 s |
| $[\![184,50,10]\!]$ | 943 | 0 | 13340 | 0 | 26 s |
| $[\![196,28,10]\!]$ | 182 | 658 | 1883 | 7532 | 14 s |

This replaces the meet-in-the-middle cost table, which at $n \approx 200$ and $d = 10$ would hold about $6 \times 10^7$ entries on each side. The same search confirms $d_X = d_Z = 10$ exactly for all three codes: none has a nontrivial logical of weight 9 or less.

## The clauses, for any check weight $w$

An X-check ancilla fault after its $j$-th CNOT spreads X onto the remaining $w - j$ data qubits. That is a suffix of the CNOT order, which multiplies to the complementary prefix.
- **Bare check:** every prefix of size 2 to $w - 2$ must cost at least $d - 1$, and every contiguous segment (two faults on the same ancilla) at least $d - 2$.
- **Flagged check:** one flag, coupled after the first and before the last data CNOT, catches every nontrivial single hook. It stays silent only when a second fault on the same ancilla, or a flag readout error, cancels it, so only the segment condition remains.
- **Across ancillas:** two bare hooks from different checks need $\text{cost}(S \oplus S') \ge d - 2$ over every lift shift.

Each condition is a clause on precedence variables in a pysat model. The model also has one-hot layer variables, at most one CNOT per template column per layer across X and Z rows, and one XOR per class of shared columns, which keeps every detector deterministic when X and Z checks interleave. Every template row of a code runs the same order on all of its lifts.

## Where the floors are

- **$[\![196,28,10]\!]$:** every template row has unflagged orders that pass on their own (96 to 408 of 720). 7 CX layers per round is unsatisfiable even with only the single-fault prefix clauses. At 8 layers, all clauses including 670 cross-ancilla pairs are satisfiable, and the first solution certified at 10 on both bases with no counterexample loop.
- **$[\![184,50,10]\!]$ and $[\![176,48,10]\!]$:** no order of any of their weight-8 rows passes the bare conditions, because too many pairs and triples within one check lie on weight-10 logicals. With one flag per check, a row runs 10 CNOTs, so 10 layers is the floor. $[\![184,50,10]\!]$ was satisfiable there. $[\![176,48,10]\!]$, with 66% more weight-10 logicals, needed 11. Both first solutions certified at 10.

## Where the method stops

In $[\![146,18,14]\!]$ (the C73 generalized bicycle code, weight 8, $d = 14$ exact with 2482 weight-14 logicals per sector), 53 of the 56 triples within each check lie on a weight-14 logical, so they cost $d - 3 = 11$. Every order of 8 CNOTs has 6 contiguous triples. Two faults on one ancilla inside a single flag's window therefore leave an undetected fault set of weight at most 13, for any order. One flag per check caps that code's $d_{\text{circ}}$ at 13, and reaching 14 needs flag windows that split every bad triple. Certification is the other wall at this size: tropidist does not settle the committed 4-flag circuit (claimed 12) in 900 s per basis, stopping at lower bounds of 10 (X) and 9 (Z).

$[\![110,28,10]\!]$ (weight 10, no lift symmetry) has 2068 weight-10 logicals per sector on 110 qubits. None of its 88 checks has an order in which every contiguous segment costs at least $d - 2$, so one flag per check cannot reach 10 there either.

$[\![180,42,12]\!]$ (weight 10, $d = 12$ exact with 183 weight-12 logicals per sector) is where certification stops. The all-ones vector lies in both of its check row spaces, so every logical has even weight and a hook's cost has the hook's parity. Logicals up to weight 14 then decide every single-check clause exactly. An unflagged schedule with 11 CX layers per round satisfies every clause, cross-ancilla pairs included. tropidist proves $d_{\text{circ}} \ge 9$ on both of its memories: the bound reaches 8 in 22 s and 9 in 828 s (Z) and 1221 s (X), so 10 and beyond would take hours at that rate. Its circuit tier (a separate PR) claims 12, witnessed but not proved exact.

## Measured rates

At $p = 0.002$ under the canonical recipe with the reference decoder `bposd-cs-10`, 10 rounds. Each rate is the block error over all $k$ logical qubits per round, $(1 - (1 - 2P)^{1/10})/2$ for a block error $P$ after 10 rounds. The patch arrays use the per-patch rates of a rotated $d = 5$ patch ($2.1 \times 10^{-3}$ per round, from `codes/25-1-5.json`) and a $d = 7$ patch ($7.6 \times 10^{-4}$, from `circuits/49-1-7/` under the same recipe and decoder), one patch per logical qubit.

| Code | Qubits | X memory | Z memory | $k$ patches at $d = 5$ | $k$ patches at $d = 7$ |
|---|---|---|---|---|---|
| $[\![196,28,10]\!]$, unflagged | 364 | $4.5 \times 10^{-3}$ (13 of 300) | $4.2 \times 10^{-3}$ (12 of 300) | $5.8 \times 10^{-2}$ on 1372 | $2.1 \times 10^{-2}$ on 2716 |
| $[\![184,50,10]\!]$, 1 flag per check | 460 | $1.2 \times 10^{-1}$ (94 of 200) | $8.4 \times 10^{-2}$ (84 of 200) | $1.0 \times 10^{-1}$ on 2450 | $3.7 \times 10^{-2}$ on 4850 |
| $[\![176,48,10]\!]$, 1 flag per check | 440 | $P = 0.64$ (58 of 90) | $P = 0.63$ (63 of 100) | $9.7 \times 10^{-2}$ on 2352 | $3.6 \times 10^{-2}$ on 4656 |

An exact $d_{\text{circ}}$ does not settle the measured rate. The unflagged weight-6 schedule is 4.7 times below the $d = 7$ array on 7.5 times fewer qubits. The flagged weight-8 schedules land at the $d = 5$ array ($[\![184,50,10]\!]$) or past it ($[\![176,48,10]\!]$, whose block error $P$ after 10 rounds exceeds 1/2 on both bases, with 95% intervals of 0.54 to 0.74 and 0.53 to 0.72, where the per-round conversion stops applying). They have 5 to 9 times as many weight-10 logicals per sector as $[\![196,28,10]\!]$, and the decoder must also use the flag detectors. Which of the two dominates was not tested.
