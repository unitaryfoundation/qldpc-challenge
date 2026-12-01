"""Explore the structure of minimum-weight logical operators for bivariate
bicycle codes (issue #7903).

For a given BB code, run the randomized RIS search (research/kit/surrogate.py)
across many seeds on both X and Z sides, collect the distinct minimum-weight
logical supports found, and report structural invariants: orbit sizes under the
torus action, weight distribution, and whether every found logical is a
translate of a small set of "base" supports.

This is stage-only research output: nothing here is a submitted code or a
verifier change. Run with `uv run --extra research python ...`.
"""

import argparse
import json
import os
import sys
from collections import Counter, defaultdict

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "kit"))
from bb import build_bb, KNOWN  # noqa: E402
from surrogate import lightest_logical  # noqa: E402


def torus_translates(support, l, m):
    """Yield all (l*m?) translates of a support under Z_l x Z_m on qubit index
    i*m + j, for the first (data) block only. The BB code has two blocks of
    size l*m (left/right); we translate within each block independently here
    and report block membership."""
    # qubit index layout: block 0 = [0, l*m), block 1 = [l*m, 2*l*m)
    out = []
    for block in (0, 1):
        base = [q - block * (l * m) for q in support if block * (l * m) <= q < (block + 1) * (l * m)]
        if not base:
            continue
        cells = [(q // m, q % m) for q in base]
        for di in range(l):
            for dj in range(m):
                t = sorted(block * (l * m) + ((i + di) % l) * m + (j + dj) % m for (i, j) in cells)
                out.append(tuple(t))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--code", default="[[72,12,6]]", choices=list(KNOWN))
    ap.add_argument("--seeds", type=int, default=60)
    ap.add_argument("--trials", type=int, default=2000)
    ap.add_argument("--pair-depth", type=int, default=10)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    p = KNOWN[args.code]
    l, m = p["l"], p["m"]
    HX, HZ = build_bb(p["l"], p["m"], p["A"], p["B"])
    n = HX.shape[1]
    print(f"code {args.code}: l={l} m={m} n={n}")

    found = defaultdict(set)  # side -> set of support tuples
    weights = defaultdict(Counter)
    for side, self_mat, opp_mat in (("X", HX, HZ), ("Z", HZ, HX)):
        for seed in range(args.seeds):
            w, sup = lightest_logical(self_mat, opp_mat, trials=args.trials, seed=seed, pair_depth=args.pair_depth)
            if sup:
                found[side].add(tuple(sup))
                weights[side][w] += 1
            if (seed + 1) % 10 == 0:
                print(f"  {side}: {seed+1}/{args.seeds} seeds, {len(found[side])} distinct supports", flush=True)

    result = {"code": args.code, "l": l, "m": m, "n": n, "seeds": args.seeds,
              "trials": args.trials, "pair_depth": args.pair_depth}
    for side in ("X", "Z"):
        sups = sorted(found[side])
        # orbit sizes under torus action on the support's block
        orbit_sizes = []
        for sup in sups:
            tr = set(torus_translates(list(sup), l, m))
            orbit_sizes.append(len(tr & found[side]))
        result[side] = {
            "num_distinct": len(sups),
            "weight_counts": dict(weights[side]),
            "supports": [list(s) for s in sups],
            "orbit_intersection_sizes": orbit_sizes,
        }
        print(f"{side}: {len(sups)} distinct supports; weights {dict(weights[side])}")

    # Cross-side: are X and Z supports related by block swap / transpose?
    xs = set(tuple(sorted(s)) for s in result["X"]["supports"])
    zs = set(tuple(sorted(s)) for s in result["Z"]["supports"])
    print(f"overlap between X and Z support sets: {len(xs & zs)}")

    out = args.out or os.path.join(os.path.dirname(os.path.abspath(__file__)), "out", f"bb_minweight_{args.code.strip('[]').replace(',', '-')}.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w") as f:
        json.dump(result, f, indent=1)
    print("wrote", out)


if __name__ == "__main__":
    main()
