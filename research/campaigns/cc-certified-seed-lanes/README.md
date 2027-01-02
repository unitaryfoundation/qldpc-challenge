# cc-certified-seed-lanes

Certificate-seeded, lower-bound-routed lanes. **Draft.** Campaign definition and
runner only; no `summary.json` is committed. The Phase 1 read-out (a local
one-pass run of `run.py` on calculus `9ae2424e`, board `7af45c285`) is in
`research/v0.4-adoption-audit-and-campaign-designs.md` §7.

## The gap it closes

No campaign used the board's own `certs/<slug>.json` lower bounds, and none
turned on lower-bound routing or a staged confirmation. Every find was
re-measured at the flat confirm depth, and no candidate carried a lower
endpoint, so the search could not tell a candidate whose verdict the ledger
already decides. code-calculus #1108 and #1168 added exactly that, and #1074
added a confirmation on the gate's own ladder.

## Features exploited

- `machine.board_certs`: `ledger_with_certificate`, `--certs DIR
  --cert-lower-bounds --board-pin SHA`; each certificate is read only when
  bound to the entry by its `checks_sha256`, and the bound stays conditional.
- `FrontierSearch(skip_confirm_when_certified=True)`: skip the confirmation and
  the deep check when the carried lower endpoint decides the verdict, with the
  `remeasures_avoided` report block. `skip_audit="first-per-input"` (default)
  still fully confirms the first candidate resting on each input.
- `confirm="staged"` / `--confirm-depths`: confirm rung by rung on
  `planner.screening_depths`, stopping at the first rung that refutes.
- `compositional_search(read_cells=True)` / `FactorSource(read_cells=True)`:
  give an `A-CONCAT` child its §2g.1 cell from the factors' lower endpoints.
- `load_parents_pool` / `fork_lanes` (#1076): load the parents once and fork
  them to lane processes, so the certificate seeding cost is paid once.

## First experiment

Three drivers, one per feature:

1. certificate seeding: `frontier_search_run --certs <certs/> --cert-lower-bounds
   --board-pin <sha>` against the same run without them, comparing
   `certificate_seeding`;
2. lower-bound routing: `machine.experiments.bench_remeasures_avoided --board
   <board>` — the same `FrontierSearch` twice, once with
   `skip_confirm_when_certified=True`, reporting `remeasures_avoided` and the
   `read_cells` routing;
3. staged confirmation: `machine.experiments.bench_staged_confirm <codes/>
   --gate <checkout>` — rung by rung on the gate's ladder against the flat run.

`run.py` drives all three and diffs the find sets. The default
`skip_audit="first-per-input"` still fully confirms the first candidate resting
on each input, so a false bound is caught; a configuration that changes a
verdict is a seeding bug, not a find.

## Card

- cell `unrestricted~weight-8`, family `bivariate-bicycle`
- bar `248-6-26` on `n, k, w`
- budget 6 CPU-hours, 20,000 RIS trials per candidate

## Launch

```sh
CODE_CALCULUS_PATH=<checkout at origin/main> \
  uv run --extra research python research/campaigns/cc-certified-seed-lanes/run.py \
  --board-root . --outdir /tmp/opencode/cc-certified-seed-lanes --run
```
