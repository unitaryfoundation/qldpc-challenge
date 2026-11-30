"""Exact SAT on lattice patches: FCC at r = 1 (unit cliques) and the cubic lattice at r = sqrt 2 (issue #5840).

Shapes are every subset of 2..max_w points with diameter <= r_max (after
scaling the lattice so distinct sites are >= 1 apart). The code model is
exhaust.solve_cluster's: even X/Z overlaps, every point covered on both
sides, d >= 3 exactly, at most n - k_min rows, k recomputed per model.
"""

import itertools
import json
import math
import os
import sys

import exhaust
import numpy as np


def fcc_patch(L):
    pts = [
        np.array((x, y, z), float) / math.sqrt(2)
        for x in range(-L, L + 1)
        for y in range(-L, L + 1)
        for z in range(-L, L + 1)
        if (x + y + z) % 2 == 0
    ]
    return pts


def cubic_patch(c):
    return [np.array((x, y, z), float) for x in range(c) for y in range(c) for z in range(c)]


def shapes_within(points, r_max, max_w, tol=1e-6):
    n = len(points)
    close = {
        (i, j) for i, j in itertools.combinations(range(n), 2) if np.linalg.norm(points[i] - points[j]) <= r_max + tol
    }
    out = []
    for w in range(2, max_w + 1):
        for s in itertools.combinations(range(n), w):
            if all((a, b) in close for a, b in itertools.combinations(s, 2)):
                out.append(s)
    return out


def solve(points, shapes, d_target, bar, time_limit):
    """exhaust.solve_cluster with the shapes given (its own clique finder replaced)."""
    saved = exhaust.unit_cliques
    try:
        exhaust.unit_cliques = lambda pts, tol=1e-6: ([], [], shapes)
        return exhaust.solve_cluster(points, d_target=d_target, time_limit=time_limit)
    finally:
        exhaust.unit_cliques = saved


if __name__ == "__main__":
    which, limit = sys.argv[1], float(sys.argv[2])
    BAR = 1 / (2 * math.sqrt(2))
    if which.startswith("fcc"):
        L = int(which[3:])
        pts = fcc_patch(L)
        r_max = 1.0 if len(sys.argv) < 4 else float(sys.argv[3])
    else:
        c = int(which[5:])
        pts = cubic_patch(c)
        r_max = math.sqrt(2) if len(sys.argv) < 4 else float(sys.argv[3])
    max_w = 6 if r_max > 1.2 else 4
    shapes = shapes_within(pts, r_max, max_w)
    n = len(pts)
    k_min = math.ceil(BAR * n * r_max**3 / 3 - 1e-9)
    print(
        f"{which}: n={n}, r_max={r_max:.4f}, shapes={len(shapes)} (w<={max_w}), "
        f"bar kd/n >= {BAR * r_max**3:.3f} -> k_min={k_min}",
        flush=True,
    )
    # k_min depends on r: solve_cluster derives it from exhaust.BAR at r = 1, so the bar is
    # scaled by r^3 through that module attribute before the solve
    exhaust.BAR = BAR * r_max**3
    res = solve(pts, shapes, 3, exhaust.BAR, limit)
    res.update(which=which, r_max=r_max, max_w=max_w, points=[list(map(float, p)) for p in pts])
    print(
        f"  result: {res['result']} k_min={res['k_min']} models={res.get('models')} "
        f"best={(res.get('best') or {}).get('k')} {res.get('seconds')}s",
        flush=True,
    )
    out_dir = sys.argv[4] if len(sys.argv) > 4 else os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(out_dir, f"lattice-{which}-r{r_max:.2f}.json"), "w") as f:
        json.dump(res, f, indent=1)
