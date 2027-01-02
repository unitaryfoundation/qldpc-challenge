#!/usr/bin/env python3
"""Estimated screening cost of one ``(parent, family)`` region.

Why this exists
---------------
``sweep.sh`` cut every worker off at one flat ``SLICE_SECONDS`` (600 s) no matter
what the draw held. A region whose screening takes longer than the window never
finishes: ``run_draw.py`` marks the in-flight family ``partial`` and the rest
``unrun``, neither counts as screened, so the next draw re-offers it at the same
cost and it is killed again -- forever. From the archived pre-reset ledger,
**2,981 of 8,110 regions (37%) were recorded 2-3x**, peaking at 2.37 runs/region
in the n=21-60 band.

The fix is to size the window from the *cost of the cheapest free region*: while
cheap regions remain the window stays short (fast checkpointing), and once only
expensive ones are left the window grows to fit them, so an n=930 parent gets its
own long window instead of being re-drawn and re-killed. That needs one function:
seconds per region as a function of ``n``.

The model
---------
Screening cost rises with blocklength (an n=8 region enumerates a few dozen
children in a fraction of a second; an n=930 one enumerates thousands in
minutes), so a window that fits the cheap end cannot fit the expensive end. But
`n` alone does not predict cost: measured per region, a k=2 parent at n=518 takes
~59 s and a k=18 parent at n=146 takes ~29 s, so a curve in `n` is a *floor* and
not a forecast.

So there are two sources, in order of trust:

* **Observed.** ``run_draw.py`` records each region's measured ``seconds`` in its
  marker, and the ledger keeps it (:func:`region_seconds_from_ledger`). A window
  for a slice is sized from the slowest *observed* region among those drawn,
  which is exact where the sweep has been and needs no model.
* **Estimated.** Before a region has ever run, :data:`MEASURED` anchors give a
  first-order ``region_seconds(n)``; :func:`batch_window` takes the larger of the
  two, so an unmeasured expensive region still gets a window at least as large as
  its blocklength implies.

Read-only bookkeeping: it estimates time and claims nothing.
"""

import bisect
import math
import sys

# (n, seconds per region) at TRIALS = 2000, measured by timing run_draw.py on a
# draw of a few parents at that n (all 8 swept families), dividing the run's own
# wall_seconds by regions. These are a FLOOR, not a forecast: n alone does not
# predict cost (a k=2 parent at n=518 measured ~59 s/region, a k=18 parent at
# n=146 ~29 s/region), which is why :func:`observed_or_estimated_window` prefers
# a region's own recorded ``seconds`` when the ledger has one.
#
# n >= 336 rows are measured with P-REBASE deferred: past n~175 that family's
# eager enumeration (code-calculus planner._rebase_candidates) does not terminate
# and at n>=300 raises MemoryError. See run_draw.P_REBASE_MAX_N.
MEASURED = (
    (8, 0.12),
    (146, 29.4),
    (336, 10.1),
    (518, 58.9),
    (930, 90.0),
)

# The sweep's breadth depth the anchors are measured at.
TRIALS = 2000

# Overhead a slice pays once, outside any region (board read, parent rebuild),
# so a window is never smaller than this.
BASE_SECONDS = 60.0

# A window should exceed the estimate: starting a screen that overruns wastes one
# slice, but a window under a region's true cost is the re-offer loop. Applied to
# the estimate at the call site, not baked into the anchors.
SAFETY = 2.0


def region_seconds(n, *, trials=TRIALS):
    """Estimated wall seconds to screen one region of blocklength ``n``.

    Log-log interpolation between :data:`MEASURED` anchors, and extrapolation
    past the last with its own slope (cost grows a little faster than ``n**2`` in
    the measured range). ``trials`` scales the estimate linearly from the anchor
    depth, since screening is ``trials`` repetitions of the same work.
    """
    n = int(n)
    if n <= 1:
        return 0.0
    anchors = MEASURED
    xs = [a[0] for a in anchors]
    scale = (float(trials) / TRIALS) if trials else 1.0
    if n <= xs[0]:
        return anchors[0][1] * scale
    if n >= xs[-1]:
        # Extrapolate with the last segment's log-log slope.
        (x0, y0), (x1, y1) = anchors[-2], anchors[-1]
    else:
        i = bisect.bisect_left(xs, n)
        (x0, y0), (x1, y1) = anchors[i - 1], anchors[i]
    slope = math.log(y1 / y0) / math.log(float(x1) / x0)
    return y0 * (float(n) / x0) ** slope * scale


