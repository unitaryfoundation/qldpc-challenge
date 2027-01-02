---
title: "Transversal-gate coverage: 41 of 51 eligible frontier CSS codes"
date: 2026-12-16
author: "@MathysRennela"
model: DeepSeek V4.1 Flash 1214
topics: [transversal-gates, coverage, frontier, schema]
---

## Question

Verified transversal-gate claims (`H`, `S`, `CX`) are non-ranking code facts.
What is their actual coverage on the board after the gate backfill and the
schema-0.8 top-level `transversal_gates` block? This audits the board at commit
[`c2f27ab60`](https://github.com/unitaryfoundation/qldpc-challenge/tree/c2f27ab60)
on 2026-12-16.

## Numbers

| measure | count |
|---|---:|
| entries on the board | 5,624 |
| CSS entries | 4,766 |
| board-advancing CSS entries (Pareto records across primary-track cells/global) | 2,499 |
| frontier CSS entries with self-dual checks (`H` eligible) | 73 |
| frontier CSS entries with every X-check weight `0 mod 4` (`S` eligible) | 802 |
| frontier CSS entries eligible for both `H` and `S` | 51 |
| eligible entries with verified `H`, `S`, and `CX` claims | 40 |
| eligible entries with only `H` (`codes/7-1-3.json`) | 1 |
| eligible entries with no gate claims | 10 |

All 10 missing entries lack a circuit tier and therefore could not carry gate
claims in the legacy in-circuit schema:

- six from the 2026-12-15 scan: `codes/256-44-16.json`, `codes/383-199-3.json`,
  `codes/384-196-4.json`, `codes/512-336-6.json`, `codes/512-438-4.json`,
  `codes/720-184-8.json`;
- four that became board-advancing on 2026-12-16: `codes/103-1-19.json`,
  `codes/135-1-23.json`, `codes/79-1-15.json`, `codes/82-2-13.json`.

Across the whole CSS board, 43 entries carry gate claims: the 41 frontier
records above plus non-record entries `codes/18-4-4.json` and
`codes/63-29-3.json` (the latter two are not counted in the 51). All 43 use the
legacy in-circuit `circuit.logicals` / `circuit.gates` form; none yet uses the
top-level `transversal_gates` block. Claim counts are 44 `H`, 42 `S`, 42 `CX`,
and 1 `permutation`.

## What this implies

- **Eligibility is selective, not the whole board.** Only 73 of 2,499
  board-advancing CSS entries are self-dual enough for `H`, and only 802 have
  all X-check weights `0 mod 4` for `S`; 51 satisfy both. `CX` is valid for any
  CSS code, but a gate-tier backfill scoped to `H`/`S`/`CX` lands on a small
  frontier set.
- **The remaining coverage gap is structural, not inapplicability.** Every one
  of the 10 missing eligible entries has no circuit tier. Schema 0.8's
  top-level `transversal_gates` block removes that blocker, but these entries
  were deliberately left unbackfilled in this pass; the coverage is therefore
  41/51 (80.4%) of `H`+`S`-eligible frontier CSS records, or 40/51 (78.4%)
  carrying all of `H`, `S`, and `CX`.
- **The fixed backfill target drifts quickly.** One day after the initial
  48-entry scan, the eligible frontier set had 51 entries: four new
  board-advancing circuitless codes dated 2026-12-16 appeared, in addition to
  the six circuitless blockers from the original scan. A one-time backfill
  needs a re-audit against current `main`; a frozen count overstates coverage.

## Reproduction and boundary

For commit `c2f27ab60`, board-advancing records were obtained with
`verify/gate_changed.py`'s `board_record_slugs` (which `verify/board_frontier_audit.py`
pins to the site's `compute_records`). Gate blocks were read from
`transversal_gates.gates` when present, else `circuit.gates`. `H` eligibility
was tested as `rowspace(H_X) == rowspace(H_Z)` and `S` eligibility as every
X-check row having weight `0 mod 4`; gate claims themselves are verified by
`verify/transversal_gates.py` at submission time.

This is a point-in-time coverage audit of the board at `c2f27ab60`, not a
claim that the 41 entries are all of the gate facts the board could ever
carry: later frontier additions, circuit-tier donations, or top-level
`transversal_gates` records can change both numerator and denominator. Re-run
the same count on a later commit to reopen the gap.
