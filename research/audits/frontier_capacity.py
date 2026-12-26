#!/usr/bin/env python3
"""How many codes can sit on the board's Pareto frontier at once.

The board accepts a code only when no entry of its track cell is at least as
good on n, k, d and w (``verify/check_frontier.py``, ``holds``). The ceiling is
therefore the number of *mutually nondominated* codes over everything that can
exist, not the number of admissible (n, k, d, w) points.

``--board`` measures the live board with that same rule. Without it, the script
counts the ceiling on the (n, k) grid the board allows (n <= 700 at check
weight <= 32; n <= 1000 at weight <= 8 and d <= 40), two ways:

* **necessary**: ``d <= min(Singleton, Hamming)``, the most any code of that
  size and rate may have (``research/kit/bounds.py``, ``singleton_max_d`` and
  ``hamming_max_d``);
* **achievable**: ``d <=`` the Gilbert-Varshamov reference, the distance a
  random code of that size and rate reaches (``research/kit/bounds.py``,
  ``gv_reference``).

Each (n, k) contributes its strongest point, at the lightest check weight the
floor audit's rescue/projection condition admits
(``research/audits/floor_audit.py``, ``exclusion``). The maximal elements of the
point set are swept with a Fenwick tree over (k, w); ``--check`` compares the
sweep with brute-force dominance for n <= 40.

``--alpha`` scales the achievable distance by a fraction, to model codes whose
distance falls short of Gilbert-Varshamov (the board's sparse codes reach a
median 0.55 of it).

Each cell's point pairs its strongest distance with the *lightest* admissible
check weight, a pair no code realises: a CSS code whose generators all have
weight <= 2 has distance <= 2, and the board carries no weight-2 entry. The
pair inflates the point but not the count, because the frontier keeps the
smallest n at each (k, d) level and the weight only picks the representative.
``--floor`` raises every cell's weight to at least that value, deleting the
phantom low-weight points; the count moves under 10% from floor 2 to floor 8.

    python research/audits/frontier_capacity.py --check
    python research/audits/frontier_capacity.py --alpha 0.4 0.5 0.7 0.9 1.0
    python research/audits/frontier_capacity.py --alpha 0.5 1.0 --floor 4
    python research/audits/frontier_capacity.py --board --hist
"""

import argparse
import bisect
import json
import os
import sys
from collections import Counter
from math import comb, isqrt

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "research", "audits"))
sys.path.insert(0, os.path.join(ROOT, "verify"))

import check_frontier as CF  # noqa: E402
import floor_audit as FA  # noqa: E402

BASE_MAX_N = 700  # beyond this the board caps check weight and distance
MAX_N = 1000
EXT_W = 8
EXT_D = 40
MAXW = 32  # the verifier's check-weight cap
TRACKS = ("CSS", "stabilizer")


