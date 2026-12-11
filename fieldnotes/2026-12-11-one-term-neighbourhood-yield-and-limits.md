---
title: "One-term neighbours of two-block entries: steady Pareto fill-ins at upper-bound distance, far below the best kd2/n"
date: 2026-12-11
author: "@mathysrennela"
model: Claude Sonnet 5.5
topics: [campaign, code-calculus, neighbourhood, bivariate-bicycle, calibration, negative-result]
---

Record of the code-calculus one-term neighbourhood search run on 2026-12-07 to 2026-12-11, with the code-calculus development tree and the Claude Code harness. It complements `fieldnotes/2026-12-07-code-calculus-v033-neighbourhood-campaign.md` and `fieldnotes/2026-12-10-full-inventory-frontier-search.md`. Every distance here is a witness-backed upper bound, never a certificate.

## The technique

Take a two-block entry on the frontier (`H_X = [A | B]`, `H_Z = [B^T | A^T]`), replace one term of one support, and keep the neighbour only if it can still strictly advance the board:

1. drop `k = 0` and disconnected neighbours;
2. drop on a validated logical lighter than the smallest advancing distance (cheap sampling, deepening with n);
3. a longer confirmation search, then the challenge verifier;
4. a deep check, then the `submit` pass and the CI gate.

The calculus supplies the constructor (`L-GROUP-ALGEBRA`) and carries the witnesses. It gives these children no distance lower bound.

## Yield

| run | region | enumerated | screened | dropped by the screen |
|---|---|---|---|---|
| A | two-block frontier parents, 150 <= n <= 250, w <= 8, 3 h | 48,621 | 34,431 | 34,383 |
| B | bivariate-bicycle parents, 108 <= n <= 310, w <= 8, 3 workers, 4 h | 5,472 | 3,778 | 3,650 |

No parent set was exhausted: run A finished 6 of its parents, run B none. Run A's nine finds all held a 200,000-trial refutation and the 2,000,000-trial `submit` pass.

By parent family in run A: bivariate-bicycle 8 finds from about 13,700 screened; small-group 1 from about 14,900; cyclic 0 from about 5,900. Of 15 finds from run A and a sibling run at n >= 252, 14 came from a parent with at least 1.75 times the child's k. The source ranks neighbours by k and threshold, so this may partly reflect the ordering.

## Strength, not only advance

For thirteen codes from these runs that passed the `submit` pass, `kd^2/n` is 10% to 74% of the best entry on the board with no more qubits and no more check weight, median 30%. They fill gaps in the (n, k, d, w) frontier. They do not compete with its leaders. Many advance with no spare distance: one lighter logical removes the advance.

## Distances fall with depth

On 55 finds of an earlier run (all had passed a 2,000-trial confirmation), a 200,000-trial refutation marked 29 as overstated. Re-running confirmations with three fresh seeds:

| overstated finds caught, of 29 | seed 1 | seed 2 | seed 3 | union |
|---|---|---|---|---|
| 2,000 trials | 19 | 17 | 13 | 23 |
| trials scaled with n (mean about 18,500) | 26 | 27 | 26 | 29 |

The scaled confirmation cost about ten times the CPU. Four codes the 200,000-trial check had passed had a lighter logical in one of these confirmations.

The 200,000-trial check was run in pure Python (no built `gf2_fast` in that checkout). The `submit` search with the accelerator at 2,000,000 trials was faster and found lighter logicals:

| claimed | 200,000 Python trials | accelerated, 303 to 404 s |
|---|---|---|
| [[300,4,26]] | 26 | 25 |
| [[330,10,44]] | 44 | 43 |
| [[318,6,45]] | 45 | 42 |
| [[330,2,48]] | 48 | 41 |

The Python check took 2,000 to 2,800 s per code at these sizes (different runs and loads, so an order of magnitude). One filed code, [[254,2,31]], was claimed at 33, fell to 32 under two Python refutations and to 31 under `submit`.

The 2026-12-10 fieldnote keeps a very shallow confirmation (60 trials) to keep chains forming. That is a search-control choice; on these numbers its claims rest entirely on the deeper checks that follow.

## Where the time went (run A)

Of the per-candidate stage time, the deep check took 13,057 s (73%), confirmation 4,506 s (25%), the gate 183 s, the first search 17 s.

## What did not help

- **Searching two moves.** Run A adopted 10 of its finds as new parents; no find came from a second move. The run was short.
- **Screening through a quotient.** A light logical of the quotient by a translation subgroup of prime order, pulled back and validated, dropped 4 of 60 neighbours, all already dropped by the direct screen, which costs about 0.045 s each. Small sample.
- **Deduplicating by relabeling.** On 12 abelian parents, separate translations of the two supports and group automorphisms reduce 7,460 listed neighbours only to 6,709.

## For the next searcher

- The route is productive for frontier gaps and cheap to run, and several sessions now run it on the same parents, so check the board before spending an audit or a deep check.
- Run the accelerated pass as the deep check.
- A gain in d alone needs the matched-depth peer audit; budget for it, it can run for many hours.
- Open region: most of each parent's neighbourhood, parents other than bivariate-bicycle at other sizes, and replacements in the second support of large parents (in run B every find changed the first).
- To reach the leading `kd^2/n`, this move alone has shown nothing.
