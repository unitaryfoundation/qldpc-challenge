"""Symplectic group-algebra (SGA) codes from arXiv:2612.29199.

Base matrices H_X, H_Z in F_2[G]^{J x L} lift to the commuting stabilizer
check matrix

    H = (B(H_X) | B(H_Z)),   n = L |G| qubits, m = J |G| checks,

with B the right-regular representation [B(g)]_{h,k} = delta_{k, h g}.
The lifted checks commute iff H_X H_Z^* + H_Z H_X^* = 0 in F_2[G]^{J x J},
where (.)^* is the group-algebra antipode g -> g^{-1}.

Two commuting families are sampled here:

* right-Q: pick per column a sparse element Q_l that is self-adjoint
  (Q_l^* = Q_l) and arbitrary row entries a_{i,l}, then set
  b_{i,l} = a_{i,l} Q_l.  Then a b^* + b a^* = a Q^* a^* + a Q a^* = 0 and
  the same holds for every row pair, so every sample commutes.
* independently self-commuting columns: a_{i,l}, b_{i,l} sampled freely and
  kept only when a_{i,l} b_{i,l}^* = b_{i,l} a_{i,l}^* per column and row.

Distances are searched with research/kit/pauli_ris.py (Pauli weight, exact
logical check in verify/heuristic_distance.py).  Nothing here is a proof;
weights are upper bounds.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (os.path.join(_HERE, "kit"), os.path.join(_HERE, "..", "verify")):
    if p not in sys.path:
        sys.path.insert(0, p)

import group_algebra as GA  # noqa: E402
import pauli_ris  # noqa: E402


# ----------------------------------------------------------------------
#  Group tables
# ----------------------------------------------------------------------
def inv_table(mul):
    N = mul.shape[0]
    inv = np.zeros(N, dtype=np.int64)
    for g in range(N):
        inv[g] = int(np.nonzero(mul[g] == 0)[0][0])
    return inv


def presentation_group(n_m, q_mul, action):
    """Group G = C_m rtimes Q with elements index = m*j + i = x^i t_j.

    action(j) in {+1,-1,...} is the multiplier of x^i under conjugation by t_j.
    """
    m, M = n_m, len(action)
    N = m * M
    mul = np.zeros((N, N), dtype=np.int64)
    for j in range(M):
        aj = action[j]
        for i in range(m):
            for k in range(M):
                kk = q_mul(j, k)
                for a in range(m):
                    mul[j * m + i, k * m + a] = kk * m + ((i + aj * a) % m)
    return mul


def s3_table():
    # (1, r, r^2, s, sr, sr^2) with r^3=s^2=1, srs=r^-1
    P = [(0, 0), (1, 0), (2, 0), (0, 1), (1, 1), (2, 1)]
    return lambda j, k: P.index(((P[j][0] + (-1 if P[j][1] else 1) * P[k][0]) % 3, (P[j][1] + P[k][1]) % 2))


def groups(max_order=120):
    """Return a catalogue of small finite groups as (label, mul, is_nonabelian)."""
    out = []

    def add(label, mul, nonab):
        if mul.shape[0] <= max_order:
            out.append((label, np.asarray(mul, dtype=np.int64), nonab))

    orders = [*range(2, 29), 30, *range(32, 37), 38, 39, 40, 42, 44, 45, 46, *range(48, 53), *range(54, 59), 60]
    orders += [63, 64, 65, 66, 68, 70, 72, 74, 76, 78, 80, 84, 90, 92, 95, 96, 100, 105, 110, 114, 115, 120]
    for n in orders:
        mul, _ = GA.cyclic_product(n)
        add(f"Z{n}", mul, False)
    for a, b in [
        (2, 2),
        (2, 3),
        (2, 4),
        (2, 5),
        (2, 6),
        (2, 7),
        (2, 8),
        (2, 9),
        (2, 10),
        (2, 12),
        (3, 3),
        (3, 4),
        (3, 5),
        (3, 6),
        (3, 7),
        (3, 8),
        (4, 4),
        (4, 5),
        (4, 6),
        (5, 5),
        (5, 6),
        (6, 6),
    ]:
        if a * b <= max_order:
            mul, _ = GA.cyclic_product(a, b)
            add(f"Z{a}xZ{b}", mul, False)
    # non-abelian
    mul, _ = GA.dihedral(3)
    add("D3=S3", mul, True)
    mul, _ = GA.sym(3)
    add("S3b", mul, True)
    for n in [4, 5, 6, 7, 8, 9, 10, 12, 14, 15, 16, 17, 19, 20, 21, 23, 24, 25]:
        mul, _ = GA.dihedral(n)
        add(f"D{n}", mul, True)
    add("A4", GA.alt(4)[0], True)
    add("S4", GA.sym(4)[0], True)
    mul, _ = GA.cyclic_product(2, 2)
    # metacyclic C_l1 x| C_l2
    for l1, l2, q in [
        (5, 4, 2),
        (5, 4, 4),
        (7, 3, 2),
        (7, 3, 4),
        (17, 4, 16),
        (17, 4, 4),
        (13, 3, 3),
        (13, 4, 5),
        (11, 5, 3),
        (9, 2, 8),
        (9, 4, 8),
        (15, 4, 4),
        (15, 4, 11),
    ]:
        if l1 * l2 <= max_order and pow(q, l2, l1) == 1:
            mul, _ = GA.metacyclic(l1, l2, q)
            add(f"C{l1}:{q}C{l2}", mul, True)
    # direct products with S3 / Z2 / Z3
    s3 = s3_table()
    M6 = 6
    for order in [2, 3, 4, 5, 6]:
        mul, _ = GA.cyclic_product(order)
        N1, N2 = mul.shape[0], M6
        prod = np.zeros((N1 * N2, N1 * N2), dtype=np.int64)
        for a in range(N1):
            for b in range(N2):
                for c in range(N1):
                    for d in range(N2):
                        prod[a * N2 + b, c * N2 + d] = int(mul[a, c]) * N2 + s3(b, d)
        add(f"Z{order}xS3", prod, True)
    # C17 : C4, C19 : C4 etc. already from metacyclic above
    # dedup by table hash
    seen = set()
    uniq = []
    for label, mul, nonab in out:
        key = mul.tobytes()
        if key in seen:
            continue
        seen.add(key)
        uniq.append((label, mul, nonab))
    return uniq


# ----------------------------------------------------------------------
#  Group algebra (supports are frozensets of group indices)
# ----------------------------------------------------------------------
def poly_mul(u, v, mul):
    out = set()
    for g in u:
        for h in v:
            k = int(mul[g, h])
            if k in out:
                out.remove(k)
            else:
                out.add(k)
    return frozenset(out)


def poly_star(u, inv):
    return frozenset(int(inv[g]) for g in u)


def alg_commutes(HX, HZ, mul):
    """H_X H_Z^* + H_Z H_X^* == 0 in F_2[G]^{J x J}."""
    inv = inv_table(mul)
    J, L = len(HX), len(HX[0])
    for i in range(J):
        for j in range(J):
            acc = set()
            for col in range(L):
                # a_{i,col} b_{j,col}^* + b_{i,col} a_{j,col}^*
                for u, v in ((HX[i][col], HZ[j][col]), (HZ[i][col], HX[j][col])):
                    for g in u:
                        for h in v:
                            acc.symmetric_difference_update({int(mul[g, inv[h]])})
            if acc:
                return False
    return True


def lift(HX, HZ, mul):
    """Return (A, B), the X and Z halves of H = (B(H_X) | B(H_Z)), each J|G| x L|G|."""
    J, L = len(HX), len(HX[0])
    N = mul.shape[0]
    A = np.zeros((J * N, L * N), dtype=np.uint8)
    B = np.zeros((J * N, L * N), dtype=np.uint8)
    for i in range(J):
        for col in range(L):
            for g in HX[i][col]:
                for h in range(N):
                    A[i * N + h, col * N + int(mul[h, g])] ^= 1
            for g in HZ[i][col]:
                for h in range(N):
                    B[i * N + h, col * N + int(mul[h, g])] ^= 1
    return A.astype(np.int8), B.astype(np.int8)


def rank2(M):
    M = np.asarray(M, dtype=np.uint8).copy() % 2
    r = 0
    m, n = M.shape
    for c in range(n):
        piv = np.nonzero(M[r:, c])[0]
        if len(piv) == 0:
            continue
        p = r + int(piv[0])
        M[[r, p]] = M[[p, r]]
        col = M[:, c].copy()
        col[r] = 0
        rows = np.nonzero(col)[0]
        if len(rows):
            M[rows] ^= M[r]
        r += 1
        if r == m:
            break
    return r


# ----------------------------------------------------------------------
#  Sampling
# ----------------------------------------------------------------------
def _random_self_adjoint(rng, N, inv, max_w=2):
    """Random self-adjoint element of F_2[G] (support closed under g -> g^-1)."""
    if rng.random() < 0.35:
        return frozenset()
    if rng.random() < 0.55 or max_w == 1:
        # monomial involution (identity or order 2)
        invs = [g for g in range(N) if inv[g] == g]
        return frozenset([int(rng.choice(invs))])
    g = int(rng.integers(N))
    return frozenset({g, int(inv[g])}) if inv[g] != g else frozenset([g])


def _random_element(rng, N, max_w=2):
    r = rng.random()
    if r < 0.4:
        return frozenset()
    if r < 0.8 or max_w == 1:
        return frozenset([int(rng.integers(N))])
    g, h = int(rng.integers(N)), int(rng.integers(N))
    while h == g:
        h = int(rng.integers(N))
    return frozenset([g, h])


def sample_right_q(rng, mul, J, L, max_entry_w=2, q_max_w=2):
    """One commuting base matrix: b_{i,col} = a_{i,col} * Q_l with Q_l^* = Q_l."""
    N = mul.shape[0]
    inv = inv_table(mul)
    HX = [[frozenset() for _ in range(L)] for _ in range(J)]
    HZ = [[frozenset() for _ in range(L)] for _ in range(J)]
    for col in range(L):
        Q = _random_self_adjoint(rng, N, inv, q_max_w)
        for i in range(J):
            a = _random_element(rng, N, max_entry_w)
            HX[i][col] = a
            HZ[i][col] = poly_mul(a, Q, mul)
    return HX, HZ


def base_weight(HX, HZ):
    """Row weights per base row: sum_l |supp(a_il) union supp(b_il)|."""
    J, L = len(HX), len(HX[0])
    return [sum(len(HX[i][col] | HZ[i][col]) for col in range(L)) for i in range(J)]


def code_from_base(HX, HZ, mul):
    A, B = lift(HX, HZ, mul)
    n = A.shape[1]
    k = n - rank2(np.concatenate([A, B], axis=1))
    w = int((A | B).sum(axis=1).max()) if A.shape[0] else 0
    return A, B, n, k, w


def search_group(mul, J, L, w, samples, rng, seen_params, log=None):
    """Sample base matrices with all base-row weights equal to w; return records."""
    found = []
    tries = 0
    accepted = 0
    max_tries = samples * 200
    while accepted < samples and tries < max_tries:
        tries += 1
        HX, HZ = sample_right_q(rng, mul, J, L, max_entry_w=2, q_max_w=2)
        bw = base_weight(HX, HZ)
        if max(bw) > w or min(bw) < w:
            continue
        accepted += 1
        A, B, n, k, ww = code_from_base(HX, HZ, mul)
        if k <= 0:
            continue
        rec = (n, k, ww, HX, HZ, A, B)
        found.append(rec)
        if log:
            log(f"  sample {accepted}: n={n} k={k} w={ww}")
    return found


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--groups", default="all")
    ap.add_argument("--shapes", default="1x2,1x3,2x3,2x4")
    ap.add_argument("--weights", default="4,5,6,7,8")
    ap.add_argument("--order-min", type=int, default=2)
    ap.add_argument("--order-max", type=int, default=80)
    ap.add_argument("--samples", type=int, default=300)
    ap.add_argument("--trials", type=int, default=3000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--top", type=int, default=30)
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args(argv)

    if args.selftest:
        mul4, _ = GA.cyclic_product(4)
        HX = [[frozenset({0, 1}), frozenset(), frozenset({0})], [frozenset(), frozenset({1}), frozenset({1})]]
        HZ = [[frozenset({1}), frozenset({1}), frozenset({0, 1})], [frozenset({0, 1}), frozenset(), frozenset({3})]]
        assert alg_commutes(HX, HZ, mul4)
        A, B, n, k, w = code_from_base(HX, HZ, mul4)
        print(f"Z4 example: n={n} k={k} w={w}")
        assert (n, k, w) == (12, 4, 5), (n, k, w)
        mul6 = presentation_group(3, lambda j, k: (j + k) % 2, [1, -1])  # S3 = C3 : C2
        # paper's S3 example indexed (1,r,r^2,s,sr,sr^2): our presentation_group is x^i t_j
        # with i in C3, j in C2 => 1,r,r^2,s,sr,sr^2 exactly

        def el(*xs):
            return frozenset(xs)

        HX = [[el(0, 4), el(0), el(1)], [el(0), el(3), el(3)]]
        HZ = [[el(3), el(3), el(3)], [el(1), el(1, 3), el(3)]]
        # map indices: presentation index = 3*j+i, elements (1,r,r^2,s,sr,sr^2)
        # so s=index3, sr=index4, rs? the paper uses r+s, etc. Build from names:
        # names -> index: 1:0, r:1, r^2:2, s:3, sr:4, sr^2:5
        HX = [
            [frozenset({1, 3}), frozenset({0}), frozenset({1})],
            [frozenset({0}), frozenset({3}), frozenset({4})],
        ]  # r+s, 1, r ; 1, s, rs (rs = sr^2? check)
        HZ = [
            [frozenset({3}), frozenset({3}), frozenset({3})],
            [frozenset({1}), frozenset({1, 3}), frozenset({3})],
        ]  # s,s,s ; r, r+s, s
        print("S3 algcomm", alg_commutes(HX, HZ, mul6))
        A, B, n, k, w = code_from_base(HX, HZ, mul6)
        print(f"S3 example: n={n} k={k} w={w}")
        return 0

    rng = np.random.default_rng(args.seed)
    gs = groups(args.order_max)
    if args.groups != "all":
        keep = set(args.groups.split(","))
        gs = [g for g in gs if g[0] in keep]
    shapes = [tuple(int(x) for x in s.split("x")) for s in args.shapes.split(",")]
    weights = [int(x) for x in args.weights.split(",")]
    results = []
    for label, mul, nonab in gs:
        N = mul.shape[0]
        for J, L in shapes:
            n = L * N
            if n < 12 or n > 500:
                continue
            for w in weights:
                recs = search_group(mul, J, L, w, args.samples, rng, set(), log=None)
                # dedupe by (n,k,w) keep one each
                by_param = {}
                for rec in recs:
                    nn, k, ww = rec[0], rec[1], rec[2]
                    if ww != w:
                        continue
                    if (nn, k, ww) not in by_param:
                        by_param[(nn, k, ww)] = rec
                for (nn, k, ww), rec in by_param.items():
                    A, B = rec[5], rec[6]
                    if k <= 0:
                        continue
                    r = pauli_ris.search(A, B, args.trials, seed=args.seed + 1)
                    if r["weight"] is None:
                        continue
                    d = int(r["weight"])
                    results.append(
                        {
                            "group": label,
                            "nonabelian": bool(nonab),
                            "J": J,
                            "L": L,
                            "w": ww,
                            "n": nn,
                            "k": k,
                            "d": d,
                            "kd2_over_n": k * d * d / nn,
                            "trials": args.trials,
                        }
                    )
                    print(f"{label} {J}x{L} w={ww}: [[{nn},{k},{d}]] trials={args.trials}", flush=True)
    results.sort(key=lambda r: -r["kd2_over_n"])
    for r in results[: args.top]:
        print(r)
    if args.json_out:
        with open(args.json_out, "w") as f:
            json.dump(results, f, indent=1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
