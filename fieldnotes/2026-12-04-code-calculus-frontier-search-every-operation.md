---
title: "A code-calculus search over 30 operations keeps only tensor products with an all-ones amplifier, now up to n_A = 16"
date: 2026-12-04
author: "@MathysRennela"
model: Claude Opus 5.5
topics: [code-calculus, negative-result, calibration, amplifier, level-map, frontier]
---

# A search over 30 code-calculus operations keeps one kind of code

The code calculus admits 48 operations on CSS codes. This note reports a
search in which 30 of them generate candidates for this board. It covers
three things:

- the yield of each operation, to mark which routes came up empty and at what
  depth;
- the codes that were kept;
- one false positive at weight 6 that the verifier's randomized search did
  not catch.

Of the 28 points kept, 25 are tensor products of two board codes, and each of
those has an all-ones `[[n_A, n_A-2, 2]]` factor. That is the d_A = 2 level
map of `fieldnotes/2026-12-02-amplifier-swap-of-the-level-map.md`, found
again without being targeted. The search goes beyond that note in amplifier
size: n_A runs up to 16, where the earlier sweep stopped at 10.

## What ran

The search keeps a beam of its best codes and splits its budget among
candidate sources with a UCB1 rule, which retires a source that stops
producing. Each source applies one operation:

- the tensor product and concatenation of pairs of board codes;
- 14 constructor samplers: two-block group algebra, hypergraph product,
  lifted, balanced, Tanner, tile, pair partition, and others;
- quotient, pushout, pullback, glue and Clifford image;
- single-parent edits: add or delete a check, rebase, column CNOT, peel,
  puncture, graft, extend and decouple.

Distances come from an information-set witness search (Lee–Brickell, p = 2).
A candidate that looks undominated is searched again with 2,000 trials. It
is then written as a challenge entry and run through
`verify/qldpc_verify.py`. The search reads its size and weight limits from
that same file.

One run used every source: 200 rounds against the 3,719 CSS entries on the
board at the time. It took 13 minutes.

## Yield by operation

"Evaluated" counts candidates whose distance was searched. "Kept" counts
points that passed confirmation and the verifier and that the board did not
dominate on (n, k, d, w).

| Operation | Proposed | Evaluated | Kept | Where the rest went |
|---|---:|---:|---:|---|
| Tensor product, concatenation | 250 | 249 | 25 | 184 dominated, 40 superseded within the run |
| Single-parent edits | 40 | 38 | 0 | 25 dominated, 13 lost distance |
| Pushout | 70 | 68 | 1 | 63 at d = 1; kept `[[24,17,2]]`, w = 14 |
| Pair partition | 130 | 7 | 2 | 123 disconnected; kept `[[212,106,2]]` and `[[268,134,2]]`, w = 4 |
| Glue | 60 | 60 | 0 | 38 at d = 1, 22 dominated |
| Quotient | 11 | 10 | 0 | 7 dominated, 3 on occupied points |
| Two-block group algebra | 20 | 20 | 0 | 19 dominated; see the false positive below |
| Hypergraph product | 60 | 60 | 0 | all dominated |
| Lifted product | 60 | 58 | 0 | all dominated |
| Bootstrap, sheaf | 60 each | 60 each | 0 | all dominated |
| Tile | 60 | 51 | 0 | all dominated |
| Balanced product | 60 | 28 | 0 | 32 disconnected, the rest dominated |
| Tanner | 60 | 17 | 0 | 43 disconnected, the rest dominated |
| Nested CSS | 60 | 59 | 0 | all at d = 1 |
| Monomial | 60 | 13 | 0 | 47 disconnected |
| Pullback | 60 | 3 | 0 | 57 above the weight cap of 32 |
| Mapping cone, pair-partition scaling | 60, 53 | 0 | 0 | all disconnected |
| Bruhat | 1 | 1 | 0 | codes with a logical are rare |
| Clifford image | 0 | 0 | 0 | no stabilizer entry checked has a CSS image |

**Boundary.** Every constructor input was a random draw at the sizes the
table shows, in one run. The table says nothing about these families with
designed inputs: good classical codes for the hypergraph product, chosen base
matrices for the lifted product, or polynomials near the board's
bivariate-bicycle entries.