def max_n_in_draw(draw_doc):
    """Return the largest blocklength among a draw document's regions, or ``None``.

    Reads ``axes[0]`` (the point's ``n``), which is what
    ``coverage_ledger.draw`` orders by; a region with no usable ``n`` is ignored.
    """
    best = None
    for item in draw_doc.get("draw") or []:
        axes = item.get("axes") or []
        n = axes[0] if axes else None
        if isinstance(n, int):
            best = n if best is None else max(best, n)
    return best


def batch_window(max_n, *, trials=TRIALS, safety=SAFETY, base=BASE_SECONDS, cap=None):
    """Size a slice wall budget that lets every region in a draw batch fit.

    Sized from the batch's **most expensive** region, not its cheapest: the draw
    is cheap-first, so a worker finishes the cheap ones quickly and then reaches
    the expensive tail, and it is the tail that a too-short window kills. A
    window of ``safety x region_seconds(max_n)`` guarantees the costliest region
    the worker can reach finishes, so at least one region completes per slice --
    the condition that ends the re-offer loop -- while a cheap batch still gets a
    short window and frequent checkpointing.

    ``max_n`` is :func:`max_n_in_draw` of the batch; ``None`` yields ``base``.
    With more regions than the window covers, the unreached ones are ``unrun``
    and drawn again into a slice whose window is at least as large, so the loop
    cannot repeat identically.
    """
    if max_n is None:
        window = float(base)
    else:
        window = max(float(base), safety * region_seconds(max_n, trials=trials))
    if cap is not None:
        window = min(window, float(cap))
    return window


def region_seconds_from_ledger(draw_doc, ledger):
    """Return the slowest observed screening time among a draw's regions, or ``None``.

    ``ledger`` is a coverage ledger (:mod:`coverage_ledger`); its region rows
    carry ``seconds`` once a run has screened them (``run_draw.py`` writes it).
    Sizing a window from the slowest region *this slice will actually run*, when
    one has been seen before, is exact where the ``n`` curve is only a floor.
    """
    keys = {item.get("key") for item in draw_doc.get("draw") or []}
    best = None
    for key, region in (ledger.get("regions") or {}).items():
        if key not in keys:
            continue
        seconds = region.get("seconds")
        if isinstance(seconds, (int, float)) and seconds > 0:
            best = seconds if best is None else max(best, seconds)
    return best


def observed_or_estimated_window(draw_doc, ledger, *, trials=TRIALS, safety=SAFETY, base=BASE_SECONDS, cap=None):
    """Size a window from the slowest *observed* region, else the ``n`` estimate.

    The observed path is preferred because ``n`` alone does not predict cost
    (measured: k=2/n=518 costs more per region than k=18/n=146). Both go through
    the same floor/safety/cap so the result is always a usable window.
    """
    observed = region_seconds_from_ledger(draw_doc, ledger)
    if observed is not None:
        window = max(float(base), safety * observed)
    else:
        window = batch_window(max_n_in_draw(draw_doc), trials=trials, safety=safety, base=base)
    if cap is not None:
        window = min(window, float(cap))
    return window


if __name__ == "__main__":  # pragma: no cover - a quick manual probe / CLI
    if len(sys.argv) > 1 and sys.argv[1] == "--window-for":
        import argparse
        import json
        import os

        ap = argparse.ArgumentParser(description="print a slice window for a draw")
        ap.add_argument("--window-for", required=True, help="a draw document")
        ap.add_argument(
            "--ledger",
            default=None,
            help="coverage ledger with observed seconds (preferred over the n estimate when a region has run before)",
        )
        ap.add_argument("--base", type=float, default=BASE_SECONDS)
        ap.add_argument("--cap", type=float, default=None)
        ap.add_argument("--trials", type=int, default=TRIALS)
        a = ap.parse_args()
        with open(a.window_for) as fh:
            doc = json.load(fh)
        if a.ledger and os.path.exists(a.ledger):
            with open(a.ledger) as fh:
                ledger = json.load(fh)
            w = observed_or_estimated_window(doc, ledger, trials=a.trials, base=a.base, cap=a.cap)
        else:
            w = batch_window(max_n_in_draw(doc), trials=a.trials, base=a.base, cap=a.cap)
        print(int(w))
    else:
        for n in (8, 20, 50, 146, 336, 518, 930):
            print("n=%4d  region~%8.1fs  window~%8.1fs" % (n, region_seconds(n), batch_window(n)))
