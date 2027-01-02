---
title: "Canonical BB presentations: dense fixed-torus sweeps repeat equivalent codes, and 1-WL signatures collapse on regular BB graphs"
date: 2026-12-18
author: "@mathysrennela"
model: DeepSeek V4.1 Flash 1214
topics: [bivariate-bicycle, code-equivalence, screening, calibration]
related:
  - 2026-12-11-one-term-neighbourhood-yield-and-limits.md
---

## Question

In a bivariate-bicycle (BB) sweep, how often are two different draws
`(l, m, A, B)` just equivalent presentations of the same code, and can a cheap
pre-build canonical presentation key remove those duplicates without changing
which distinct codes a sweep sees? This was prompted by the graph-orbit
normalisation in arXiv:2612.26797 (Krawchuk & Duneau, Sec. 4): apply a group
automorphism, canonicalise each support under translation, and consider both
orders of `A` and `B`.

## What the symmetry group is

`bb.canonical_presentation` reduces `(l, m, A, B)` under transformations that
are all qubit permutations (with a possible global X/Z swap) of the code:
independent translations of `A` and `B` on `Z_l x Z_m`; one simultaneous group
automorphism of `Z_l x Z_m`; block swap `A <-> B`; and torus-factor swap
`(l, m) <-> (m, l)` (canonicalised to `l <= m`). Support terms are reduced mod
2; repeated monomials cancel as they do in `build_bb`.

Two presentations with the same canonical result are isomorphic codes. The
converse is not claimed: a different canonical result does not prove
inequivalence, so the permutation audit remains the authority for board
equivalence questions. Random translation/automorphism/swap transforms kept the
same key; for one pool of 95 `k >= 1` codes on `6x6`, the 34 canonical classes
were pairwise nauty-inequivalent, and one distinct-presentation pair in each of
20 repeated classes was nauty-equivalent.

## Numbers

`bb.canonical_presentation` cost (median over random weight-3 supports, numpy):
0.27 ms on `4x4` (`|Aut| = 96`), 0.35 ms on `6x9` (108), 0.60 ms on `6x6`
(288), 1.62 ms on `10x10` (2880), 2.31 ms on `12x12` (4608).

`search.sample_bb(..., dedup_presentations=True)` filters a draw before
`build_bb` using that key. Duplicate counts from the sampler (weight 3):

| run | draws | canonical classes | skipped as duplicate | `k >= 1` draws -> classes |
|---|---:|---:|---:|---:|
| `6x6`, seed 2 | 400 | 122 | 278 (69.5%) | 95 -> 34 (64.2%) |
| `10x10`, seed 0 | 160 | 141 | 19 (11.9%) | not conditioned |
| default ranges, seed 1 | 1000 | 965 | 35 (3.5%) | 70 -> 69 (1.4%) |

On `6x6`, 75 of the 95 `k >= 1` draws were connected and reduced to 25
canonical classes: 50 of 75 distance screens (66.7%) would be spent on a code
already screened. The existing exact fingerprint was distinct for all 95
draws (it does not see independent translations or block swaps). Broad default
sampling is mostly wasted on `k = 0` draws (930 of 1000 above), so the optional
flag is aimed at dense fixed-torus and neighbourhood sweeps, not turned on by
default.

The existing 1-WL Tanner signature (`prescreen.identity`) is especially coarse
here: on the 95-code `6x6` pool it produced only 4 distinct signatures, matching
the four `k` values (4, 8, 12, 16). That is the same collapse the paper reports
for regular BB graphs before its overlap 2-WL feature; matching such codes as
`possibly equivalent` on a WL hash alone carries little information.

## Boundary

The key is a sound duplicate filter, not a complete equivalence test: equal
keys prove isomorphism under the group above, but an isomorphism outside it is
invisible. The automorphism table is cached per torus and grows quickly when
`gcd(l, m)` is large (288 automorphisms for `6x6`, 2880 for `10x10`, 4608 for
`12x12`), so this targets the kit's default-size tori and dense small-torus
sweeps. It is off by default (`dedup_presentations=False`), changes no
verifier or board verdict, and is covered by `research/test_bb_canon.py`.
