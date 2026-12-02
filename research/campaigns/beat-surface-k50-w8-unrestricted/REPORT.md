# beat-surface-k50-w8-unrestricted — smoke run (runnable machinery)

## What was asked

Maximize `kd^2/n` over unrestricted weight-8 codes with n in [300, 1000],
k in [45, 55], distance at least 4, against k independent rotated
surface-code patches (bar: `184-50-10`, kd^2/n = 27.2). Definition:
`research/campaigns/beat-surface-k50-w8-unrestricted/campaign.json`.

## What was spent

A smoke run: 2 screened candidates at 500 RIS trials each (NumPy), seed 51,
via `run.py --limit 2 --trials 500`. Stopped by: no stopping condition fired
(budget of 2000 not reached), so the run is recorded as paused. Full budget
runs are left to the unattended loop.

## What was tried

Two bivariate-bicycle draws (sample_bb, l in [10,22], m in [10,23],
weight 4). Both had k outside the [45,55] band (k=2 and k=10) and were
recorded as out of scope; neither was gated. No survivors.

## Survivors

None.

## Negative results

No in-band candidate was found in this smoke draw; this says nothing about
the cell, only that the machinery runs end to end.

## Follow-up

Run the full budget (`run.py` with default `--limit`/`--trials`) and, for
cyclic generalized bicycles, `--cyclic`. The 2D counterpart is tracked in
#7812.
