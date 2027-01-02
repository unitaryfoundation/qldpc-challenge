"""Bounded sparse-signature sweep for two-block n-adic CSS codes (Construction C).

Samples signatures a, b of fixed weights in F_2[Z_n^ell], sets
c = b^vee and d = a^vee (arXiv:2612.24801, Construction C), which guarantees
H_X H_Z^T = 0, and screens the resulting [[2*n^ell, k, ^d]] CSS codes against a
board checkout with ``frontier.novelty``.

Run inside a checkout that has the accelerator built (``make fast``) so ``gf2`` uses the fast C rank.

    python research/nadic_sweep.py --n 5 --ell 2 --samples 500 --trials 150 \
        --codes-dir codes --json-out research/out/nadic.json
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
for p in (os.path.join(ROOT, "research", "kit"), os.path.join(ROOT, "verify")):
    if p not in sys.path:
        sys.path.insert(0, p)

import does_it_advance as D  # noqa: E402
import frontier  # noqa: E402
import gf2  # noqa: E402
from surrogate import distance_rand  # noqa: E402


def digits(x, n, ell):
    out = []
    for _ in range(ell):
        out.append(x % n)
        x //= n
    return out


def from_digits(ds, n):
    v = 0
    for d in reversed(ds):
        v = v * n + d
    return v


def tables(n, ell):
    N = n**ell
    digs = [digits(x, n, ell) for x in range(N)]
    add = np.empty((N, N), dtype=np.int32)
    for x in range(N):
        dx = digs[x]
        for y in range(N):
            dy = digs[y]
            add[x, y] = from_digits([(dx[i] + dy[i]) % n for i in range(ell)], n)
    neg = np.array(
        [from_digits([(-a) % n for a in digs[x]], n) for x in range(N)],
        dtype=np.int32,
    )
    return add, neg


def build_css(add, neg, sa, sb):
    N = add.shape[0]
    va = np.zeros(N, dtype=np.int8)
    vb = np.zeros(N, dtype=np.int8)
    va[np.asarray(sa, dtype=np.int64)] = 1
    vb[np.asarray(sb, dtype=np.int64)] = 1
    vc = vb[neg]
    vd = va[neg]
    HX = np.concatenate([va[add], vb[add]], axis=1)
    HZ = np.concatenate([vc[add], vd[add]], axis=1)
    return HX, HZ


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, required=True, help="odd n")
    ap.add_argument("--ell", type=int, default=2)
    ap.add_argument("--samples", type=int, default=200)
    ap.add_argument("--wa", type=int, default=4)
    ap.add_argument("--wb", type=int, default=4)
    ap.add_argument("--trials", type=int, default=150)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--min-k", type=int, default=1)
    ap.add_argument("--codes-dir", default=os.path.join(ROOT, "codes"))
    ap.add_argument("--json-out", default="")
    args = ap.parse_args()
    if args.n % 2 == 0:
        raise SystemExit("Construction C requires odd n")

    board = D.load_board(args.codes_dir)
    add, neg = tables(args.n, args.ell)
    N = add.shape[0]
    qubits = 2 * N
    # Each parity-check row of [M_a | M_b] has weight |a| + |b|.
    w = args.wa + args.wb
    rng = np.random.default_rng(args.seed)
    t0 = time.time()
    tested = 0
    hits = []
    kvals = []

    for i in range(args.samples):
        sa = sorted(int(x) for x in rng.choice(N, args.wa, replace=False))
        sb = sorted(int(x) for x in rng.choice(N, args.wb, replace=False))
        HX, HZ = build_css(add, neg, sa, sb)
        rx, rz = gf2.rank(HX), gf2.rank(HZ)
        k = qubits - rx - rz
        if k < args.min_k:
            continue
        kvals.append(k)
        d = distance_rand(HX, HZ, trials=args.trials, seed=args.seed + i, backend="fast")
        tested += 1
        row = D.candidate_row(qubits, k, d, w, "CSS", "unrestricted")
        nov = frontier.novelty(row, board)
        if nov["board_advancing"] and not nov["ties"]:
            hit = {
                "n": qubits,
                "k": k,
                "d": d,
                "w": w,
                "ell": args.ell,
                "model_n": args.n,
                "wa": args.wa,
                "wb": args.wb,
                "sa": sa,
                "sb": sb,
                "advances_by": nov["advances_by"],
                "d_only_gain": nov["d_only_gain"],
                "d_only_peers": nov["d_only_peers"],
            }
            hits.append(hit)
            print("HIT", json.dumps(hit), flush=True)
        if (i + 1) % 50 == 0:
            print(
                f"  [{i + 1}/{args.samples}] tested={tested} "
                f"kmax={max(kvals) if kvals else None} hits={len(hits)} "
                f"elapsed={time.time() - t0:.1f}s",
                flush=True,
            )

    print(
        f"done n={args.n} ell={args.ell} qubits={qubits} w={w} "
        f"samples={args.samples} tested={tested} "
        f"kmin/med/max={min(kvals) if kvals else None}/"
        f"{int(np.median(kvals)) if kvals else None}/"
        f"{max(kvals) if kvals else None} hits={len(hits)} "
        f"elapsed={time.time() - t0:.1f}s",
        flush=True,
    )
    if args.json_out:
        with open(args.json_out, "w") as f:
            json.dump(
                {
                    "n": args.n,
                    "ell": args.ell,
                    "qubits": qubits,
                    "w": w,
                    "wa": args.wa,
                    "wb": args.wb,
                    "samples": args.samples,
                    "tested": tested,
                    "seed": args.seed,
                    "trials": args.trials,
                    "hits": hits,
                },
                f,
                indent=1,
            )


if __name__ == "__main__":
    main()
