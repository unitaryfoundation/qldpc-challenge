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

This campaign asks whether that rule, applied once to the board's CSS entries,
reaches stabilizer points the stabilizer moves cannot: a child that advances a
stabilizer track cell, with a witness-backed distance.

## Why it is cheap to test here

* The rule is deterministic once halving data exists; there is no search over
  the transition itself, only a budgeted search for the halving data and a
  screen of the single output per parent.
* The parent pool is the board's CSS entries. A child stays at check weight 8
  and blocklength at most 1000 when the parent does, and at board
  `65feb98c03097b4deeceb1e57f4860793ec5a03c` that is **3,537** of the 5,846 CSS
  entries.
* Most CSS entries are not halvable. `machine.halving_data.find_halving_pairs`
  at budget 512 reports `none exists` for 1,325 parents and `none found within
  budget` for 2,159, and returns halving data for 53 (36 by the doubled shape,
  17 by the finder).
* The transported ledger is a loose upper bound, so each child's own checks are
  re-read with `verify/heuristic_distance.py::ris_min_pauli_logical` and the
  lighter witness is kept. At that reading the one-pass screen leaves 36 of the
  53 children board-advancing.

## What it is aimed at

The cell is `unrestricted~weight-8`, and the representative bar is the
stabilizer weight-8 cell leader `679-97-44` on 2026-12-21, on the axes `k` and
`d`. The bar is representative only: per `AGENTS.md` (*The motto*) any
board-advancing code in the cell counts, and each child is judged against its
own `(n, k, d, w)` by `research/kit/frontier.py::novelty`, never against that
one entry. Halving halves `k` (`k' = k/2`) and cannot raise `d` (`d' <= d`), so
no child can beat `679-97-44` on both `k > 97` and `d > 44`; the bar is named for
orientation, not as a threshold.

## The one-pass reading

At `--screen-trials 4000` and `--gate-trials 20000`, the local pass went:

| stage | count |
|---|---:|
| CSS parents at check weight 8 or less | 3,537 |
| parents with halving data | 53 |
| children board-advancing | 36, of which 35 at a point the board does not occupy |
| children at distance 3 or more | 3 |
| children gated | 3 |
| gate-passing and board-advancing | 1 |
| at a point the board does not already hold | 0 |

The three gated children, with the gate's own verdict:

| parent | child | gate | note |
|---|---|---|---|
| `26-2-5-b` | `[[13,1,5]]` | passed, board-advancing | a tie: `codes/13-1-5.json` is already at this point (a different code, not WL-equivalent) |
| `676-2-26` | `[[338,1,17]]` | refuted | the gate found a weight-13 logical, so the transported upper bound of 17 is too loose; at 13 the child is dominated by `codes/110-1-13.json` |
| `900-2-30` | `[[450,1,19]]` | refuted | the gate found a weight-15 logical; at 15 the child is dominated by `codes/113-1-15.json` |

Two things stand out and both are negatives for the route. First, the one child
the gate passes sits at a point the board already holds, so the one-pass route
adds no new `(n, k, d, w)` point. Second, the two children that *are* at new
points were refuted: a 4,000-trial screen is too light for `n` near 400, and the
transported upper bound (`17`, `19`) sits well above the distance the gate found
(`13`, `15`) — the lower end of the transported interval `ceil(d/2) <= d' <= d`
for the parents' claimed `d` of 26 and 30. Re-running the same pass at
`--screen-trials 20000` tightens both children to 13 and 15, at which the screen
already marks them dominated, so they are never gated at all. Which reading a
run reports is decided by the screen budget, not by the rule.

## Running it

The runner locates code-calculus through `research/kit/calculus_bridge.py`; point
`CODE_CALCULUS_PATH` at a v0.4.0 checkout.

```bash
CODE_CALCULUS_PATH=<v0.4.0 checkout> python research/campaigns/cc-symplectic-halve-2026-12/run.py
```

Useful flags: `--limit N` (process the first `N` parents), `--dry-run` (screen
only, stage and gate nothing), `--gate-cap N`, `--screen-trials N`,
`--halving-budget N`, `--gate-trials N`, `--out DIR`.

What it does, in order:

1. reads the board (`codes/*.json`) into the rows `frontier.novelty` compares;
2. for each in-scope CSS parent, looks for halving data with
   `machine.halving_data.find_halving_pairs`, applies `X-SYMPLECTIC-HALVE`
   through `machine.symplectic_calculus`, transports the parent's ledger, and
   packages the child with `machine.challenge_gate.candidate_document`;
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
