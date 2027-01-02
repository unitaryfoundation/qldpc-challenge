# cc-transported-stabilizer

Transported witnesses and the LC-CSS screen on the stabilizer sort. **Draft.**
Campaign definition and runner only; no `summary.json` is committed. The Phase 1
read-out (a local one-pass run of `run.py` on calculus `9ae2424e`, board
`7af45c285`) is in `research/v0.4-adoption-audit-and-campaign-designs.md` §7.

## The gap it closes

The stabilizer-sort lanes (`cc-stabilizer-multistep-2026-11`, the
`cc-symplectic-halve` draft) re-searched every witness on every double or halve
child, and searched only the two Pauli types the CSS ledger reads. code-calculus
#1140, #1208 and #1212 added a transported-logical fast path, a pure-type Pauli
search, and a local-Clifford-CSS screen. All three are off by default.

## Features exploited

- `machine.cross_sort_witness`: `emitted_witness`, `validate_emitted_witness`;
  `FrontierSearch(validate_transported=True)` / `--validate-transported` skips
  the witness search on a cross-sort child whose record validates and matches
  its upper endpoint. The bound is `upper_bound` only.
- `machine.pauli_search.pure_type_witnesses`: a binary information-set search
  for pure-X, pure-Y and pure-Z logicals.
- `machine.lc_to_css.screen_lc_css` and `StabilizerSource(css_images=True)`:
  drop an `lc-css` halved child before its witness search, or propose its CSS
  image through `L-CLIFFORD-IMAGE`; `LocallyCSS` and `staging.py` refuse to
  export a locally-CSS child as a stabilizer entry.
- `machine.recipe.recipe_for_halving`: a replayable recipe for an
  `X-SYMPLECTIC-HALVE` child of a CSS parent.
- `machine.stabilizer_source` / `staging.py`: the stabilizer-sort staging report.

## First experiment

`machine.experiments.stabilizer_frontier_run` four times over the stabilizer
board and the CSS crossing seeds, turning one fast path on each time:
baseline; `--validate-transported`; `--no-css-images` (screen on, routing off);
and `--validate-transported --recipes`. Compare witness-search cost and the
lightest logical found, and the logicals by Pauli type (the pure-type search is
what the sort uses). `run.py` drives the four and records each report.

The transported bound is an upper bound, so a promising child is still
confirmed.

## Card

- cell `unrestricted~weight-any`, family `cyclic-stabilizer`
- bar `127-14-16` on `k, d` (the cyclic-stabilizer family leader)
- budget 6 CPU-hours, 20,000 RIS trials per candidate

## Launch

```sh
CODE_CALCULUS_PATH=<checkout at origin/main> \
  uv run --extra research python research/campaigns/cc-transported-stabilizer/run.py \
  --board-root . --outdir /tmp/opencode/cc-transported-stabilizer --run
```
