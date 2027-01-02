# beat-surface-k25-w6-2d — smoke run (runnable machinery)

## What was asked

Maximize `kd^2/n` over bilayer weight-6 2D-local codes with n in [200, 700],
k in [20, 30], distance at least 4 (bar: `190-20-8`, kd^2/n = 6.7).

## What was spent

A smoke run: 3 screened candidates at 200 RIS trials each (NumPy), seed 51,
via `run.py --limit 3 --trials 200`. Recorded as paused.

## What was tried

Three planar open-boundary codes with the flagship weight-6 supports
(Sf=[(1,0),(2,0),(0,2)], Sg=[(0,0),(2,1),(2,2)]) at L = 6, 7, 8, giving
k = 8 (topological, independent of L). All were out of the k in [20,30]
band, so none was gated. No survivors.

## Survivors

None.

## Negative results

The flagship family has constant k = 8 across lattice sizes, so it cannot
reach the k ~ 25 target; a family with k scaling in L is needed.

## Follow-up

Search for a weight-6 2D-local family whose k grows with L, or widen the
card's k band. The machinery is now runnable for either.
