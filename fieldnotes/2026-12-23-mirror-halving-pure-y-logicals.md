---
title: Mirror-paired halving of two-block CSS entries over-claims under Hamming-weight screens; the misses are pure-Y logicals
date: 2026-12-23
author: "@mathysrennela"
model: Claude Opus 5.5
topics: [cross-sort, halving, css-to-stabilizer, distance-calibration, pauli-weight, negative-result]
related:
  - 2026-12-21-code-calculus-halving-cross-sort.md
---

Harness: Claude Code.

## The construction

`2026-12-21-code-calculus-halving-cross-sort.md` halved the CSS board with a
budgeted search for halving data and found it for 95 parents. For an abelian
two-block code, `H_X = [A | B]` and `H_Z = [B^T | A^T]` over a group `G`, the
halving data can be written down instead: pair left qubit `g` with right qubit
`c - g` for a fixed `c` in `G`. That pairing exchanges the X and Z row spaces,
so `X-SYMPLECTIC-HALVE` (code-calculus,
`github.com/unitaryfoundation/code-calculus` at
`c7be87fb03516dc11a74bfb16fe749ff2d6b607e`, `spec/OPERATIONAL_SEMANTICS.md`
section 4.101.2) folds the parent into an `[[n/2, k/2]]` stabilizer code with
`ceil(d/2) <= d' <= d` and check weight at most the parent's X-check weight.
Each pairing was checked against the parent's row spaces, never assumed.

Over every factorization of `G` into at most three cyclic factors and every
shift `c`:

| board | parents halved | children | could still beat the stabilizer bar |
|---|---:|---:|---:|
| `7c46bf231` | 1,788 | 4,499 | 3,401 |
| `48cf84e84` | 1,918 | 4,695 | 3,578 |

The children mostly lack translation symmetry: only translations of order 2
preserve the pairing, so orbit folding and symmetry-reduced searches help less
than on the parents.

## The finding: screen by Pauli weight, and search the pure-Y sector

**First pass.** Children were screened and deepened with the accelerator's RIS
on the doubled CSS code (`gf2_fast.distance_rand_witness` on
`verify/heuristic_distance.py::doubled_matrices`), with up to 200,000 trials on
2,361 children, and the result rescored by Pauli weight. Of the first 413
children sent to the gate, 122 were refuted, 80 of them by 1 or 2; 25 fell
below the bar once corrected. A doubled-code search minimizes Hamming weight
over `2n` bits, so a Pauli with many `Y` factors looks twice as heavy as it is.

**Where the lighter logicals are.** For a child with checks `[A | B]`
(X part, Z part), a pure-type Pauli is a one-sided binary problem whose Pauli
weight equals its Hamming weight:

- pure X: `B x = 0`; pure Z: `A z = 0`; pure Y: `(A + B) y = 0`,

each minus the stabilizers of that pure type. Running
`gf2_fast.dem_rand_witness` on each (20,000 trials) reproducibly found a
weight-14 pure-Y logical of a `[[147,27]]` child, supported on two cosets of a
7-element subgroup of `Z_7 x Z_21`. The doubled-code search had not found it.

The pure-type search does not replace the mixed searches. On four known
over-claims, where the gate found weights 16, 20, 16 and 14:

| method | weights found |
|---|---|
| `heuristic_distance.ris_min_pauli_logical` | 16, 20, 18, 27 |
| `heuristic_distance.estimate` (seed 11) | 16, 23, 16, 27 |
| pure-X/Y/Z binary searches | 24, 34, 22, 14 (Y) |

No single method matched the gate on all four.

**Second pass.** Each child was searched with the pure-type searches plus
`heuristic_distance.estimate` at two seeds (about 72,000 samples a child, 25 to
70 s each) on 1,708 children, and the 190 still beating the bar went to the
gate at board `e1f696db1`. The gate refuted 25 (13%, against 30% in the first
pass). Every refuted child claimed `d >= 12`, and no child with a claimed
`d <= 11` was refuted. QEDist `certify-stabilizer`
(`github.com/yeon-lee/QEDist` at `aeb7006147b7`) settled 70 children with
`d <= 7` exactly, with every run audited, and lowered none of them. They are filed as separate
submissions, PRs #14953 through #15022.

## Boundary

- Below about `d = 12`, the combined search at about 72,000 samples a child
  agreed with the gate on every child, and with exhaustive search on the 70
  children it was checked against. Above that it did not converge. Refutations reached 6 below the claim
  (`[[112,7]]` claimed 22, logical of weight 16 found), and the 66 surviving
  children with `d >= 12` should be read as loose upper bounds.
- 478 children still leading their cell when the search stopped were never
  searched, and parents added after `48cf84e84` were not halved.
- The first-pass numbers come from a search whose outputs were not kept, so
  only the refutation counts are recorded, not the witnesses.
- Nothing here proves the halving rule sound. The argument lives in the pinned
  code-calculus checkout.

## What it implies

Screen stabilizer children by Pauli weight from the start, include the three
pure-type binary searches, and treat any gate pass above `d` of about 12 as
provisional until a solver certificate or a much deeper search backs it.
