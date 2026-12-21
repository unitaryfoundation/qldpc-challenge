"""Two-block n-adic CSS codes (arXiv:2612.24801, Construction C).

For odd n and ell >= 1, an n-adic matrix M_v of size N=n^ell has entries
(M_v)[x,y] = v[(x+y) coordinatewise mod n].  Construction C sets
H_X=[M_a | M_b], H_Z=[M_c | M_d] with c=b^vee (negated coordinates) and
d=a^vee, which makes H_X H_Z^T = 0 over F_2.

The three explicit n=5, ell=2 (N=25, blocklength 50) instances from
Example 1 are rebuilt below.  Run
``python research/nadic_css.py --selftest`` to check orthogonality, ranks,
k and check weight.
"""
from __future__ import annotations

import argparse
import numpy as np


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


def nadic_matrix(support, n, ell):
    N = n ** ell
    digs = [digits(x, n, ell) for x in range(N)]
    v = np.zeros(N, dtype=np.int8)
    for s in support:
        v[s] = 1
    M = np.zeros((N, N), dtype=np.int8)
    for x in range(N):
        dx = digs[x]
        for y in range(N):
            dy = digs[y]
            z = from_digits([(dx[i] + dy[i]) % n for i in range(ell)], n)
            M[x, y] = v[z]
    return M


def vee_matrix(support, n, ell):
    """M_{v^vee}, where v^vee[x] = v[-x coordinatewise mod n]."""
    N = n ** ell
    neg = []
    for s in support:
        neg.append(from_digits([(-a) % n for a in digits(s, n, ell)], n))
    return nadic_matrix(neg, n, ell)


def gf2_rank(M):
    A = np.array(M, dtype=np.uint8) & 1
    rows, cols = A.shape
    r = 0
    for c in range(cols):
        nz = np.flatnonzero(A[r:, c])
        if not len(nz):
            continue
        p = r + int(nz[0])
        if p != r:
            A[[r, p]] = A[[p, r]]
        mask = A[r + 1:, c].astype(bool)
        if mask.any():
            A[r + 1:][mask] ^= A[r]
        r += 1
        if r == rows:
            break
    return r


# (expected n,k,d, supp(a), supp(b), supp(c), supp(d))
CONSTRUCTION_C_N5_L2 = [
    (50, 2, 9,
     {0, 5, 11, 20}, {0, 1, 4, 24}, {0, 1, 4, 6}, {0, 5, 19, 20}),
    (50, 8, 8,
     {1, 2, 3, 4, 5}, {0, 4, 6, 12, 23}, {0, 1, 7, 18, 24}, {1, 2, 3, 4, 20}),
    (50, 16, 6,
     {0, 6, 12, 19, 23}, {0, 6, 14, 18, 22}, {0, 8, 12, 16, 24},
     {0, 7, 11, 18, 24}),
]


def build_css(sa, sb, sc, sd, n, ell):
    HX = np.concatenate([nadic_matrix(sa, n, ell), nadic_matrix(sb, n, ell)], axis=1)
    HZ = np.concatenate([nadic_matrix(sc, n, ell), nadic_matrix(sd, n, ell)], axis=1)
    return HX, HZ


def selftest():
    ok = True
    n, ell = 5, 2
    for exp_n, exp_k, d, sa, sb, sc, sd in CONSTRUCTION_C_N5_L2:
        HX, HZ = build_css(sa, sb, sc, sd, n, ell)
        # Construction C expects sc = sb^vee, sd = sa^vee; the explicit
        # signatures obey this.
        orth = int((HX @ HZ.T % 2).sum())
        kk = HX.shape[1] - gf2_rank(HX) - gf2_rank(HZ)
        w = max(int(HX.sum(1).max()), int(HZ.sum(1).max()))
        good = orth == 0 and kk == exp_k
        ok &= good
        print(f"[[{exp_n},{exp_k},{d}]] w={w}: rankX={gf2_rank(HX)} "
              f"rankZ={gf2_rank(HZ)} k={kk} orth={orth} "
              f"{'OK' if good else 'FAIL'}")
    if not ok:
        raise SystemExit(1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        selftest()
    else:
        ap.print_help()
