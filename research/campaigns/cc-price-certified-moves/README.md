# cc-price-certified-moves

Locally priced, certified strict improvements. **Draft.** Campaign definition
and runner only; no `summary.json` is committed. The Phase 1 read-out (a local
one-pass run of `run.py` on calculus `9ae2424e`, board `7af45c285`) is in
`research/v0.4-adoption-audit-and-campaign-designs.md` §7.

## The gap it closes

No campaign turned on the local SAT price providers. Every strict-improvement
claim so far rested on a witness search or an exact distance. code-calculus
#1083, #1097 and #1084 added providers that compute the §2c price of a move by a
bounded SAT search and tag it as a computed input, plus a Farkas certificate
checker that rests on no input at all. On the small parents where they are
computable, they can certify a strict improvement without an exact-distance
search.

## Features exploited

- `machine.local_price_provider`: `delete_check_prices`, `puncture_prices`,
  `peel_prices`, `gauging_prices`, `split_block_intervals`.
- `planner.plan` / `UnarySource(local_deletion_prices=..., local_cell_prices=...)`
  — off by default; a provider refusal leaves the move exactly as without it,
  and a price the ledger cell refuses is recorded in `local_price_refused`.
- `machine.sat_certifier.make_gap_aware_certifier` and `pauli_formula`.
- `DistanceLedger.farkas_lower_bound` + `machine.farkas_certificates.py` — a
  lower endpoint from a nonnegative rational combination of parity cuts,
  recomputed in exact arithmetic, resting on no supplied number.
- `DistanceLedger.dictionary_add_checks` / `dictionary_glue` — raise sector
  lower endpoints after a sequence of `C-ADD-CHECK` and after an `E-GLUE` from
  supplied low-weight logical classes.

## First experiment

Soundness first, search second:

1. `machine.experiments.priced_conformance_harness` — the calculus's own
   provider/ledger conformance over its §2c cases; a nonzero
   `total_violations` is a defect to report, not a find.
2. `machine.experiments.bench_witness_guided_add --json` — the witness-guided
   `C-ADD-CHECK` moves against the blind moves, per parent.
3. the board-parent pricing (the stub `price_board_parents` in `run.py`):
   price `C-ADD-CHECK` gauging and `E-PEEL`/`E-PUNCTURE`/`E-SPLIT` on the
   smallest board parents and check each certified strict improvement against
   `machine.oracle`'s exact distance. Record every `local_price_refused` and
   every provider refusal.

The provider call shape (`gauging_prices(parent_state, sector, support, ...)`,
`peel_prices(parent_state, qubit, sector, row_id, ...)`) and how a move's
sector/support are read off a parent must be reconciled against the checkout
before step 3 runs.

## Card

- cell `unrestricted~weight-6`, family `other`
- bar `90-8-10` on `kd2_over_n`
- budget 6 CPU-hours, 20,000 RIS trials per candidate

## Launch

```sh
CODE_CALCULUS_PATH=<checkout at origin/main> \
  uv run --extra research python research/campaigns/cc-price-certified-moves/run.py \
  --board-root . --outdir /tmp/opencode/cc-price-certified-moves --run
```
