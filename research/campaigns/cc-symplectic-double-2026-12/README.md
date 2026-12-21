# cc-symplectic-double-2026-12: X-SYMPLECTIC-DOUBLE off the stabilizer board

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
section 4.101.2). Doubling is the direction that leaves the stabilizer board: it
maps a stabilizer state `T` on `n` qubits to a CSS state on `n' = 2n` with
`k' = 2k` and `d <= d' <= 2d`. The child's distance interval is carried by
`SymplecticLedger.double`, which converts each validated parent Pauli witness
and revalidates it in the child.

This campaign asks whether that rule, applied once to the board's stabilizer
entries, reaches CSS points the CSS-only moves cannot: a child that advances a
CSS track cell, with a witness-backed distance.

## Why it is cheap to test here

* The rule is deterministic and proved; there is no search over the transition
  itself, only a screen of its single output per parent.
* The parent pool is **every stabilizer entry whose doubled child stays inside
  the verifier's blocklength contract** — `n' = 2n <= 1000` and check weight
  `w' = 2w <= 32`, with `n' <= 700` unless `w' <= 8`, and distance at most 40
  above `n' = 700`. At board `65feb98c03097b4deeceb1e57f4860793ec5a03c` that is
  **1,037** of the 1,325 stabilizer entries.
* The transported ledger is a loose upper bound, so each child's own checks are
  re-read with `verify/heuristic_distance.py::ris_min_logical` on each side and
  the lighter per-side witness is kept. At that reading the one-pass screen
  leaves **345** of the 1,037 children board-advancing, **258** of them at an
  `(n, k, d, w)` point the board does not hold, and all 345 at distance 3 or
  more (see *The one-pass reading*). The runner re-derives this; the number is
  feasibility evidence, not a result.

## What it is aimed at

The cell is `unrestricted~weight-any` — the whole CSS board, not one weight
class — and the representative bar is the CSS board's `kd^2/n` leader
`674-170-71` on 2026-12-21, on the axes `k` and `d`. The bar is representative
only: per `AGENTS.md` (*The motto*) any board-advancing code in the cell counts,
and each child is judged against its own `(n, k, d, w)` by
`research/kit/frontier.py::novelty`, never against that one entry. Doubling
doubles `n` and `k` (`n' = 2n`, `k' = 2k`) and cannot lower `d` (`d' >= d`), so
`k' d'^2 / n' = k d'^2 / n >= k d^2 / n`: a doubled child cannot fall below its
parent on `kd^2/n`, and the bar is named for orientation, not as a threshold.

## The one-pass reading

At `--screen-trials 4000`, the local pass went:

| stage | count |
|---|---:|
| stabilizer parents (doubled child inside the contract) | 1,037 |
| children | 1,037 |
| children board-advancing | 345 |
| advancing at an `(n, k, d, w)` point the board does not occupy | 258 |
| advancing at distance 3 or more (the gate pool) | 345 |
| children gated in the local run (`--gate-cap 20`, by `kd^2/n`) | 20 |
| gate-passing and board-advancing | 14 |

The runner gates every advancing child at distance 3 or more by default; the
local run capped that at the first 20 by `kd^2/n` to keep the pass inside a
sitting. Of those 20, 14 passed and 6 were refuted — the gate found a lighter
logical than the transported claim in each, which is what the 4,000-trial screen
is for. The 14 that passed:

| parent | child | gate note |
|---|---|---|
| `186-62-18` | `[[372,124,25]]` | passed; the gate finds no recorded depth for the claim beside dominated peers |
| `215-86-17` | `[[430,172,21]]` | passed; advances the weight-9plus unrestricted board |
| `220-47-21` | `[[440,94,28]]` | passed; advances `[[440,94,24]]` on `d` only, the suspect axis |
| `260-55-20` | `[[520,110,32]]` | passed; advances the weight-9plus unrestricted board |
| `264-132-16` | `[[528,264,18]]` | passed; advances the weight-9plus unrestricted board |
| `266-115-18` | `[[532,230,24]]` | passed; advances the weight-9plus unrestricted board |
| `270-93-19` | `[[540,186,22]]` | passed; advances the weight-9plus unrestricted board |
| `276-93-22` | `[[552,186,30]]` | passed; advances the weight-9plus unrestricted board |
| `287-126-16` | `[[574,252,20]]` | passed; advances `[[574,252,18]]` on `d` only, the suspect axis |
| `301-130-19` | `[[602,260,24]]` | passed; advances the weight-9plus unrestricted board |
| `312-107-21` | `[[624,214,24]]` | passed; advances the weight-9plus unrestricted board |
| `330-68-21` | `[[660,136,29]]` | passed; advances the weight-9plus unrestricted board |
| `336-147-18` | `[[672,294,20]]` | passed; advances the weight-9plus unrestricted board |
| `337-43-70` | `[[674,86,94]]` | passed; the gate finds no recorded depth for the claim beside dominated peers |

