#!/usr/bin/env python3
"""Lane C smell check: two-term neighbourhood samples (issue #8511 direction 1).

Same source as lane B with ``two_term_samples`` enabled, one parent
(392-8-33, the same-d parent of the held find 392-10-36-was; note the held
find itself is NOT on today's board - 392-10-33 is), a small budget, and
counters recorded. The bar for a first try is a gate-passing child with k
above its parent at the same d and no larger w; the smell check only asks
whether two-term mode proposes at all and what the funnel looks like.
"""

import json
import os
import random
import sys
import time

CHALLENGE = "/home/mathys/github/qldpc-challenge"
CALCULUS = os.environ.get("CODE_CALCULUS_PATH", "/home/mathys/github/code-calculus-dev")
sys.path[:0] = [CALCULUS, os.path.join(CHALLENGE, "research", "kit")]

from coordination import save_lane  # noqa: E402
from machine.board import board_items, entry_axes  # noqa: E402
from machine.neighbourhood_source import NeighbourhoodSource, load_parents  # noqa: E402

PARENT = "392-8-33"


def board_points():
    pts = []
    for _, e in board_items(os.path.join(CHALLENGE, "codes")):
        ax = entry_axes(e)
        if ax:
            pts.append(ax)
    return pts


def main():
    board = board_points()
    parents, load_report = load_parents(os.path.join(CHALLENGE, "codes"), slugs=[PARENT], use_gap=False)
    fam_report = load_report.get("generalized-bicycle") or next(iter(load_report.values()))
    print("parent load report:", json.dumps(fam_report, default=str)[:300])

    src = NeighbourhoodSource(parents, board, mode="same-d", two_term_samples=24)
    rng = random.Random(20261209)
    t0 = time.time()
    got = list(src.propose(8, rng=rng))
    dt = time.time() - t0
    stats = src.report() if callable(src.report) else src.report
    points = []
    for st_ in got:
        try:
            points.append((st_.n(), st_.k(), st_.w()))
        except Exception:
            pass
    print("two-term proposals kept: %d in %.1fs" % (len(got), dt))
    print("report:", json.dumps(stats, default=str)[:900])
    print("sample (n,k,w) points:", sorted(set(points))[:10])
    save_lane(
        "C",
        {"seconds": round(dt, 1), "kept": len(got), "report": stats, "points": sorted(set(points))},
        directory=os.path.dirname(os.path.abspath(__file__)),
    )


if __name__ == "__main__":
    main()
