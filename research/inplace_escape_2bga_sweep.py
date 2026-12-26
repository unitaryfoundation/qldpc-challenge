"""Bounded seed sweep for two-block group-algebra (2BGA) codes.

Uses the G = C_m (x or semidirect) C_r and C_m x S_3 multiplication tables
from arXiv:2612.29389 (Table 1 conventions, rebuilt in
``research/inplace_escape_2bga.py``).  For abelian groups two arbitrary
supports a, b give H_X H_Z^T = AB + BA = 0 over F_2; for the non-abelian
groups a support is accepted only when every quotient coset has even parity,
which is the parity condition that makes H_X H_Z^T vanish.

Samples sparse supports of fixed total check weight w = |a| + |b|, screens
the resulting CSS code against a board checkout with ``frontier.novelty``,
and records survivors as JSON.  Run inside a checkout with the accelerator
built (``make fast``).

    python research/inplace_escape_2bga_sweep.py --samples 100 --trials 300 \
        --weight-a 2 --weight-b 4 --codes-dir codes \
        --json-out research/out/bga_w6.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (HERE, os.path.join(ROOT, "research", "kit"), os.path.join(ROOT, "verify")):
    if p not in sys.path:
        sys.path.insert(0, p)

import does_it_advance as D  # noqa: E402
import frontier  # noqa: E402
import inplace_escape_2bga as IE  # noqa: E402
from css import compute_k  # noqa: E402
from surrogate import distance_rand  # noqa: E402


def prep(exp):
    n, k, d, name, m, r, mul_pair, sa, sb = exp
    elems = [(i, j) for j in range(r) for i in range(m)]
    idx = {p: q for q, p in enumerate(elems)}
    order = len(elems)
    table = np.array(
        [[idx[mul_pair(elems[g], elems[h])] for h in range(order)] for g in range(order)],
        dtype=np.int32,
    )
    inv = np.array([int(np.where(table[g] == 0)[0][0]) for g in range(order)], dtype=np.int32)
    return name, m, r, n, table, inv


def build_fast(table, inv, sa, sb):
    N = table.shape[0]
    a = np.zeros(N, dtype=np.int8)
    b = np.zeros(N, dtype=np.int8)
    a[np.asarray(list(sa), dtype=np.int64)] = 1
    b[np.asarray(list(sb), dtype=np.int64)] = 1
    A = a[table[:, inv].T]
    B = b[table[inv, :]]
    return np.concatenate([A, B], axis=1), np.concatenate([B.T, A.T], axis=1)


def sample_uniform(rng, m, r, wt):
    return sorted(j * m + int(i) for j, i in (divmod(int(x), m) for x in rng.choice(m * r, wt, replace=False)))


def sample_parity(rng, m, r, wt):
    if wt % 2:
        return None
    counts = np.zeros(r, dtype=int)
    for _ in range(wt // 2):
        counts[int(rng.integers(r))] += 2
    s = []
    for j, c in enumerate(counts):
        if c > m:
            return None
        if c:
            s += [j * m + int(x) for x in rng.choice(m, size=int(c), replace=False)]
    return sorted(s)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--samples", type=int, default=100)
    ap.add_argument("--trials", type=int, default=300)
    ap.add_argument("--weight-a", type=int, default=2)
    ap.add_argument("--weight-b", type=int, default=4)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--min-k", type=int, default=1)
    ap.add_argument("--mode", choices=("random", "neighbor"), default="random")
    ap.add_argument("--groups", default="", help="comma-separated group-name substrings")
    ap.add_argument("--codes-dir", default=os.path.join(ROOT, "codes"))
    ap.add_argument("--json-out", default="")
    args = ap.parse_args()

    board = D.load_board(args.codes_dir)
    rng = np.random.default_rng(args.seed)
    w = args.weight_a + args.weight_b
    if args.mode == "neighbor":
        w = 10
    wanted = [g for g in args.groups.split(",") if g]
    t0 = time.time()
    hits = []
    per_group = {}

    for exp in IE.INSTANCES:
        name, m, r, n, table, inv = prep(exp)
        if wanted and not any(g in exp[3] for g in wanted):
            continue
        abelian = "rtimes" not in name and "S_3" not in name
        base_sa, base_sb = sorted(exp[7]), sorted(exp[8])
        w = len(base_sa) + len(base_sb) if args.mode == "neighbor" else args.weight_a + args.weight_b
        tested = 0
        kvals = []
        g_hits = 0
        for i in range(args.samples):
            if args.mode == "neighbor":
                sa, sb = list(base_sa), list(base_sb)
                target = sa if rng.integers(2) == 0 else sb
                pos = int(rng.integers(len(target)))
                old = target[pos]
                pool = [x for x in range(m * r) if x not in target]
                if not abelian:
                    j = old // m
                    pool = [x for x in pool if x // m == j]
                if not pool:
                    continue
                target[pos] = int(rng.choice(pool))
                sa, sb = sorted(sa), sorted(sb)
            elif abelian:
                sa = sample_uniform(rng, m, r, args.weight_a)
                sb = sample_uniform(rng, m, r, args.weight_b)
            else:
                sa = sample_parity(rng, m, r, args.weight_a)
                sb = sample_parity(rng, m, r, args.weight_b)
                if sa is None or sb is None:
                    continue
            HX, HZ = build_fast(table, inv, sa, sb)
            if (HX @ HZ.T % 2).any():
                continue
            k = compute_k(HX, HZ)
            if k < args.min_k:
                continue
            d = distance_rand(HX, HZ, trials=args.trials, seed=args.seed * 100003 + i, backend="fast")
            tested += 1
            kvals.append(k)
            row = D.candidate_row(n, k, d, w, "CSS", "unrestricted")
            nov = frontier.novelty(row, board)
            if nov["board_advancing"] and not nov["ties"]:
                g_hits += 1
                hit = {
                    "n": n,
                    "k": k,
                    "d": d,
                    "w": w,
                    "group": name,
                    "weight_a": args.weight_a,
                    "weight_b": args.weight_b,
                    "sa": sa,
                    "sb": sb,
                    "advances_by": nov["advances_by"],
                    "d_only_gain": nov["d_only_gain"],
                    "d_only_peers": nov["d_only_peers"],
                }
                hits.append(hit)
                print("HIT", json.dumps(hit), flush=True)
        per_group[name] = {
            "tested": tested,
            "kmin": min(kvals) if kvals else None,
            "kmax": max(kvals) if kvals else None,
            "hits": g_hits,
        }
        print(
            f"{name} n={n} w={w} tested={tested} "
            f"kmin/max={per_group[name]['kmin']}/{per_group[name]['kmax']} "
            f"hits={g_hits} elapsed={time.time() - t0:.1f}s",
            flush=True,
        )

    print(
        f"done w={w} wa/wb={args.weight_a}/{args.weight_b} samples={args.samples} "
        f"hits={len(hits)} elapsed={time.time() - t0:.1f}s",
        flush=True,
    )
    if args.json_out:
        with open(args.json_out, "w") as f:
            json.dump(
                {
                    "mode": args.mode,
                    "w": w,
                    "weight_a": args.weight_a,
                    "weight_b": args.weight_b,
                    "samples": args.samples,
                    "trials": args.trials,
                    "seed": args.seed,
                    "groups": per_group,
                    "hits": hits,
                },
                f,
                indent=1,
            )


if __name__ == "__main__":
    main()
