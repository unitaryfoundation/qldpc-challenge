# beat-surface-k10-w4-2d — smoke run (runnable machinery)

## What was asked

Maximize `kd^2/n` over single-layer weight-4 2D-local codes with n in [80, 400],
k in [8, 12], distance at least 4 (bar: `368-8-8`, kd^2/n = 1.39).

## What was spent

A smoke run: 3 screened candidates at 200 RIS trials each (NumPy), seed 51,
via `run.py --limit 3 --trials 200`. Stopped by: no stopping condition fired
(budget of 2000 not reached), so recorded as paused.

## What was tried

Three planar open-boundary codes with weight-4 supports
(Sf=[(0,0),(1,0)], Sg=[(0,0),(1,0)]) at L = 7, 8, 9, giving k = 7, 8, 9.
Planar codes are bilayer (layers=2), so each was recorded as out of scope for
this single-layer card rather than gated. No survivors.

## Survivors

None.

## Negative results

The available generator produces bilayer codes, not single-layer ones; the
single-layer weight-4 gap (k >= 10, d >= 10) is not addressed by this run.
A genuinely single-layer generator is still needed (see #7812).

## Follow-up

A single-layer construction (or a change of the card's locality to bilayer)
is required before this campaign can produce in-scope candidates.
