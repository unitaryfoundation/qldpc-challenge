"""Amplifier-swapped level map: tensor product of CSS chain complexes.

General level map of arXiv:2612.02151 / arXiv:2610.02137 with the amplifier
(a repetition code, k_A = d_A = 1) replaced by a small CSS amplifier
A = X_A -> Q_A -> Z_A.  Output complex = C (x) A truncated to degrees 1,2,3:

    X-checks = X (x) Q_A  +  Q (x) X_A
    qubits   = X (x) Z_A  +  Q (x) Q_A  +  Z (x) X_A
    Z-checks = Q (x) Z_A  +  Z (x) Q_A

n' = n_A n + r_1 m_Z + r_2 m_X, k' = k_A k, d' >= d_A d.  With the all-ones
amplifier (r_1 = r_2 = 1, k_A = n_A - 2, d_A = 2) the heaviest row has weight
max(w_C + 1, n_A + max_q deg_C(q)); n_A <= 7 stays in weight 8 for light rows.

Qubit numbering: central (q,a) at q*n_A+a, t-block (z,x_A) at n*n_A + z*r1 + xa,
s-block (x,z_A) after the t-block.
"""

import numpy as np


def light_basis(rows, n, trials=40, seed=0):
    """Independent GF(2) row basis, biased toward low row weight."""
    import random

    masks = []
    seen = set()
    for r in rows:
        m = sum(1 << int(i) for i in r)
        if m and m not in seen:
            seen.add(m)
            masks.append(m)

    def eliminate(order):
        basis = []
        out = []
        for m in order:
            v = m
            for b, pivot in basis:
                if (v >> pivot) & 1:
                    v ^= b
            if v:
                pivot = v.bit_length() - 1
                basis.append((v, pivot))
                basis.sort(key=lambda t: -t[1])
                out.append(v)
        return out

    def score(basis):
        return (max((v.bit_count() for v in basis), default=0),
                sum(v.bit_count() for v in basis))

    # If the distinct rows are already independent, keep them verbatim.
    rank = len(eliminate(masks))
    best = masks if rank == len(masks) else eliminate(masks)
    if rank != len(masks):
        rng = random.Random(seed)
        for _ in range(trials):
            order = masks[:]
            rng.shuffle(order)
            cand = eliminate(order)
            if score(cand) < score(best):
                best = cand
    return [[i for i in range(n) if (v >> i) & 1] for v in best]


def build_amp(HX, HZ, amplifier=None, n_A=6):
    """Return (HX_out, HZ_out, mapping) for base HX, HZ and an amplifier.

    ``amplifier``: dict with HX, HZ (row lists on n_A qubits), n_A, k_A, d_A.
    Defaults to the all-ones [[n_A, n_A-2, 2]] amplifier.
    """
    if amplifier is None:
        amplifier = {"HX": [list(range(n_A))], "HZ": [list(range(n_A))],
                     "n_A": n_A, "k_A": n_A - 2, "d_A": 2}
    n_A = amplifier["n_A"]
    A_X = amplifier["HX"]
    A_Z = amplifier["HZ"]
    r1, r2 = len(A_X), len(A_Z)
    acol_X = [[] for _ in range(n_A)]
    acol_Z = [[] for _ in range(n_A)]
    for i, row in enumerate(A_X):
        for a in row:
            acol_X[a].append(i)
    for i, row in enumerate(A_Z):
        for a in row:
            acol_Z[a].append(i)

    n = max(max(r) for r in list(HX) + list(HZ)) + 1
    X = light_basis(HX, n)
    Z = light_basis(HZ, n)
    m_X, m_Z = len(X), len(Z)
    sets_X = [set(r) for r in X]
    sets_Z = [set(r) for r in Z]
    col_X = [[] for _ in range(n)]
    col_Z = [[] for _ in range(n)]
    for i, s in enumerate(sets_X):
        for q in s:
            col_X[q].append(i)
    for i, s in enumerate(sets_Z):
        for q in s:
            col_Z[q].append(i)

    nq = n * n_A
    off_t = nq
    off_s = nq + m_Z * r1
    N = nq + m_Z * r1 + m_X * r2

    hx = []
    for x, s in enumerate(sets_X):
        for a in range(n_A):
            row = [off_s + x * r2 + za for za in acol_Z[a]]
            row += [q * n_A + a for q in sorted(s)]
            hx.append(row)
    for q in range(n):
        for xa in range(r1):
            row = [off_t + z * r1 + xa for z in sorted(col_Z[q])]
            row += [q * n_A + a for a in range(n_A)]
            hx.append(row)

    hz = []
    for z, s in enumerate(sets_Z):
        for a in range(n_A):
            row = [off_t + z * r1 + xa for xa in acol_X[a]]
            row += [q * n_A + a for q in sorted(s)]
            hz.append(row)
    for q in range(n):
        for za in range(r2):
            row = [off_s + x * r2 + za for x in sorted(col_X[q])]
            row += [q * n_A + a for a in range(n_A)]
            hz.append(row)

    mapping = dict(n=n, n_A=n_A, m_X=m_X, m_Z=m_Z, N=N, r1=r1, r2=r2,
                   off_t=off_t, off_s=off_s, X=X, Z=Z, amplifier=amplifier)
    return hx, hz, mapping


def lift_witness(support, mapping, a_pair=(0, 1)):
    """Lift a base logical support by tensoring with a weight-2 amplifier logical."""
    n_A = mapping["n_A"]
    a, b = a_pair
    return [q * n_A + t for q in sorted(support) for t in (a, b)]


def build_from_base(base, n_A=6):
    """Recipe constructor: amplify a committed board entry ``codes/<base>.json``."""
    import json
    import os

    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    with open(os.path.join(root, "codes", base + ".json")) as fh:
        doc = json.load(fh)
    hx, hz, mp = build_amp(doc["checks"]["X"], doc["checks"]["Z"], n_A=n_A)
    return to_array(hx, mp["N"]), to_array(hz, mp["N"])


def to_array(rows, n):
    A = np.zeros((len(rows), n), dtype=np.uint8)
    for i, row in enumerate(rows):
        for j in row:
            A[i, j] = 1
    return A
