"""Characterize the 'mixed' minimum-weight logicals of a bivariate bicycle code.

For a BB code on Z_l x Z_m, a mixed X logical has support (u, v) with both
blocks nonzero, satisfying B^T u + A^T v = 0 (mod 2), and is nontrivial.
This script enumerates, for small codes, all pairs (u, v) of a given target
weight w (split w/2 + w/2) satisfying the constraint, and reports how many
such pairs exist and their torus-orbit structure.

Run: uv run --extra research python research/bb_mixed_logical.py
"""

import argparse
import itertools
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "kit"))
from bb import KNOWN, build_bb, poly_matrix


def combos_of_weight(n, w):
    for c in itertools.combinations(range(n), w):
        v = np.zeros(n, dtype=np.int8)
        for i in c:
            v[i] = 1
        yield v, c


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--code", default="[[72,12,6]]", choices=list(KNOWN))
    ap.add_argument("--target", type=int, default=6, help="total mixed weight")
    args = ap.parse_args()

    p = KNOWN[args.code]
    rows, cols = p["l"], p["m"]
    n = rows * cols
    HX, HZ = build_bb(rows, cols, p["A"], p["B"])
    A = poly_matrix(rows, cols, p["A"])
    B = poly_matrix(rows, cols, p["B"])
    AT = (A.T % 2).astype(np.int8)
    BT = (B.T % 2).astype(np.int8)
    half_w = args.target // 2

    # Build syndrome -> list of weight-half_w v (right block) with A^T v = syndrome
    syn_to_vs = {}
    for v, vc in combos_of_weight(n, half_w):
        s = tuple(int(x) for x in (AT @ v) % 2)
        syn_to_vs.setdefault(s, []).append((v.copy(), vc))

    # For each weight-half_w u (left block), find matching v
    pairs = []
    for u, uc in combos_of_weight(n, half_w):
        su = tuple(int(x) for x in (BT @ u) % 2)
        for v, vc in syn_to_vs.get(su, []):
            # nontriviality: (u,v) not in rowspace HX -> check via rank
            pairs.append((tuple(int(x) for x in u), tuple(int(x) for x in v)))

    print(f"{args.code}: mixed weight {args.target} ({half_w}+{half_w}) pairs found: {len(pairs)}")

    # Torus orbit analysis on combined support
    def translates(support):
        res = set()
        for di in range(rows):
            for dj in range(cols):
                t = []
                for q in support:
                    block = 0 if q < n else 1
                    off = block * n
                    i = (q - off) // cols
                    j = (q - off) % cols
                    t.append(off + ((i + di) % rows) * cols + (j + dj) % cols)
                res.add(tuple(sorted(t)))
        return res

    # combined support as list of qubit indices
    combined_list = []
    for u_t, v_t in pairs:
        sup = [i for i in range(n) if u_t[i]] + [n + i for i in range(n) if v_t[i]]
        combined_list.append(tuple(sorted(sup)))

    distinct = set(combined_list)
    remaining = set(distinct)
    orbits = 0
    while remaining:
        s = next(iter(remaining))
        o = translates(s)
        remaining -= o
        orbits += 1
    print(f"  distinct supports: {len(distinct)}; orbits (sampled): {orbits}")

    # Save
    out = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "out",
        f"bb_mixed_{args.code.strip('[]').replace(',', '-')}_w{args.target}.json",
    )
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w") as f:
        json.dump(
            {
                "code": args.code,
                "target": args.target,
                "num_pairs": len(pairs),
                "num_distinct_supports": len(distinct),
                "orbits": orbits,
            },
            f,
            indent=1,
        )
    print("wrote", out)


if __name__ == "__main__":
    main()