def ceil_div(a, b):
    return -(-a // b)


def exclusion_ok(track, n, k, w):
    """Report whether a check weight w point is not excluded by the floor audit.

    CSS uses the floor audit's rescue and projection arguments unchanged; a
    stabilizer code with m = n - k generators of weight <= w touches at most
    m*w qubits, so a qubit no check touches has d = 1 and the point needs
    m*w >= n.
    """
    if track == "CSS":
        return FA.exclusion(n, k, w) is None
    m = n - k
    if k < 1 or m <= 1:
        return False
    return m * w >= n


def distance_tables(max_n):
    """Return (gv, hamming) keyed by m = n - k, both read from the same prefix sums.

    ``gv[track][n][m]`` is the largest d with ``sum_{j < d} C(n, j) <= 2^(m/2)``
    for CSS (each classical side carries redundancy m/2) and
    ``sum_{j < d} C(n, j) 3^j <= 2^m`` for a stabilizer code. ``hamming[n][m]``
    is the Hamming ceiling read at radius ``t = floor((d - 1) / 2)``.
    """
    gv = {track: [None] * (max_n + 1) for track in TRACKS}
    hamming = [None] * (max_n + 1)
    for n in range(2, max_n + 1):
        s_css = [0] * (n + 2)
        s_stab = [0] * (n + 2)
        for d in range(1, n + 2):
            s_css[d] = s_css[d - 1] + comb(n, d - 1)
            s_stab[d] = s_stab[d - 1] + comb(n, d - 1) * 3 ** (d - 1)
        gc = [1] * (n + 1)
        gs = [1] * (n + 1)
        hm = [0] * (n + 1)
        for m in range(1, n):
            gc[m] = max(1, bisect.bisect_right(s_css, isqrt(1 << m)) - 1)
            gs[m] = max(1, bisect.bisect_right(s_stab, 1 << m) - 1)
            hm[m] = 2 * (bisect.bisect_right(s_stab, 1 << m) - 2) + 2
        gv["CSS"][n] = gc
        gv["stabilizer"][n] = gs
        hamming[n] = hm
    return gv, hamming


class FenwickMax:
    """A prefix-max Fenwick tree; index MAX_N - k + 1 turns 'k >= k0' into a prefix."""

    def __init__(self, size):
        self.size = size
        self.tree = [0] * (size + 1)

    def update(self, i, value):
        while i <= self.size:
            self.tree[i] = max(self.tree[i], value)
            i += i & -i

    def query(self, i):
        best = 0
        while i > 0:
            best = max(best, self.tree[i])
            i -= i & -i
        return best


def frontier(pts):
    """Return the maximal elements of pts under n'<=n, k'>=k, d'>=d, w'<=w."""
    ordered = sorted(pts, key=lambda p: (p[0], -p[1], -p[2], p[3]))
    trees = {}
    maximal = []
    for n, k, d, w in ordered:
        held = False
        for ww in range(2, w + 1):
            tree = trees.get(ww)
            if tree is not None and tree.query(MAX_N - k + 1) >= d:
                held = True
                break
        if not held:
            maximal.append((n, k, d, w))
            trees.setdefault(w, FenwickMax(MAX_N)).update(MAX_N - k + 1, d)
    return maximal


def brute_frontier(pts):
    """Return the maximal elements of pts by all-pairs dominance."""
    return [
        a
        for a in pts
        if not any(b is not a and b[0] <= a[0] and b[1] >= a[1] and b[2] >= a[2] and b[3] <= a[3] for b in pts)
    ]


def build(track, distance, max_n=MAX_N, floor=2):
    """Return the strongest point of every surviving (n, k), at its lightest check weight.

    ``floor`` raises the weight to at least that value, to drop the phantom
    low-weight points the distance ceiling cannot be realised at.
    """
    pts = []
    for n in range(2, max_n + 1):
        w_cap = MAXW if n <= BASE_MAX_N else EXT_W
        for k in range(1, n):
            d = distance(track, n, k)
            if d < 2:
                continue
            if n > BASE_MAX_N and d > EXT_D:
                d = EXT_D
            for w in range(2, w_cap + 1):
                if exclusion_ok(track, n, k, w):
                    pts.append((n, k, d, max(w, floor)))
                    break
    return pts


def board_rows():
    """Return the live board's frontier rows with d >= 2, via the gate's own parser."""
    codes = os.path.join(ROOT, "codes")
    rows = []
    for name in sorted(os.listdir(codes)):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(codes, name), encoding="utf-8") as f:
                doc = json.load(f)
            row = CF.row_of(doc, name[:-5])
        except Exception:
            continue
        if row["d"] >= 2:
            rows.append(row)
    return rows


def cell_frontier(rows):
    """Return the nondominated rows under the gate's own ``holds`` rule, per code type."""
    weight_order, local_order = CF._WEIGHT_ORDER, CF._LOCAL_ORDER
    kept = []
    for track in TRACKS:
        entries = sorted((r for r in rows if r["code_type"] == track), key=lambda r: r["n"])
        trees = {}
        for r in entries:
            wa, la, w = weight_order[r["weight_class"]], local_order[r["locality_class"]], r["w"]
            held = False
            for wc in range(wa + 1):
                for lc in range(la + 1):
                    for ww in range(2, w + 1):
                        tree = trees.get((wc, lc, ww))
                        if tree is not None and tree.query(MAX_N - r["k"] + 1) >= r["d"]:
                            held = True
                            break
                    if held:
                        break
                if held:
                    break
            if not held:
                kept.append(r)
                trees.setdefault((wa, la, w), FenwickMax(MAX_N)).update(MAX_N - r["k"] + 1, r["d"])
    return kept


