# cc-cell-aware-frontier

Cell-aware, quality-filtered frontier search. **Draft.** Campaign definition and
runner only; no `summary.json` is committed. The Phase 1 read-out (a local
one-pass run of `run.py` on calculus `9ae2424e`, board `7af45c285`) is in
`research/v0.4-adoption-audit-and-campaign-designs.md` §7.

## The gap it closes

Every `cc-*` frontier lane so far loaded the *global* frontier
(`load_parents(..., frontier_only=True)`), so budget went to parents that lead
no track cell. code-calculus #1031 added the cell-aware frontier and the
per-entry `distance_quality` record; the December campaigns read the
`distance_quality` field the calculus *writes* into their staged meta files but
never selected on it. This campaign turns the selection on.

## Features exploited

- `load_parents(..., frontier_only=True, cell_aware=True)` — keep only the
  entries that lead their own cell, with both decisions reported per entry.
- `entry_cell` / `assess_frontier` — the per-entry cell and the global and
  per-cell dominance record.
- `distance_quality` — per-sector confidence, survived depth, optional
  certificate; the opt-in `min_confidence`, `require_certificate`,
  `min_survived_samples` filters skip entries by it.
- `threshold_cell=unrestricted~weight-8` on the source, so its thresholds come
  from one cell.
- `machine.advance_labels` warnings (`needs_peer_audit`,
  `shallow_relative_to_peer`, `depth_unrecorded`) on each find.

## First experiment

The calculus ships the drivers, so the run is two calls:

1. `machine.experiments.bench_cell_aware_board <codes/> --certs <certs/>` — the
   per-entry cell/dominance record and the distance-quality counts, and the
   parents each filter keeps or drops, with no search spent.
2. `machine.experiments.frontier_search_run` twice at matched CPU: the
   baseline, and the same run with `--cell-aware --threshold-cell
   CSS/weight-8/unrestricted --min-confidence upper_bound`.

`run.py` drives both and records the find rate and the dropped-parent counts
through a `Ledger`. Confirm the flags against the checkout before the first
real run.

## Card

- cell `unrestricted~weight-8`, family `bivariate-bicycle`
- bar `248-6-26` on `n, k, w`
- budget 6 CPU-hours, 20,000 RIS trials per candidate

## Launch

```sh
CODE_CALCULUS_PATH=<checkout at origin/main> \
  uv run --extra research python research/campaigns/cc-cell-aware-frontier/run.py \
  --board-root . --outdir /tmp/opencode/cc-cell-aware-frontier --run
```

`run.py` is a first-experiment driver sketch: it validates the campaign file,
loads the parents both ways, and records what it screened through a `Ledger`.
Confirm the exact `assess_frontier`/`load_parents` keywords against the updated
checkout before the first real run.
