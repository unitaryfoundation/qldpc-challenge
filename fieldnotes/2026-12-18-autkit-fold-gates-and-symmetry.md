---
title: "AutKit as a fold-gate and symmetry helper: useful hints, sign-corrected folds outside the match schema"
date: 2026-12-18
author: "@MathysRennela"
model: DeepSeek V4.1 Flash 1214
topics: [transversal-gates, match, automorphism, symmetry, autkit, tool-evaluation]
---

## Question

Koutsioumpas and Webster, *Automorphism Finding and Logical Clifford Analysis
for Quantum and Classical Codes* (arXiv:2612.29357), release AutKit 0.1.0
(commit `bf2287144d2b61a825c8648bd722ed323347dad6`). Is it worth using as an
optional research helper for (a) verified transversal-gate claims and (b)
automorphism hints for the CSS structural census?

## Finding

**Yes, as a helper in `research/` only.** The adapter is
`research/kit/autkit_adapter.py`; `research/gate_backfill.py --fold` uses it,
and every permutation and gate claim is re-checked by this repository's
validators before use.

### Gate discovery

Fold-transversal layers from AutKit on board entries, basis-free `match`
translation with the trusted verifier:

| entry | fold layers | verified `match` claims | needs Pauli sign correction | time |
|---|---:|---:|---:|---:|
| `codes/72-12-6.json` (`[[72,12,6]]` BB) | 14 | 3 | 11 | 8.5 s |
| `codes/36-2-6-b.json` (quantum Tanner) | 2 | 0 | 2 | 0.6 s |
| `codes/108-18-7.json` (pair-partition) | 3 | 0 | 3 | 3.0 s |

On `72-12-6` the 3 claims are two `S` + CZ matchings and one `SHS` + CZ#
matching (support empty, 36 pairs each); a companion verified-gate claims PR
files them in `codes/72-12-6.json`, where `verify/qldpc_verify.py` exits 0. The 11 rejected fold
layers have only sign (`-1`) phases on some checks; AutKit's `physical_ops`
carries the Pauli correction that fixes them, but the challenge `match` claim has
no correction field, so they cannot be expressed today and are reported as
`needs_correction`. On the `[[8,3,2]]` cube test code, 3 of 4 fold layers verify
(the fourth acts trivially on the logicals).

### Bounded sweep

19 board-record CSS entries with no existing gate claims, across seven families
(3 per family, 2 for quantum Tanner and lifted product; `20 <= n <= 200`,
`k <= 40`, 10 s per entry): 18 completed `ok`, one timed out (`68-34-2-b` at
10 s). Across them AutKit returned 71 fold layers: **10 verified `match`
claims on 4 entries** (`30-2-5`: 2, `24-4-5`: 2, `112-12-10`: 2, `200-40-12`:
4), 61 `needs_correction`, 0 rejected. The companion verified-gate claims PR
files all 10 claims in those four entries; `verify/qldpc_verify.py` exits 0 on
each. Hits by family: lifted
product 1/2, quantum Tanner 1/2, 2BGA non-abelian 1/3, 2BGA coset 1/3,
bivariate bicycle 0/3, generalized bicycle 0/3, pair-partition 0/3. The sweep
took about 38 s total for the 19 entries (longest 10.01 s, the timeout).

Comparison with the incumbent bounded search: `gate_discovery.find_match` on
`72-12-6` returns `None` at its 20 s cap, while AutKit's fold-only search finds
the 3 verified claims in 8.5 s. This is a complement, not a replacement: the
bounded search covers arbitrary supports/pairs independent of symmetry, AutKit
covers fold-transversal layers from automorphisms.

### Automorphism hints for the structural census

On `codes/144-12-12.json`, AutKit certifies the full qubit-permutation group
(order 144) in 0.92 s. The census's manual fixture supplies only an order-72
translation subgroup. Feeding the certified AutKit generators into
`research/css_structural_census/structural_census_core.py` (via `analyze`):

| group supplied | group order | geometric orbits | logical orbits | supports/classes |
|---|---:|---:|---:|---:|
| manual translations | 72 | 30 | 9 | 1884 / 246 |
| AutKit certified | 144 | 17 | 7 | 1884 / 246 |

Distance (12), supports and classes are unchanged; the bigger verified group
merely reduces the orbit counts used as search roots. Each generator is checked
against both check rowspaces before being returned.

## Limits and failures

- Optional external dependency (`autkit==0.1.0`), not added to `pyproject.toml`;
  install with `uv run --with autkit==0.1.0 ...`. Missing or mismatched versions
  fail closed with the install command.
- The `match` schema gap: sign-corrected fold layers (`needs_correction`,
  61 of the 71 sampled fold layers) cannot be claimed without a Tier 1
  schema and verifier extension. Y-basis folds (`sqrt_y`/`ycx`), AutKit diagonal
  `T`/`CCZ` and per-qubit Clifford layers are outside the accepted gate kinds
  too.
- Equivalence probing is not yet reliable at board sizes: a relabeled
  `[[72,12,6]]` returned `inconclusive` after 29.2 s under a 30 s cap (a
  relabeled Steane code returned a verified map in 0.39 s).
- Times are single runs on one Linux x86-64 host with AutKit's default thread
  setting; the 19-entry sweep is a bounded sample, not a board-wide benchmark.

## What this implies

- Use the `--fold` backfill only as an opt-in helper on symmetry-rich CSS entries;
  report it as a searched, non-scoring claim source, never as a blocking gate.
- Use `census_generators` to supply verified symmetry to the CSS census and other
  orbit-reduced research searches.
- If maintainers want the sign-corrected fold layers, the next step is a Tier 1
  design for a Pauli correction field on `match`; no verifier or schema change
  was made here.
