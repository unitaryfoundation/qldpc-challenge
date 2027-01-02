# cc-new-constructors

`A-BALANCE`, `A-PLOTKIN` and `A-COVER` constructor lanes. **Draft.** Campaign
definition and runner only; no `summary.json` is committed. The Phase 1 read-out
(a local one-pass run of `run.py` on calculus `9ae2424e`, board `7af45c285`) is
in `research/v0.4-adoption-audit-and-campaign-designs.md` §7.

## The gap it closes

Three named constructors admitted after v0.4 have no campaign on this board.
`A-BALANCE` is the interesting one: the frontier keeps two-block parents whose
sector distances are asymmetric, and balancing multiplies the weaker sector by a
classical code, `d'_tau = d_tau d_c`, so the child's weaker sector is predicted
before any search. `A-PLOTKIN` (`(u | u + v)`) and `A-COVER` open further lanes.

## Features exploited

- `machine.balance_source`: `BalanceSource`, `A-BALANCE` (`balance_tau`),
  `thicken` (the `Rep_L` case), `lift_balance_witnesses`, `propagate_balance`.
- `machine.plotkin_source`: `PlotkinSource`, `css_plotkin`, `self_plotkin`,
  `propagate_plotkin`, `plotkin_nesting`.
- `machine.cover_source`: `CoverSource`, `group_cover`, `deck_projection`; the
  cover has no distance cell, so a child is searched like any other.
- `CodeState.subdivide` (`E-SUBDIVIDE`), for the single-qubit subdivision route.

## First experiment

`run.py` builds one `FrontierSearch` whose sources are the three constructors
and whose beam is seeded with the most asymmetric two-block board parents:

- `BalanceSource(lengths=(2,3,4,5), max_n=200)` (`A-BALANCE`), whose child's
  weaker sector is predicted as `d_tau * d_c`;
- `PlotkinSource(max_n=200)` (`A-PLOTKIN`);
- `CoverSource(max_n=200)` (`A-COVER`).

The prediction is checked after the run: an `A-BALANCE` child's measured weaker
sector must be at least `d_tau * d_c`, and a child below it is a defect to
report, not a find. Confirm the source constructors and the `FrontierSearch`
seed shape (`{"state", "ledger", "label"}`) against the checkout first.

## Card

- cell `unrestricted~weight-any`, family `balanced-product`
- bar `240-8-24` on `n, k, d, w`
- budget 6 CPU-hours, 20,000 RIS trials per candidate

## Launch

```sh
CODE_CALCULUS_PATH=<checkout at origin/main> \
  uv run --extra research python research/campaigns/cc-new-constructors/run.py \
  --board-root . --outdir /tmp/opencode/cc-new-constructors --run
```
