# cc-connected-glue

Connectivity-aware `E-GLUE` seam system. **Draft.** Campaign definition and
runner only; no `summary.json` is committed. The Phase 1 read-out (a local
one-pass run of `run.py` on calculus `9ae2424e`, board `7af45c285`) is in
`research/v0.4-adoption-audit-and-campaign-designs.md` §7.

## The gap it closes

`cc-residuals-2026-12-16` hand-rolled its connectivity filter
(`runners/eglue_pilot.py`) instead of the calculus's connectivity rule.
code-calculus #1034 added `iter_seam_checks(require_connected=True)` and
`connected_seam_report`, which relabel the right factor with `relabel_disjoint`
and return the connected seams with diagnostics. The two must agree on which
seams are connected (the calculus filter is the board's own rule); after that
check the connected E-GLUE region can be swept through the API.

## Features exploited

- `machine.entrypoints.iter_seam_checks(..., cross_factor_only=True,
  require_connected=True)` with its skip counters (`not_cross_factor`,
  `disconnected`, `child_constructions`).
- `connected_seam_report` — relabels the right factor and returns the connected
  seams with diagnostics.
- `relabel_disjoint` and `propose_seam_checks` (now exported).
- `CodeState.glue(require_connected=True)` — raises `NoDerivation` for a child
  failing the board connectivity rule, so the seam sweep never stages a
  disconnected child.

## First experiment

1. `machine.experiments.bench_connected_glue <codes/> --pair LEFT RIGHT
   --max-size 3` — the calculus's connectivity-aware `E-GLUE` seam system over a
   few board factor pairs, with the default (connected) rule against the opt-in
   `require_connected` filter, the children avoided, and `all_opt_in_match`
   (agreement with the hand-rolled filter in `cc-residuals`).
2. `frontier_search_run --sources E-GLUE` with `--glue-lower-bounds` off and on,
   at matched CPU.

A disagreement between the two filters is a finding about the hand-rolled one,
not a find. `run.py` drives both.

## Card

- cell `unrestricted~weight-6`, family `other`
- bar `10-2-3-b` on `kd2_over_n`
- budget 6 CPU-hours, 20,000 RIS trials per candidate

## Launch

```sh
CODE_CALCULUS_PATH=<checkout at origin/main> \
  uv run --extra research python research/campaigns/cc-connected-glue/run.py \
  --board-root . --outdir /tmp/opencode/cc-connected-glue --run
```
