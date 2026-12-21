# cc-symplectic-halve-2026-12: X-SYMPLECTIC-HALVE off the CSS board

**Draft, not run at campaign scale.** This directory holds the campaign
definition and its runner. No `summary.json` is committed: the screening numbers
below come from a local one-pass run of `run.py`, and `summary.json`,
`manifest.json` and `report.json` are left as local working artifacts.

## The question

code-calculus line `stdStab-1` adds two cross-sort rules to the CSS calculus,
`X-SYMPLECTIC-DOUBLE` (stabilizer to CSS) and `X-SYMPLECTIC-HALVE` (CSS to
stabilizer). Both are admitted by the maintainer decision of 2026-12-11 and
contract-proved in v0.4.0 (github.com/unitaryfoundation/code-calculus @
`c7be87fb03516dc11a74bfb16fe749ff2d6b607e`, its `spec/OPERATIONAL_SEMANTICS.md`
section 4.101.2). Halving is the direction that leaves the CSS board: along
halving data (an involution of the qubits that exchanges the two sector row
spaces) it maps a CSS state on `n` qubits to a stabilizer state on `n' = n/2`
with `k' = k/2` and `ceil(d/2) <= d' <= d`. The child's distance interval is
carried by `SymplecticLedger.halve`, which transports the parent's validated
Pauli witnesses into the child and revalidates them.

This campaign asks whether that rule, applied once to the board's CSS entries at
any check weight, reaches stabilizer points the stabilizer moves cannot: a child
that advances a stabilizer track cell, with a witness-backed distance.

## Why it is cheap to test here

* The rule is deterministic once halving data exists; there is no search over
  the transition itself, only a budgeted search for the halving data and a
  screen of the single output per parent.
* The parent pool is **every CSS entry on the board, at any check weight**. At
  board `65feb98c03097b4deeceb1e57f4860793ec5a03c` that is **5,846** entries —
  the whole CSS side, including the 2,309 entries above check weight 8 that a
  weight-8 cap would have excluded.
* Most CSS entries are not halvable. `machine.halving_data.find_halving_pairs`
  at budget 512 reports `none exists` for 1,952 parents and `none found within
  budget` for 3,799, and returns halving data for 95 (63 by the doubled shape,
  32 by the finder).
* The transported ledger is a loose upper bound, so each child's own checks are
  re-read with `verify/heuristic_distance.py::ris_min_pauli_logical` and the
  lighter witness is kept. At that reading the one-pass screen leaves 65 of the
  95 children board-advancing, 5 of them at distance 3 or more.

## What it is aimed at

The cell is `unrestricted~weight-any` — the whole stabilizer board, not one
weight class — and the representative bar is the stabilizer board's `kd^2/n`
leader `661-122-86` on 2026-12-21, on the axes `k` and `d`. The bar is
representative only: per `AGENTS.md` (*The motto*) any board-advancing code in
the cell counts, and each child is judged against its own `(n, k, d, w)` by
`research/kit/frontier.py::novelty`, never against that one entry. Halving halves
`k` (`k' = k/2`) and cannot raise `d` (`d' <= d`), so no child can beat
`661-122-86` on both `k > 122` and `d > 86`; the bar is named for orientation,
not as a threshold.

## The one-pass reading

At `--screen-trials 4000` and `--halving-budget 512`, the local pass went:

| stage | count |
|---|---:|
| CSS parents (any check weight) | 5,846 |
| parents with halving data | 95 (63 doubled shape, 32 finder) |
| children board-advancing | 65 |
| advancing at an `(n, k, d, w)` point the board does not occupy | 64 |
| children at distance 3 or more | 5 |
| children gated | 5 |
| gate-passing and board-advancing | 3 |

Most of the 64 "new" points are trivial, and the table says so honestly: 60 of
the 65 advancing children sit at distance 1 or 2, below the campaign's
`min_distance` of 3, so the runner never gates them. `frontier.novelty` calls a
child board-advancing whenever no board entry dominates it, and at their own
`(n, k, w)` none does; the label is a Pareto-frontier artifact of a very
low-distance code, not an advance worth pursuing. The five children that matter
are the ones at distance 3 or more:

