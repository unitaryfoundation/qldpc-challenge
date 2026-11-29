r"""Search for pair-partition pairings of the 4 x 10 templates whose exponent solutions are not forced degenerate.

For a pairing (a perfect matching of the common columns of every cell), the
exponent equations are linear; a same-pattern column pair (a, b) is forced
equal in the lift when ``E[i][a] - E[i][b]`` takes one value across the
present rows for EVERY solution. Only pairings with no forced pair are kept.
At 4 x 10 the system is rigid: the present unknowns (64 at weight 8, 72 at
weight 9) minus the equations (52, 64) minus the trivial shifts (17) leave
no room, and 3 of 3,000 random weight-8 pairings and 0 of 6,000 weight-9
pairings escaped through dependent equations (`REPORT.md`).

    uv run python research/campaigns/pairpartition-cpu-enum-2026-11/find_pairings.py --template weight-8 --budget 3000
"""

import argparse
import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pp_irregular as P  # noqa: E402


def forced_equal_pairs(MX, MZ, basis):
    """Same-pattern column pairs that every solution lifts to equal columns."""
    J, L = MX.shape
    out = []
    for M, off in ((MX, 0), (MZ, J * L)):
        pattern = [tuple(int(M[i, c]) for i in range(J)) for c in range(L)]
        for a in range(L):
            for b in range(a + 1, L):
                if pattern[a] != pattern[b]:
                    continue
                present = [i for i in range(J) if M[i, a]]
                i0 = present[0]
                if all(
                    all(
                        (v[off + i * L + a] - v[off + i * L + b]) - (v[off + i0 * L + a] - v[off + i0 * L + b]) == 0
                        for v in basis
                    )
                    for i in present[1:]
                ):
                    out.append((a, b))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--template", default="weight-8", choices=list(P.TEMPLATES))
    ap.add_argument("--budget", type=int, default=3000)
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--disjoint", action="store_true", help="use pairings with no pair repeated per row or column")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    MX, MZ = P.masks(args.template)
    rng = random.Random(args.seed)
    good = []
    t0 = time.time()
    for k in range(args.budget):
        pairings = P.random_pairings_disjoint(MX, MZ, rng) if args.disjoint else P.random_pairings(MX, MZ, rng)
        basis = P.rational_nullspace(P.pairing_equations(MX, pairings), 2 * MX.size)
        if not forced_equal_pairs(MX, MZ, basis):
            good.append({"pairings": {f"{i},{j}": p for (i, j), p in pairings.items()}, "nullity": len(basis)})
        if (k + 1) % 1000 == 0:
            print(
                f"{args.template}: {k + 1} pairings, {len(good)} non-degenerate [{time.time() - t0:.0f}s]", flush=True
            )
    out = args.out or os.path.join(os.path.dirname(os.path.abspath(__file__)), f"pairings-{args.template}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(good, f)
    print(f"{args.template}: {len(good)} non-degenerate pairings of {args.budget} -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