The six refuted (`165-33-20`, `180-36-21`, `190-40-17`, `230-48-18`,
`250-51-20`, `336-168-17`) each had a lighter logical than the transported
claim: e.g. `[[330,66,28]]` carried a weight-21 logical and `[[380,80,31]]` a
weight-24 one. The transported interval is often loose, and the gate is the only
thing that checks it.

The widening is what moved the reachable set. Capping the parent pool at
`2w <= 8` and `2n <= 1000`, as the first draft of this campaign did, left 26
parents, 7 board-advancing, and none at a point the board does not already hold;
over the whole admissible pool the same screen reaches 1,037 children, 345
board-advancing and 258 at new points. The route still returns to the CSS board:
the in-scope stabilizer entries include the halving images of CSS board entries,
so doubling them lands on points the CSS side already holds, and the 258 new
points are the residue where it does not. A pass over a parent pool that
excludes the stabilizer entries already reachable from the CSS board through
`X-SYMPLECTIC-HALVE` is where the remaining reach is. The runner records each
child's `frontier.novelty` `ties` and the gate's `dedup` block, so
board-advancing and at-a-new-point are never confused.

## Running it

The runner locates code-calculus through `research/kit/calculus_bridge.py`; point
`CODE_CALCULUS_PATH` at a v0.4.0 checkout.

```bash
CODE_CALCULUS_PATH=<v0.4.0 checkout> python research/campaigns/cc-symplectic-double-2026-12/run.py --workers 6
```

Useful flags: `--limit N` (process the first `N` parents), `--dry-run` (screen
only, stage and gate nothing), `--gate-cap N`, `--screen-trials N`,
`--workers N` (screening processes), `--gate-trials N`, `--out DIR`.

What it does, in order:

1. reads the board (`codes/*.json`) into the rows `frontier.novelty` compares;
2. for each in-scope stabilizer parent, applies `X-SYMPLECTIC-DOUBLE` through
   `machine.symplectic_calculus`, transports the parent's ledger, and packages
   the child with `machine.challenge_gate.candidate_document`; the parents are
   screened across `--workers` processes, each returning a counted row for what
   it found (or why it found nothing);
3. re-reads the child's own checks with `verify/heuristic_distance.py
   ::ris_min_logical` on each side and keeps the lighter per-side upper bound,
   then screens the child against the board and counts the funnel;
4. stages every child at distance 3 or more that advances its cell under
   `research/candidates/<run>/` and runs
   `research/kit/coordination.py::gate_and_record` on it.

A doubled child outside the blocklength cap, or a pre-flight refusal
(`stabilizer_code_is_not_locally_css`, a direct sum, a dependent display), is
recorded as a counted row, not a crash.

## Outputs

`summary.json`, `manifest.json` and `report.json` are written under `--out`
(the campaign directory by default) and are local working artifacts, not
committed by default. `report.json` carries the per-parent funnel, the staged
paths, and for each row whether the child is at a point the board already
occupies (`frontier.novelty`'s `ties`) and the gate's `dedup` block. A staged
candidate is a candidate for review, never a submission: a human decides whether
to file it.

## What is not claimed

* Distances are witness-backed upper bounds (`upper_bound` tier): the lighter of
  the parent ledger's transported witness and a fresh RIS reading of the child,
  per side. The campaign does not certify distance and does not establish that
  either reading is tight; the gate's own refutation is what checks it.
* A screened advance is not a find. Only the gate decides, and a gate verdict of
  `passed` certifies the code, not its place on the board. A child the gate
  labels `possibly equivalent (same WL signature)`, or one that ties an existing
  entry, is not a new point.
* Nothing here proves the doubling rule sound; the rule's proof lives in the
  pinned code-calculus checkout and is cited, not reproduced.
