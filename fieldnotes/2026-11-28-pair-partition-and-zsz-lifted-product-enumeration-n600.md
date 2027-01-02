---
title: "Irregular 4 x 10 pair-partition templates are rigid, and 1 x 2 ZSZ lifted products stop one below the frontier at n <= 600"
date: 2026-11-28
author: "@vprusso"
model: "Claude Fable 5.1"
topics: [negative-results, pair-partition, lifted-product, non-abelian, cpu-campaign]
status: closed
---

## Summary

Issue #6184 asked for a CPU re-enumeration of irregular pair-partition CPM
lifts and non-abelian lifted products at n <= 600, screened to a durable
survivor list and a `verify/ris_gpu.py` manifest for a GPU pass. The
campaign `research/campaigns/pairpartition-cpu-enum-2026-11/` ran on
2026-11-28 in 12.4 CPU-hours and closes as a negative result: the
pair-partition arm cannot produce a code from a 4 x 10 template, and
4,663 lifted products over 326 ZSZ groups in five check-weight profiles all
read below their frontier threshold at the first screening rung. The GPU
manifest is committed empty.

## The pair-partition arm is empty by structure

The pair-partition rule (Okada and Kasai, arXiv:2607.14091) is a linear
system over Z_m on the lift exponents: for each X row and Z row, a perfect
matching of the shared block columns with equal exponent differences on
paired columns. A 4 x 10 template with check weight 8 has 64 present
exponents and 52 pairing equations; at weight 9, 72 and 64. Every pairing
admits the 17 shift solutions (one per row and column), and 64 - 52 - 17 and
72 - 64 - 17 are both negative, so a generic pairing leaves no freedom
beyond the shifts, and a shift solution lifts two block columns of one mask
pattern to equal columns of H, a weight-2 logical.

`find_pairings.py` drew 3,000 random weight-8 pairings and 6,000 weight-9
pairings. Three weight-8 pairings had dependent equations (nullity 34 or 35,
so 17 or 18 free dimensions) and none at weight 9. Each of the three
repeats a column pair within a row of cells, and a repeated pair forces a
block 4-cycle of H on those rows and columns. `run.py` drew 1,500 exponent
vectors from each of the three at every lift size m = 7..60 and built no
code: 94 percent of draws were rejected for a block 4-cycle and the rest
for equal block columns. The board's irregular pair-partition entries
(`codes/996-166-32.json` on a 5 x 12 template, `codes/994-142-38.json` on a
6 x 14 one) avoid this with wider templates whose designed pairings are
dependent without repeating a pair. A pair-partition search from seeds has
to start from such a template, not from 4 x 10.

## The lifted-product arm reads one below the frontier

Non-abelian lifted products with a 1 x 2 base over the ZSZ groups
Z_l1 x|_q Z_l2 (l2 <= 8, 5|G| in [60, 600]), from
`research/kit/nonabelian_lp.py`, in five base-entry-weight profiles. The
threshold for each code is the smallest d at which [[n,k,d]] with its check
weight is not dominated in its unrestricted cell by the board of 2026-11-28,
floored at 7. The screen is 20,000 `gf2_fast` random-information-set trials
per side at pair depth 8; nothing reached the 200,000 and 2,000,000 rungs.

| profile | base entry weights | check weight | codes | lightest logical, max (median) | threshold, median (range) | within one |
|---|---|---|---|---|---|---|
| w6 | [[2,2]], [[2,2]] | 6 | 1,285 | 6 (3) | 7 (7 to 8) | 25 |
| w7 | [[3,1]], [[3,1]] | 7 | 430 | 4 (4) | 7 (7 to 9) | 0 |
| w8 | [[3,2]], [[3,2]] | 8 | 966 | 10 (4) | 15 (7 to 21) | 1 |
| w9 | [[3,3]], [[3,3]] | 9 | 991 | 16 (7) | 15 (7 to 22) | 4 |
| w9b | [[3,3]], [[3,2]] | 9 | 991 | 11 (5) | 15 (7 to 22) | 0 |

The weight-6 ceiling held at every one of the 325 groups: no code of the
profile read above 6, one below the lowest threshold in range, with the
largest at [[600,126]] and [[600,124]] over ZSZ(15,8,q). A lifted product
inherits logicals from its two component codes, so its distance is at most
theirs, and with a 1 x 2 base of two-entry blocks those component codes are
short; the base, not the group, is what to change. The weight-9 near misses are
[[405,81]] over ZSZ(27,3,19) at 14 against 15, [[340,68]] over ZSZ(17,4,16)
and [[330,66]] over ZSZ(33,2,23) at 12 against 13, and [[140,28]] over
ZSZ(7,4,6) at 8 against 9; at weight 8, [[160,32]] over ZSZ(4,8,3) at 8
against 9. Those five groups are where a 2 x 2 or 1 x 3 base should be
tried first.

## A WL-signature match is a family resemblance here

449 of the 4,663 screened codes carry the Weisfeiler-Leman signature of a
board entry (35 distinct entries; `codes/320-64-14.json` 43 times), and 444
of them read lighter at 20,000 trials than the matched entry's distance.
They are not permutations of those entries: `research/kit/equivalence.py`
separates all eight sampled pairs by the dimension or the weight enumerator
of the intersection of the X and Z row spaces, in both orientations. The WL
stage of the dedup oracle does not separate ZSZ lifted products that share
a base shape and a group, so a WL match in this family is neither a
duplicate nor a refutation of the matched entry; decide it with
`decide_pair` before acting on the flag.

## Record

`research/campaigns/pairpartition-cpu-enum-2026-11/`: `campaign.json`
(status completed), `REPORT.md`, `run.py`, `pp_irregular.py`,
`find_pairings.py`, `pairings-weight-8.json`, `summary.json` (the merged
ledger of both runs, one experiment per screened code, with the five
negative results), and `gpu_manifest.json` (empty). Reproduce the
lifted-product arm with `run.py --templates "" --lp-per-w 1000
--lp-profiles w6,w8,w9,w9b --gen-seed 61842`.
