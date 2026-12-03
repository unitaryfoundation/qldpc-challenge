# Budget measurement at the proposed n = 300 reach (#8170)

Over-claim and true-claim runs of the circuit gate's own refutation path
(`verify/gate_changed.py::_circuit_refute`) at the proposed search budget —
`CIRCUIT_SECONDS = 600`, `SISYPHUS_MAX_SECONDS = 300`, grace unchanged —
patched in-process only; nothing under `verify/` is modified by this
campaign. One python seed per run (the accelerator battery's shape); the
circuits are the committed heads of the backfill PRs #8136-#8162, fetched
from `origin/backfill/circuit-<slug>`; the DEM is re-derived from the
committed `.stim` by the gate's own path, and every find is confirmed by
`witness_errors` before it counts, exactly as in production.

Sample (one entry per band of the 27-entry backfill):

- `288-4-20` (n = 288, d = 20): band-top clamp claim; refuted at the pilot
  budget (witness 17/16) — the run shows the refutation reproduces (or
  extends) at the new budget.
- `277-44-7` (n = 277, d = 7, m &asymp; 127k): the Sisyphus fail-closed case
  of the pilot (~258 s of setup against the old 60 s budget) — the run
  answers whether the proposer completes and searches at 300 s.
- `204-22-17` (n = 204, d = 17, m &asymp; 199k): the largest-DEM clamp claim
  in the band; the run measures the scaled RIS trial count and whether the
  clamp survives it.
- `209-57-7` (n = 209, d = 7, m &asymp; 114k): mid-band witness claim; the
  pilot's RIS found nothing at or below the claim at 12 trials.

Modes: `overclaim` raises both `d_circ` claims by one (the review's method:
can the budget refute a one-above claim), `trueclaim` files the claims as
committed (does the entry pass honestly, with the proposer completing).

## Status

Runs append one JSON line per (slug, mode, seed) to `results.jsonl`; the
campaign continues in the background and this file is updated as runs land.

First result: `288-4-20` over-claim (claims 20 &rarr; 21, seed 0) — refuted on
both bases inside the RIS pass (lightest 20 vs claimed 21), 2,353 s wall.
Second result: `288-4-20` true-claim (claims 20/20, seed 0) — refuted on both
bases (lightest 17 X / 17 Z vs claimed 20), 2,151 s wall; the committed
clamp claim does not survive the scaled budget.

`witness.json` holds the witness-persisting re-run that backs the
`circuits/288-4-20` re-stage (d_circ 20/20 &rarr; 17/17, witnesses found by
`witness_search.py` — the gate's own `_circuit_refute` at exactly the
merged budget, seed 0, on the committed circuit, each find confirmed by
`witness_errors`). The pilot's Z-side find of 16
(`pilot-n-cap-2026-12-02/full-gates.jsonl`) was not witness-persisted; a
CI find of 16 re-stages that basis again.

The d &le; 4 over-claim evidence cited in the PR body is the review's own
measurement on #8170 (252-84-4 and 234-52-4, from the committed heads of
#8153 and #8148): 6 of 6 runs refuted on both bases inside the RIS pass,
28-40 s, and both entries pass at the true claim with Sisyphus running its
full 60 s per basis.
