"""Non-Abelian two-block group-algebra (2BGA) targets with in-place escape.

Builds the parity-check matrices of the selected 2BGA targets in Table 1 of
arXiv:2612.29389 ("High-fidelity in-place preparation of logical states in
qLDPC codes for universal computation").

Conventions from the paper: each of the two blocks is indexed by a finite
group G of order |G|.  Here for C_m (x or semidirect) C_r the group index is
m*j+i for x^i t_j, so the total blocklength is n = 2*m*r.  Given seeds a,b
in F_2[G], the checks indexed by g have supports
(ag, gb) for X and (gb*, a*g) for Z.  Equivalently, with A[g,h]=a[h g^-1],
B[g,h]=b[g^-1 h], H_X=[A|B] and H_Z=[B^T|A^T].

Run ``python research/inplace_escape_2bga.py --selftest`` to rebuild all
eight explicit table entries and check their parameters.
"""
from __future__ import annotations

import argparse
import numpy as np


def _cyclic_cyclic(m, r):
    """C_m x C_r (indices (i,j) representing x^i t_j)."""
    return lambda g, h: ((g[0] + h[0]) % m, (g[1] + h[1]) % r)


def _cyclic_semidirect_power(m, r, exponent):
    """C_m rtimes C_r in the pair representation with t_j x t_j^-1 = x^(exp^j)."""
    factors = [pow(exponent, j, m) for j in range(r)]

    def mul(g, h):
        i, j = g
        k, l = h
        return ((i + factors[j] * k) % m, (j + l) % r)

    return mul


def _s3_mul(g, h):
    """S_3 multiplication on indices 0..5 for (1,r,r^2,s,sr,sr^2)."""
    a, b = g % 3, g // 3
    c, d = h % 3, h // 3
    # (r^a s^b)(r^c s^d) = r^(a + (-1)^b c) s^(b+d)
    return ((a + (c if b == 0 else -c)) % 3) + 3 * ((b + d) % 2)


def _cyclic_s3(m):
    """C_m x S_3 (indices (i,j) with j in 0..5)."""
    return lambda g, h: ((g[0] + h[0]) % m, _s3_mul(g[1], h[1]))


# (n, k, d, group name, m, r, group multiplication, supp(a), supp(b))
INSTANCES = [
    (42, 6, 7, "C_7 x C_3", 7, 3, _cyclic_cyclic(7, 3),
     {8, 12, 15, 17}, {8, 9, 18, 19}),
    (136, 8, 12, "C_17 rtimes C_4", 17, 4,
     _cyclic_semidirect_power(17, 4, -1),
     {1, 16}, {1, 6, 9, 15, 18, 33, 34, 41}),
    (170, 10, 17, "C_17 x C_5", 17, 5, _cyclic_cyclic(17, 5),
     {0, 5, 17, 18, 37, 50}, {1, 16, 25, 30}),
    (190, 10, 19, "C_19 x C_5", 19, 5, _cyclic_cyclic(19, 5),
     {5, 14, 58, 75}, {47, 48, 63, 70, 78, 93}),
    (228, 12, 19, "C_19 x S_3", 19, 6, _cyclic_s3(19),
     {9, 10, 26, 31, 81, 90}, {1, 18, 27, 30}),
    (92, 4, 13, "C_23 x C_2", 23, 2, _cyclic_cyclic(23, 2),
     {0, 1}, {0, 3, 28, 31, 33, 40}),
    (184, 8, 19, "C_23 x C_4", 23, 4, _cyclic_cyclic(23, 4),
     {0, 1}, {0, 13, 26, 32, 47, 49}),
    (230, 10, 23, "C_23 x C_5", 23, 5, _cyclic_cyclic(23, 5),
     {0, 1}, {0, 10, 30, 38, 48, 61, 72, 78}),
]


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


def build_instance(n, k, d, name, m, r, mul_pair, sa, sb):
    """Return (HX, HZ) for one 2BGA instance."""
    assert n == 2 * m * r, (n, m, r)
    elems = [(i, j) for j in range(r) for i in range(m)]
    idx = {p: q for q, p in enumerate(elems)}
    order = len(elems)

    table = [[0] * order for _ in range(order)]
    for g in range(order):
        for h in range(order):
            table[g][h] = idx[mul_pair(elems[g], elems[h])]
    inv = [0] * order
    for g in range(order):
        for h in range(order):
            if table[g][h] == 0:
                inv[g] = h
                break

    a = np.zeros(order, dtype=np.int8)
    b = np.zeros(order, dtype=np.int8)
    for s in sa:
        a[s] = 1
    for s in sb:
        b[s] = 1

    A = np.zeros((order, order), dtype=np.int8)
    B = np.zeros((order, order), dtype=np.int8)
    for g in range(order):
        gi = inv[g]
        for h in range(order):
            A[g, h] = a[table[h][gi]]
            B[g, h] = b[table[gi][h]]
    return np.concatenate([A, B], axis=1), np.concatenate([B.T, A.T], axis=1)


def selftest():
    ok = True
    for n, k, d, name, m, r, mul_pair, sa, sb in INSTANCES:
        HX, HZ = build_instance(n, k, d, name, m, r, mul_pair, sa, sb)
        orth = int((HX @ HZ.T % 2).sum())
        rx, rz = gf2_rank(HX), gf2_rank(HZ)
        kk = n - rx - rz
        w = max(int(HX.sum(1).max()), int(HZ.sum(1).max()))
        good = orth == 0 and kk == k
        ok &= good
        print(f"[[{n},{k},{d}]] {name}: rankX={rx} rankZ={rz} k={kk} "
              f"w={w} orth={orth} {'OK' if good else 'FAIL'}")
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