| parent | child | gate | note |
|---|---|---|---|
| `26-2-5-b` | `[[13,1,5]]` | passed, board-advancing | a tie: `codes/13-1-5.json` is already at this point (a different code, not WL-equivalent) |
| `676-2-26` | `[[338,1,17]]` | refuted | the gate found a weight-15 logical, so the transported upper bound of 17 is too loose |
| `900-2-30` | `[[450,1,21]]` | refuted | the gate found a weight-17 logical, so the transported upper bound of 21 is too loose |
| `64-34-6` | `[[32,17,4]]` | passed, board-advancing | at a point the board does not hold; the gate labels it `advances the weight-9plus x unrestricted stabilizer board` |
| `512-336-6` | `[[256,168,3]]` | passed, board-advancing | at a point the board does not hold; the gate labels it `advances the weight-9plus x unrestricted stabilizer board` |

The widening is what moved the reachable set, and it moved it into a cell the
narrow pass could not touch. Capping the parent pool at check weight 8, as the
first draft of this campaign did, reached 53 children, 36 board-advancing and 3
at distance 3 or more; over the whole CSS board the same screen reaches 95
children, 65 board-advancing and 5 at distance 3 or more, and the two extra
children at distance 3 or more are the two the gate passes at new points — from
parents at check weight 16 and 32, both excluded by the cap. Both land in the
stabilizer `weight-9plus` cell, the sparsest on the board. The route is still
budget-limited: 3,799 of the 5,846 parents return `none found within budget`, so
the halving-data search, not the board, is where the remaining reach is.

## Running it

The runner locates code-calculus through `research/kit/calculus_bridge.py`; point
`CODE_CALCULUS_PATH` at a v0.4.0 checkout.

```bash
CODE_CALCULUS_PATH=<v0.4.0 checkout> python research/campaigns/cc-symplectic-halve-2026-12/run.py --workers 6
```

Useful flags: `--limit N` (process the first `N` parents), `--dry-run` (screen
only, stage and gate nothing), `--gate-cap N`, `--screen-trials N`,
`--halving-budget N`, `--workers N` (screening processes), `--gate-trials N`,
`--out DIR`.

What it does, in order:

1. reads the board (`codes/*.json`) into the rows `frontier.novelty` compares;
2. for each CSS parent, looks for halving data with
   `machine.halving_data.find_halving_pairs`, applies `X-SYMPLECTIC-HALVE`
   through `machine.symplectic_calculus`, transports the parent's ledger, and
   packages the child with `machine.challenge_gate.candidate_document`; the
   parents are screened across `--workers` processes, each returning a counted
   row for what it found (or why it found nothing);
3. re-reads the child's own checks with `verify/heuristic_distance.py
   ::ris_min_pauli_logical` and keeps the lighter witness, then screens the
   child against the board and counts the funnel;
4. stages every child at distance 3 or more that advances its cell under
   `research/candidates/<run>/` and runs
   `research/kit/coordination.py::gate_and_record` on it.

A parent with no halving data, a refused transport, or a pre-flight refusal is
recorded as a counted row, not a crash.

## Outputs

`summary.json`, `manifest.json` and `report.json` are written under `--out` (the
campaign directory by default) and are local working artifacts, not committed by
default. `report.json` carries the per-parent funnel, the staged paths, and for
each row whether the child is at a point the board already occupies
(`frontier.novelty`'s `ties`) and the gate's `dedup` block. A staged candidate is
a candidate for review, never a submission: a human decides whether to file it.

## What is not claimed

* Distances are witness-backed upper bounds (`upper_bound` tier): the lighter of
  the parent ledger's transported witness and a fresh RIS reading of the child.
  The campaign does not certify distance and does not establish that either
  reading is tight; the gate's own refutation is what checks it.
* A screened advance is not a find. Only the gate decides, and a gate verdict of
  `passed` certifies the code, not its place on the board. A child the gate
  labels `possibly equivalent (same WL signature)`, or one that ties an existing
  entry, is not a new point.
* Nothing here proves the halving rule sound; the rule's proof lives in the
  pinned code-calculus checkout and is cited, not reproduced.