def report_board(hist):
    rows = board_rows()
    front = cell_frontier(rows)
    raw = []
    for track in TRACKS:
        raw += frontier([(r["n"], r["k"], r["d"], r["w"]) for r in rows if r["code_type"] == track])
    cells = {(n, k) for n, k, _, _ in raw}
    per_cell = Counter((n, k) for n, k, _, _ in raw)
    print(f"board entries with d >= 2:              {len(rows):,}")
    print(f"nondominated (the gate's holds rule):   {len(front):,}")
    print(
        f"superseded by another entry:            {len(rows) - len(front):,}"
        f"   ratio {len(rows) / max(1, len(front)):.2f}"
    )
    print(f"raw frontier points (n, k, d, w):       {len(raw):,}")
    print(
        f"distinct (n, k) on the raw frontier:    {len(cells):,}   max records at one (n, k) {max(per_cell.values())}"
    )
    print("nondominated by code_type:", dict(Counter(r["code_type"] for r in front)))
    print("nondominated by weight class:", dict(sorted(Counter(r["weight_class"] for r in front).items())))
    if hist:
        buckets = Counter(min(d, 50) // 10 * 10 for _, _, d, _ in raw)
        print("raw frontier d-buckets:", dict(sorted(buckets.items())))


def report_model(alphas, check, hist, floor=2):
    gv, hamming = distance_tables(MAX_N)

    def necessary(track, n, k):
        m = n - k
        return min(hamming[n][m], m // 2 + 1)

    def achievable(alpha):
        def distance(track, n, k):
            return min(int(alpha * gv[track][n][n - k]), (n - k) // 2 + 1)

        return distance

    models = [("necessary min(Singleton,Hamming)", None)]
    for alpha in alphas:
        models.append((f"achievable alpha={alpha:g}", alpha))

    print(f"{'model':32} {'CSS cells':>10} {'CSS front':>10} {'stab cells':>11} {'stab front':>11} {'TOTAL front':>12}")
    for label, alpha in models:
        distance = necessary if alpha is None else achievable(alpha)
        cells, fronts, buckets = {}, {}, Counter()
        for track in TRACKS:
            pts = build(track, distance, floor=floor)
            cells[track] = len(pts)
            maximal = frontier(pts)
            fronts[track] = len(maximal)
            if hist and alpha is not None:
                buckets.update(min(d, 60) // 10 * 10 for _, _, d, _ in maximal)
        total = fronts["CSS"] + fronts["stabilizer"]
        print(
            f"{label:32} {cells['CSS']:>10,} {fronts['CSS']:>10,} "
            f"{cells['stabilizer']:>11,} {fronts['stabilizer']:>11,} {total:>12,}"
        )
        if hist and alpha is not None:
            print(f"    frontier d-buckets (10s, top bucket 60+): {dict(sorted(buckets.items()))}")

    if check:
        for track in TRACKS:
            pts = build(track, necessary, max_n=40, floor=floor)
            fast, slow = frontier(pts), brute_frontier(pts)
            print(
                f"check n<=40 {track}: points={len(pts)} fenwick={len(fast)} brute={len(slow)} "
                f"agree={set(fast) == set(slow)}"
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--alpha",
        type=float,
        nargs="*",
        default=[1.0],
        help="fractions of the Gilbert-Varshamov distance to test (default 1.0)",
    )
    parser.add_argument("--check", action="store_true", help="compare the sweep with brute force for n <= 40")
    parser.add_argument("--board", action="store_true", help="measure the live board instead of the model")
    parser.add_argument(
        "--floor", type=int, default=2, help="raise every cell's check weight to at least this (default 2)"
    )
    parser.add_argument("--hist", action="store_true", help="also print a distance breakdown")
    args = parser.parse_args()

    if args.board:
        report_board(args.hist)
    else:
        report_model(args.alpha, args.check, args.hist, floor=args.floor)


if __name__ == "__main__":
    main()