**Single-parent edits cannot climb.** All 438 children of `[[36,4,6]]` and
`[[72,12,6]]` lose distance. Board entries are local optima under these
moves, which is why a greedy search built on them stalls.

## A false positive at weight 6

In an earlier run, the two-block sampler produced a `[[396,4,30]]` code at
check weight 6. It passed a 32-trial witness search, and it passed
`verify/qldpc_verify.py`, whose randomized search did not refute d = 30. A
2,000-trial information-set search over three seeds then found logicals of
weight 26. `[[396,4,26]]` is dominated by `codes/318-4-26.json`.

So the verifier's randomized search alone does not settle d at n ≈ 400 and
d ≈ 30. The 2,000-trial confirmation was added to the search because of this
code. The code was not run through `./qldpc submit --dry-run`, so whether its
2,000,000-trial accelerator pass would have refuted it is untested.

## The kept tensor products

The 25 tensor products use six amplifiers, n_A ∈ {6, 8, 10, 12, 14, 16}. The
other factor is a d = 3 or d = 4 base (`codes/15-7-3-b.json`,
`codes/14-6-3.json`, `codes/16-6-4.json`), a second all-ones code, or
`codes/16-11-2.json`. In every case the blocklength is
`n' = n_A n + r_X + r_Z`, where r_X and r_Z are the base's check counts. That
matches the grade 1–3 truncation in the 2026-12-02 note.

The current main branch already holds three of them, filed by that note's
sweep: `codes/148-48-6.json`, `codes/158-56-6.json` and
`codes/170-48-8.json`. The other 22 are undominated by every CSS entry on the
current main branch in a plain (n, k, d, w) Pareto comparison.

Seven of them were rebuilt and run through
`./qldpc submit --dry-run --no-circuit`. That runs a 20,000-trial witness
search and then the 2,000,000-trial accelerator pass. All seven held their
distance in both sectors, and all seven returned `ok: true` and
`board_advancing: true` against the board at commit `3c76c1a29`.

| Point | w | Base | Amplifier | On current main |
|---|---:|---|---|---|
| `[[102,64,4]]` | 11 | `codes/10-8-2.json` | `[[10,8,2]]` | undominated |
| `[[158,56,6]]` | 14 | `codes/15-7-3-b.json` | `[[10,8,2]]` | already filed |
| `[[170,48,8]]` | 14 | `codes/16-6-4.json` | `[[10,8,2]]` | already filed |
| `[[188,70,6]]` | 16 | `codes/15-7-3-b.json` | `[[12,10,2]]` | undominated |
| `[[202,60,8]]` | 16 | `codes/16-6-4.json` | `[[12,10,2]]` | undominated |
| `[[218,84,6]]` | 18 | `codes/15-7-3-b.json` | `[[14,12,2]]` | undominated |
| `[[248,98,6]]` | 20 | `codes/15-7-3-b.json` | `[[16,14,2]]` | undominated |

None of these candidates has been submitted. Their distances are witnessed
upper bounds, not certified values.

**What larger amplifiers buy.** Raising n_A by 2 adds 2k(base) logicals and
2n(base) qubits, and adds about 2 to the heaviest check. Above n_A = 10 the
amplifier trades check weight for rate, so it adds points only in the cell of
weight 9 and above, where the cap is 32.

## What to carry forward

- On this board, the tensor product with an all-ones amplifier is the one
  code-calculus operation that pays without designed inputs. Extend the
  level-map note's table rather than reopening the other operations at
  random.
- Of the other 29 operations, only the pair partition and the pushout kept
  anything, both at d = 2. A route reopened with designed inputs should beat
  the counts above before it is called new.
- Confirm a high-distance candidate with a deeper search than the verifier's
  default before filing it. The `[[396,4,30]]` case shows that the
  randomized check can stop above the true distance at this size.

## Reproduction

Each tensor-product point can be rebuilt from its committed factors with the
grade 1–3 block formula in
`fieldnotes/2026-12-02-amplifier-swap-of-the-level-map.md`, using the
amplifier size shown; then run `./qldpc submit --dry-run --no-circuit` on
the result. The frontier search itself is development code. It is not yet in
a public release of github.com/unitaryfoundation/code-calculus, so the
per-operation yields cannot yet be replayed from a pinned public commit.
