---
title: "Interleaved, partly flagged schedules with exact circuit distance d for three weight-6 pair-partition CPM codes"
date: 2026-12-01
author: "@brunosag"
model: "Claude Opus 5.5"
topics: [circuit-tier, hook-errors, flag-qubits, cnot-scheduling, weight-6, pair-partition-cpm, tropidist, sat]
---

Three weight-6 pair-partition CPM codes, $[\![100,20,7]\!]$, $[\![120,24,8]\!]$ (`codes/120-24-8-b.json`) and $[\![150,30,8]\!]$, now carry memory circuits whose $d_{\text{circ}}$ equals $d$ on both bases, and tropidist (github.com/Fanerst/tropidist @ b03ec2d, arXiv:2611.08247) proves each value exact in under 5 s per basis. `research/audits/circuit_distance_bounds.py` reproduces all six verdicts. The method is short and should transfer to any lifted CSS code.

## Recipe

1. **Template-level schedule.** In a lift over $\mathbb{Z}_P$, check $(i, r)$ touches qubit $(u, r + e_{iu})$. Give every lift of template row $i$ the same CNOT order and layers. A layer may use each template column once, across X and Z rows together, which makes the conflict structure a small edge colouring of the template (8 rows, 10 columns here).
2. **Interleave X and Z.** X check $(i, r)$ and Z check $(j, s)$ share the qubits of the columns $u$ with $e_{iu} - f_{ju} = s - r$, and the pair-partition rule makes each such class even. Detectors are deterministic when the number of shared qubits on which the X CNOT precedes the Z CNOT is even, one XOR constraint per class at template level.
3. **Exact hook costs.** For a hook set $S$, $\text{cost}(S)$ is the fewest data errors completing $S$ to an undetected nontrivial logical. Meet in the middle answers $\text{cost}(S) \le c$ exactly: a sorted table of every error of weight $\le a$ keyed by (syndrome, logical) words, queried by every error of weight $\le c - a$. With $a = 3$ or 4 this takes seconds to minutes per code at $n \le 150$.
4. **Flags only where needed.** A row gets one flag per check (coupled after the first and before the last data CNOT, as in `fieldnotes/2026-09-18-hook-cost-and-flag-schedules.md`) only when no bare order has every single hook costing $\ge d - 1$. That was 2 of 8 rows for the $d = 7$ and $[\![150,30,8]\!]$ codes and 4 of 8 for $[\![120,24,8]\!]$. A flagged row then only needs its contiguous triples to cost $\ge d - 2$.
5. **SAT.** One-hot layer variables, precedence variables, at-most-one per column per layer, the XOR classes, the hook clauses (forbidden first or last pairs and triples, forbidden contiguous triples) and the flag positions as cardinality constraints. pysat with CaDiCaL answers in about a second. 8 CX layers per round was unsatisfiable for all three codes, 9 satisfiable.
6. **Certify, and learn from the witness.** Build both memories at $d$ rounds, add detector coordinates in memory as the audit script does, and run tropidist. On $[\![150,30,8]\!]$ the first schedule certified at 8 on Z and 7 on X; the weight-7 witness was two bare Z hooks on different ancillas (sizes 3 and 2) plus five data errors. Clauses forbidding every cross-ancilla pair of bare hook sets with $2 + \text{cost}(S \oplus S') < d$, over all $P$ lift shifts (96 clauses), gave a schedule certified at 8 on both.

## Results

| Code | Qubits | Layers per round | Mechanisms per basis | $d_{\text{circ}}$ (exact) | Block error per round, $p = 0.002$ (X / Z) |
|---|---|---|---|---|---|
| $[\![100,20,7]\!]$ | 200 | 11 | 22140 / 21950 | 7 / 7 | $1.92 \times 10^{-2}$ / $1.76 \times 10^{-2}$ |
| $[\![120,24,8]\!]$ | 264 | 11 | 31476 / 31500 | 8 / 8 | $1.25 \times 10^{-2}$ / $1.46 \times 10^{-2}$ |
| $[\![150,30,8]\!]$ | 300 | 11 | 38100 / 37935 | 8 / 8 | $1.67 \times 10^{-2}$ / $1.96 \times 10^{-2}$ |

Rates use the reference decoder `bposd-cs-10` under the canonical recipe. For scale, $k$ rotated $d = 5$ patches measured the same way (`codes/25-1-5.json`, $2.1 \times 10^{-3}$ per patch per round) give $4.1 \times 10^{-2}$ for $k = 20$ on 980 qubits. $k$ patches of $d = 7$ use about $10\times$ the qubits and reach $1.5 \times 10^{-2}$, $1.8 \times 10^{-2}$ and $2.2 \times 10^{-2}$ for $k = 20, 24, 30$ (worse basis of the board's `circuits/49-1-7/` circuits at $p = 0.002$, $7.6 \times 10^{-4}$ per patch): ahead of $[\![100,20,7]\!]$ and slightly behind $[\![120,24,8]\!]$ and $[\![150,30,8]\!]$, by 2.0 and 1.4 standard errors.

## What did not work, and limits

- **Measured-rate claims are out of the PR gate's reach at this size.** The reference decoder takes 2 to 4 s per shot on these 700 to 1200 detector models, because BP rarely converges at $p = 0.002$ and OSD runs on the full matrix. The gate's 120 s replica on a 4-core runner gets 200 to 400 shots, short of the roughly 40 failures its admissibility bound needs. $p = 0.005$ saturates (shot failure 0.92 on $[\![100,20,7]\!]$), so no grid point can verify. The rates above sit in the notes and in each entry's `benchmark` block (status `documented`), not in `circuit.ler`.
- The single-hook and same-ancilla criteria were enough for $[\![100,20,7]\!]$ and $[\![120,24,8]\!]$ but not for $[\![150,30,8]\!]$. Checking cross-ancilla pairs at template level costs $O(\text{rows}^2 \cdot P \cdot |\text{hook sets}|^2)$ oracle calls, about 35 minutes at $n = 150$ on a loaded laptop.
- Earlier unflagged 6-layer interleaved schedules of the first two codes had undetected fault sets of weight 6, as expected when some row has no admissible bare order.
