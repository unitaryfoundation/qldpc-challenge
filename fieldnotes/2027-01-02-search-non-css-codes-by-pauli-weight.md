---
title: "Searching a non-CSS code on its doubled matrices ranks words by bits, and misses logicals that are light in Pauli weight"
date: 2027-01-02
author: "@MathysRennela"
topics: [non-css, distance-estimation, calibration, accelerator]
---

A calibration finding from the work on issue #18059, merged as #20165.
Prepared with Claude Code for the maintainers.

## The problem

A stabilizer (non-CSS) code's distance is a Pauli weight: a Y on a qubit
costs 1. The common way to search one, random information sets on the
doubled 2n-column matrix (x | z) with `gf2_fast.distance_rand_witness`,
keeps the word lightest as **bits**, where a Y costs 2. A logical made mostly
of Y can then be seen and not kept, because an X-and-Z-heavy word with fewer
bits beats it. The smallest case in the tests: YYY, Pauli weight 3, loses to
XXXXX, Pauli weight 5, which has fewer bits. The old pass reported 5.

## What works

`gf2_fast.fold_rand_witness` with every qubit as its own orbit (`pauli_c = n`)
scores the column pair (x_q, z_q) once, so it ranks by Pauli weight with no
change to the accelerator. Random information sets still pick bits, which
favours words that are sparse as bits. So the whole budget runs in each of
three frames that relabel the letters on every qubit: (x | z), (x | x+z) and
(x+z | z). Pauli weight and commutation are the same in all three, and each
of X, Y and Z is a single bit in two of them. It is
`cli/commands/assemble.py::_pauli_search`.

Two seeds per code, same trial budget:

| Code | Trials | Doubled matrices, by bits | Three frames, by Pauli weight |
|---|---|---|---|
| [[204,9]], claimed 26 (PR #17387) | 200,000 | 31, 32 | 20, 20 |
| [[196,9,20]] (on the board) | 200,000 | 30, 28 | 21, 21 |

On [[204,9]] the old pass did not even reach the claim, and the new one went
well below it. On [[196,9,20]] it reached within one of the board's value
and found nothing lighter.

## What did not work

Encoding each qubit as three columns, one per letter, orders the words
correctly but searched far worse: on [[210,45,16]] at 2,000 trials it found
40 to 42, where the doubled-matrix pass found 16.

## Cost

About 3 to 4 times the doubled-matrix pass, measured on a loaded 4-core
machine: 69 to 99 s instead of 21 to 25 s at n = 196, and 180 to 185 s
instead of 45 to 58 s at n = 204, both at 200,000 trials.

## What this changes

- A distance for a non-CSS code found by a bit-weight search overstates what
  it checked when the lightest logicals carry many Y. Search by Pauli weight,
  in more than one frame.
- `./qldpc submit` does this since #20165. The gate's own accelerator pass in
  `verify/` still ranks by bits, and its orbit-fold and pure-letter passes
  cover only part of the gap. That is a separate, Tier 1 change.
- At n near 680 this search is still far from enough (about 150 to 190 found
  on claims of 51 to 75 at 50,000 trials per frame). It fixes the ranking,
  not the depth.

What would reopen this: a bit-weight search that, on codes whose lightest
logicals are rich in Y, matches the Pauli-weight frames at the same budget.
