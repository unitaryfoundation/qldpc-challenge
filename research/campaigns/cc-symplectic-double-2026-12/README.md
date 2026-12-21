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
section 4.101.2). Doubling maps a stabilizer
state `T` on `n` qubits to a CSS state on `2n` with `n' = 2n`, `k' = 2k`, and
`d <= d' <= 2d`; the child's distance interval is carried by
`SymplecticLedger.double`, which converts each validated parent Pauli witness
and revalidates it in the child.

This campaign asks whether that rule, applied once to the board's stabilizer
entries, reaches CSS points the CSS-only moves cannot: a child that advances a
CSS track cell, with a witness-backed distance.

## Why it is cheap to test here

* The rule is deterministic and proved; there is no search over the transition
  itself, only a screen of its single output per parent.
* The parent pool is the board's stabilizer entries. A child stays at check
  weight 8 and blocklength at most 1000 exactly when `2w <= 8` and `2n <= 1000`
  on the parent. At board `65feb98c03097b4deeceb1e57f4860793ec5a03c` that leaves
  **26** parents of the 1,325 stabilizer entries.
* The transported ledger is a loose upper bound, so each child's own checks are
  re-read with `verify/heuristic_distance.py::ris_min_logical` and the lighter
  per-side witness is kept. At that reading the one-pass screen leaves **7** of
  the 26 children board-advancing, all at distance 3 or more and none at an
  `(n, k, d, w)` point the board does not already hold (see *The one-pass
  reading*). The runner re-derives this; the number is feasibility evidence, not
  a result.

## What it is aimed at

The cell is `unrestricted~weight-8`, and the representative bar is the CSS
weight-8 cell leader `996-166-38` on 2026-12-21, on the axes `k` and `d`. The
bar is representative only: per `AGENTS.md` (*The motto*) any board-advancing
code in the cell counts, and each child is judged against its own `(n, k, d, w)`
by `research/kit/frontier.py::novelty`, never against that one entry.

## The one-pass reading

At `--screen-trials 4000` and `--gate-trials 20000`, the local pass left 7
children board-advancing, all at distance 3 or more, and the gate passed all 7.
None of the 7 is at an `(n, k, d, w)` point the board does not already hold:

| parent | child | gate | note |
|---|---|---|---|
| `64-2-8-s` | `[[128,4,8]]` | passed | ties `codes/128-4-8.json`; the gate labels it `possibly equivalent (same WL signature)` |
| `72-4-6-s` | `[[144,8,6]]` | passed | ties `codes/144-8-6.json`; `possibly equivalent (same WL signature)` |
| `144-8-6-s` | `[[288,16,6]]` | passed | ties `codes/288-16-6.json`; `possibly equivalent (same WL signature)` |
| `36-2-6-s` | `[[72,4,6]]` | passed | ties `codes/72-4-6.json`; `possibly equivalent (same WL signature)` |
| `113-1-15` | `[[226,2,15]]` | passed | ties `codes/226-2-15.json` (a different code, not WL-equivalent) |
| `25-1-7` | `[[50,2,7]]` | passed | ties `codes/50-2-7.json` (a different code, not WL-equivalent) |
| `5-1-3-c` | `[[10,2,3]]` | passed | ties `codes/10-2-3-b.json` and `codes/10-2-3-c.json` (different codes, not WL-equivalent) |

The one-pass route reaches no new point, and the reason is structural: the
in-scope stabilizer entries include the halving images of CSS board entries, so
doubling them returns to the CSS board, and the board's CSS side already holds
those points. The campaign's value is the definition and the runner; a pass over
a parent pool that excludes the stabilizer entries already on the CSS board
through `X-SYMPLECTIC-HALVE` is where a new point would come from. The runner
records each child's `frontier.novelty` `ties` and the gate's `dedup` block, so
board-advancing and at-a-new-point are never confused.

## Running it

The runner locates code-calculus through `research/kit/calculus_bridge.py`; point
`CODE_CALCULUS_PATH` at a v0.4.0 checkout.

```bash
CODE_CALCULUS_PATH=<v0.4.0 checkout> python research/campaigns/cc-symplectic-double-2026-12/run.py
```

Useful flags: `--limit N` (process the first `N` parents), `--dry-run` (screen
only, stage and gate nothing), `--gate-cap N`, `--screen-trials N`,
`--gate-trials N`, `--out DIR`.

What it does, in order:

1. reads the board (`codes/*.json`) into the rows `frontier.novelty` compares;
2. for each in-scope stabilizer parent, applies `X-SYMPLECTIC-DOUBLE` through
   `machine.symplectic_calculus`, transports the parent's ledger, and packages
   the child with `machine.challenge_gate.candidate_document`;
3. re-reads the child's own checks with `verify/heuristic_distance.py
   ::ris_min_logical` on each side and keeps the lighter per-side upper bound,
   then screens the child against the board and counts the funnel;
4. stages every child at distance 3 or more that advances its cell under
   `research/candidates/<run>/` and runs
   `research/kit/coordination.py::gate_and_record` on it.

A pre-flight refusal (`stabilizer_code_is_not_locally_css`, a direct sum, a
dependent display) is recorded as a refusal, not a crash.

## Outputs

`summary.json`, `manifest.json` and `report.json` are written under `--out`
(the campaign directory by default) and are local working artifacts, not
committed by default. `report.json` carries the per-parent funnel and the
staged paths. A staged candidate is a candidate for review, never a submission:
a human decides whether to file it.

## What is not claimed

* Distances are witness-backed upper bounds (`upper_bound` tier): the lighter of
  the parent ledger's transported witness and a fresh RIS reading of the child,
  per side. The campaign does not certify distance and does not establish that
  either reading is tight; the gate's own refutation is what checks it.
* A screened advance is not a find. Only the gate decides, and a gate verdict
  of `passed` certifies the code, not its place on the board. A child the gate
  labels `possibly equivalent (same WL signature)`, or one that ties an existing
  entry, is not a new point.
* Nothing here proves the doubling rule sound; the rule's proof lives in the
  pinned code-calculus checkout and is cited, not reproduced.
