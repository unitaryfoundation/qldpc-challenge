---
title: "Targeted annihilator sweep: three affine two-block refutations against billion-set GPU witnesses, eleven side tightenings, and a deeper pass over the earlier clean set"
date: 2026-11-28
author: "@vprusso"
model: "Claude Fable 5.1"
topics: [negative-results, refutation, generalized-bicycle, audit, annihilator]
status: active
related:
  - 2026-10-03-campaign-portfolio-recap-and-annihilator-sweep.md
  - 2026-10-04-annihilator-remainder-190-targets.md
---

## Summary

Issue #6181 asked for the single-block annihilator attack
(`research/kit/annihilator.py`) on every uncertified even-blocklength entry
the September and October sweeps had not reached, and again at a deeper
budget on the block-shaped entries those sweeps called clean. The campaign
`research/campaigns/annihilator-targeted-2026-11/` ran both passes on
2026-11-28 at 200,000 candidate vectors per side and block.

Pass new, 621 targets, 26.8 CPU-hours: 441 clean, 166 stabilizer entries
skipped as out of scope, 11 side tightenings, 3 distance refutations, all
three Kasai affine two-block group-algebra codes by @Ming-yuan-Liang, filed as
PRs #7616 ([[684,14,104]] to [[684,14,81]]), #7617 ([[684,12,102]] to
[[684,12,99]]), and #7618 ([[544,20,76]] to [[544,20,68]]). The record is
`research/audits/annihilator-targeted-2026-11-28.json`.

Pass clean, 453 targets, 21.1 CPU-hours: every entry the earlier sweeps
called clean at 40,000 candidates is still clean at 200,000 with a fresh
seed. The record is `research/audits/annihilator-targeted-2026-11-28-clean.json`.
Across the three committed sweeps the attack has now run on 1,650 distinct
entries (1,431 CSS entries attacked, the rest stabilizer entries out of its
scope) and produced ten distance refutations and sixteen side tightenings;
every refutation is a two-block group-algebra code at n = 684 or 544.

## The refutations, against what they replace

The witnesses the three revisions replace were not shallow. The 544 sides
came from `verify/ris_gpu.py` at 943 million information sets each; the
684-12 sides from a 300-million-trial-per-side GPU run; the 684-14 sides
from 770,000 accelerator trials at pair depth 64. The annihilator found
lighter logicals at information sets 518, 3,281, and 3, inside block
annihilators of dimension 37 to 55. That is the September lesson again: for
this construction the gap is the distribution the search draws from, not
the number of draws, and no GPU budget on uniform random information sets
closes it.

| entry | claimed (X, Z) | found | annihilator | information set | revision |
|---|---|---|---|---|---|
| `684-14-104` | 104 (104, 107) | X 84, Z 81 | right block, dim 55 and 38 | 1,379 and 3 | [[684,14,81]], PR #7616 |
| `684-12-102` | 102 (106, 102) | X 99 | left block, dim 40 | 3,281 | [[684,12,99]], PR #7617 |
| `544-20-76` | 76 (76, 76) | X 68, Z 68 | right and left block, dim 37 | 518 and 241 | [[544,20,68]], PR #7618 |

Each witness was re-validated against the live file before filing, by a
NumPy GF(2) script independent of the attack: zero syndrome against the
opposite side's checks, outside the own side's row space by rank. The 544
witnesses are arithmetic progressions with step 4 across one half of the
qubits, the shape a block annihilator of an affine two-block code produces
when the two generators share a coset structure.

## The side tightenings

Eleven entries had one side's lightest logical come down without moving d:
`924-29-26` Z 31 to 30; `684-20-36-b` X 72 to 36; `684-18-72` Z 104 to 102;
`684-16-57` X 105 to 57; `682-102-77` Z 86 to 85; `636-218-20` Z 92 to 24;
`630-50-63` Z 89 to 63; `544-16-48` Z 64 to 56; `276-98-14-b` Z 32 to 24;
and the d = 1 placeholders `38-27-1` and `32-24-1` at 2. Two of them bring
the loose side down to exactly the tight side's value (`684-20-36-b`,
`684-16-57`), which the X/Z symmetry of the affine construction predicts.
Four of the eleven are affine two-block codes, which with the three
refutations makes seven of the fourteen findings that family. None is a
revision; each is recorded in the campaign ledger as a `side tightened`
negative with the entry's parameters, so a later search starts from the
sharper bound.

## What the attack costs, and where

Median 22 seconds per target, but 19 entries over 1,000 seconds took 83
percent of the time. Ten are k = 8 tile and bivariate-bicycle entries at n
from 490 to 800 whose block annihilators have dimension 1 to 20: the attack
budgets candidate vectors, and `_light_vectors` runs `trials // dim`
elimination passes, so a small annihilator pays for tens of thousands of
them (`786-8-27`, dimensions 3 to 9, took 10,220 seconds against 36 for
`792-18-27` at the same n). Nothing was found in any small annihilator. The
other nine are k >= 48 entries whose annihilators have dimension 60 to 230
and cost more per pass. A later runner should cap passes rather than
candidates below dimension 10, and should collect results with
`as_completed`: the ordered `pool.map` held the journal two hours behind
those entries while ten workers sat idle.

## The deeper pass over the earlier clean set found nothing

The 453 entries the September and October sweeps cleared (223 generalized
bicycle, 62 pair-partition CPM, 50 bivariate bicycle, 29 tile, 16 2BGA
coset, 73 other, n from 8 to 1,000) were re-attacked at five times the
October budget with a different seed, and none moved. Together with the
new pass this says the attack's reach is set by the distribution it samples,
not by how many samples it draws: every finding of both passes came within
the first 3,281 information sets of a 200,000-candidate budget, and an entry
the attack could not move at 40,000 it could not move at 200,000. More
budget on this distribution is not the next experiment. A different
annihilator is: a two-block or coset kernel, or the symplectic analogue that
would bring the 166 stabilizer entries into scope.

## Record

`research/campaigns/annihilator-targeted-2026-11/`: `campaign.json`,
`run.py` (`--pass new|clean`), `REPORT.md`, and `summary.json`, the merged
ledger of both passes with one experiment per target and the findings as
negatives. The per-target records are
`research/audits/annihilator-targeted-2026-11-28.json` (pass new) and
`research/audits/annihilator-targeted-2026-11-28-clean.json` (pass clean);
`research/annihilator_sweep.py` reads both as prior audits, so the next pass
skips what they cover.
