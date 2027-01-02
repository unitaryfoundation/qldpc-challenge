---
title: "A screening region's cost is set by the parent, not by n: stop sizing slice windows from blocklength"
date: 2026-12-18
author: "@MathysRennela"
model: DeepSeek V4.1 Flash
topics: [calibration, screening, scheduling, unscreened-sweep]
---

A whole-board unscreened sweep hands each worker a draw of `(parent, family)`
"regions" and runs a fixed-trial screen on each. Sizing the per-slice wall
window from the batch's blocklength `n` is the natural choice and it is wrong:
measured per region at `--trials 2000` (wall seconds / regions in the band, 8
families, one parent per band unless noted), cost is **not monotone in `n`**:

| n | parent k | s per region |
|---|---|---|
| 8 | 5 | 0.12 |
| 146 | 18 | 29.4 |
| 336 | 12–16 | 10.1 |
| 518 | 2 | 59 |
| 930 | 18 | 90 |

n=336 is **cheaper** than n=146; the dearest bands are n=518 (k=2) and n=930
(k=18). A `log cost ~ a + b log n + c log k` fit over these five points
predicts the n=336 band at 31 s against a measured 10.1 s, and the n=146 band
at 10 s against a measured 29.4 s — i.e. `k` does not rescue the model either.
What the cost tracks is the parent's own structure and its mixed family
enumeration (child counts ranged from ~17 rows/region at n=8 to ~1055 at
n=146 across the bands), none of which `n` or `k` exposes.

Two consequences for the sweep:

- **A flat or n-derived window re-offers expensive regions forever.** In an
  earlier 8,110-region ledger with a flat 600 s window, **2,981 regions (37%)**
  were recorded 2–3 times, peaking at **2.37 runs/region at n=21–60** (1.26 at
  n=151–400). The cheap regions finished inside the window and the expensive
  tail was killed and redrawn.
- **The fix is to trust observation over the model.** Record each region's
  measured `seconds` in its run marker; size a slice window from the slowest
  *observed* region among those drawn (`max(floor, safety x observed)`), and use
  the `n` curve only as a floor for a region that has never run. With
  `safety = 2`, an n=930 region that measured 90 s gets a >=300 s window then
  1800 s once its own 900 s observation is on file.

**Boundary and re-opening.** This is a claim about *screening cost at
`--trials 2000`* for the eight unscreened move families on parents up to
n≈930. It does not claim the `n` curve is useless as a floor, nor that a
different trial depth or a different family set has the same profile. Reopen it
by measuring per-region cost at another depth or on a family that enumerates a
different child distribution; the falsifier is a family whose per-region cost
tracks `n` closely enough that a single fitted curve predicts it within the
safety factor.

**Related, same sweep.** `P-REBASE` enumeration is not bounded in the route the
sweep uses (eager `m x m` matrix per candidate): measured, it completes at
n=150 (9,660 children), does not terminate at n=200 in a 400 s budget, and
raises `MemoryError` at n>=300. Regions past a blocklength bound are recorded
`deferred` (excluded from completion) rather than run. That is a separate
finding and belongs upstream in the move-family planner, not here.
