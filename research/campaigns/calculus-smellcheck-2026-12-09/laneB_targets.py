#!/usr/bin/env python3
"""Lane B smell check: board-cell targeting and propose() gap coverage.

1. Build the board view from codes/ (the calculus reads a directory of
   entries) and compute reach thresholds for a few real frontier boxes.
2. Parse target boxes with machine.search_targets.parse_target.
3. Run a very small neighbourhood sample from one parent with
   set_targets(...) and count how many proposals fall inside any target box.

No candidate is staged; a proposal that lands in a target and looks
promising is only reported as a (n, k, w) point.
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
from machine.search_targets import TargetSet, parse_target  # noqa: E402

TARGET_SPECS = [
    "n=240:320,k>=4,w<=9,d>=26",  # near the held-find band, weight-8/9 class
    "n=300:400,k>=8,w<=8,d>=33",  # the k-at-same-d class of 392-10-33
    "n=480:600,k>=4,w<=8,d>=40",  # a higher-n weight-8 box
]
PARENT = "252-22-24"  # frontier parent from the v0.3.3 campaign


def board_points():
    pts = []
    for _, e in board_items(os.path.join(CHALLENGE, "codes")):
        ax = entry_axes(e)
        if ax:
            pts.append(ax)
    return pts


def main():
    board = board_points()
    print("board entries visible to the calculus:", len(board))
    targets = TargetSet([parse_target(s) for s in TARGET_SPECS])
    print("targets parsed:", [t.name for t in targets])
    for s in TARGET_SPECS[:1]:
        t = parse_target(s)
        lo, hi = t.n
        for n in (lo, (hi or lo)):
            print(
                "reach_threshold at n=%d, k=%d, w=%d: %d"
                % (n, t.k_min, t.w_max or 9, t.threshold(n, t.k_min, t.w_max or 9, board))
            )

    parents, load_report = load_parents(os.path.join(CHALLENGE, "codes"), slugs=[PARENT], use_gap=False)
    src = NeighbourhoodSource(parents, board, mode="frontier")
    src.set_targets(targets)
    t0 = time.time()
    proposals = []
    rng = random.Random(20261209)
    for round_no in range(2):
        for st_ in src.propose(20, rng=rng):
            proposals.append(st_)
    dt = time.time() - t0
    funnel = src.report()["per_family"]
    inside = 0
    seen = []
    for st_ in proposals:
        try:
            n, k, w = st_.n(), st_.k(), st_.w()
        except Exception:
            continue
        if targets.contains(n, k, w):
            inside += 1
            seen.append((n, k, w))
    print(
        "proposals: %d in %.1fs; inside a target box: %d; sample points: %s"
        % (len(proposals), dt, inside, sorted(set(seen))[:8])
    )
    print("source funnel:", json.dumps(funnel, default=str)[:600])
    thresholds = {}
    for spec in TARGET_SPECS:
        t = parse_target(spec)
        lo, hi = t.n
        thresholds[spec] = {
            "reach_threshold_lo_n": t.threshold(lo, t.k_min, t.w_max or 9, board),
            "reach_threshold_hi_n": t.threshold(hi or lo, t.k_min, t.w_max or 9, board),
        }
    save_lane(
        "B",
        {
            "board_entries": len(board),
            "targets": TARGET_SPECS,
            "reach_thresholds": thresholds,
            "parent": PARENT,
            "load_report": load_report,
            "seconds": round(dt, 1),
            "proposals_kept": len(proposals),
            "inside_target_box": inside,
            "points_inside": sorted(set(seen))[:8],
            "funnel": funnel,
        },
        directory=os.path.dirname(os.path.abspath(__file__)),
    )


if __name__ == "__main__":
    main()
