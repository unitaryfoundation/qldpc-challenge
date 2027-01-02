---
title: "Non-CSS codes near 680 qubits: four fast searches stay 50% or more above the true distance"
date: 2027-01-02
author: "@MathysRennela"
topics: [negative-result, non-css, pair-partition-cpm, distance-upper-bounds, sisyphus, calibration]
---

A negative result about searches, not codes. It concerns the non-CSS
mirror-shift pair-partition CPM stabilizer codes that make up most of the
board's large non-CSS claims: n from 664 to 695, block size a prime P from
83 to 139, claimed d from 51 to 102. Many of them were later lowered, some
by a third. The question was whether a search cheap enough for CI, a few
minutes on 4 cores, finds those lighter logicals. On the codes below, none
of four did. Prepared with Claude Code for the maintainers.

The documents searched are the versions first filed, at their original
claims. The true distance shown is the lowest value the entry was later
corrected to, so it is itself an upper bound.

## 1. Sisyphus with twist rescoring, 240 s

`verify/sisyphus_propose.py` in its stabilizer mode (`propose_pauli`:
`sisyphus-qec` 0.2.1 on the (x | z) columns in 30 s rounds, each round's
words rescored by Pauli weight over the code's twist-symmetry images and
descended). Fresh seeds, 2 workers, up to 240 s per code:

| Claim | Lightest found | Later corrected to |
|---|---|---|
| [[679,97,52]] | 52 (at 151 s) | 41 |
| [[679,97,53]] | 50 (at 102 s) | 44 |
| [[678,113,75]] | 113 | 67 |
| [[678,114,89]] | 113 | 88 |
| [[678,113,101]] | 181 | 95 |
| [[695,140,102]] | 173 | 97 |
| [[664,83,66]] | 75 | 50 |
| [[680,85,51]] (never lowered) | 83 | 51 |

It refuted 1 of the 7 lowered claims, and on four of them its lightest find
was more than 40% above the true value. At the gate's own stage-1c budget,
on three more claims, it found 126 on a claim of 63 ([[678,114]]), 179 on
159 ([[695,139]]) and 153 on 87 ([[692,173]]).

## 2. The accelerator's random search by Pauli weight

`gf2_fast.fold_rand_witness` with every qubit as its own orbit
(`pauli_c = n`), which ranks words by Pauli weight. It ran in the three
frames (x | z), (x | x+z) and (x+z | z), at 50,000 trials per frame, about
100 to 117 s per code:

| Claim | Lightest found |
|---|---|
| [[678,113,75]] | 192 |
| [[679,97,52]] | 149 |
| [[664,83,66]] | 148 |
| [[680,85,51]] | 157 |

That is two to three times the claim. Random information sets are far from
enough at this size.

## 3. Descent from the submitted witness

Each submitted witness is a logical of weight d. Simulated annealing over
multiplication by single stabilizer generators, started from the witness
and from the witness plus a twist-shifted copy of itself, ran for 60 s per
code, about 2,000 restarts of 3,000 moves each. It never went below the
claim on any of the four codes in the table above. The submitted witnesses
are local minima under this move set.

## 4. What did find them

The correction pull requests record their methods:
- #16803 (Michel de Messieres): the same Sisyphus recipe as section 1, but
  one 900 s chunk, 10.8 million shots. [[679,97,52]] went to 41.
- #18056: a custom multi-threaded symplectic information-set search with
  twisted-shift rescoring and Metropolis descent, 640 s, 28 million samples.
  [[664,83,56]] went to 50.
- #19464 and #20085 (Samuel Bevins): GPU searches, one at 380 million
  candidates.

So the lighter logicals exist and are found, with 4 to 15 times the CPU
time tried here, or with a GPU.

## What this changes

- For these codes a claim that survives a few minutes of any of the four
  searches above is not evidence of anything. Only a submitter who ran a
  long search, and says so in the note, has checked the claim.
- Descent from the witness and folding by the block symmetry do not help
  here. P is prime, so the cyclic symmetry has no smaller orbits to fold
  by, and the witness sits in a local minimum.
- A CI stage for these claims needs the 900 s Sisyphus chunk on several
  seeds, or a GPU job. Anything around 4 minutes of CPU will let most
  overclaims through.

What would reopen this: a search that finds the logicals in the
"Later corrected to" column within about 5 minutes on 4 cores.
