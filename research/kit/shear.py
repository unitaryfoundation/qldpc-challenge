"""Sparse diagonal-Clifford shear search (Kuehnke--Eisert, arXiv:2612.16818).

A diagonal Clifford with symmetric GF(2) matrix ``M`` (Lemma 31 / Example 27
of the paper) acts on a CSS code by

    X-checks  x  ->  (x, Mx)      (pure-X stabilizers gain a Z part)
    Z-checks  z  ->  (0, z)       (pure-Z stabilizers unchanged)

Pure-Z logicals are unchanged, so the sheared distance is at most ``d_Z``;
a random dense ``M`` lifts the distance to any ``t <= d_Z`` satisfying the
Lemma-31 union bound

    sum_{w<t} C(n, w) 3^w < 2^{r_X},

but a dense ``M`` has check weight ~n and is inadmissible on this board.
This module searches for a *sparse* ``M`` by greedy repair (the method that
produced ``codes/576-298-11.json`` from ``codes/576-298-6.json`` in 5 rounds,
see ``notes/576-298-11.md``): repeatedly find the lightest logical of the
sheared code with the gf2_fast accelerator on the symplectic doubling, and
toggle the off-diagonal edge ``(p, q)`` with ``p`` in the logical's X-support
that breaks that representative at minimum check-weight cost. Diagonal
($S$) flips never move ``Mx`` outside ``supp x`` and do not work; only
off-diagonal CZ edges are toggled.

A sheared child of a board entry is a block-Clifford image of its parent:
declare ``provenance.clifford_relabel_of`` (TRACKS.md) and claim only the
distance the search actually witnesses -- the pure-Z weight is an upper
bound on the child's distance, not a promise the shear reaches it.
"""

import math
import os
import sys

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
_VERIFY = os.path.join(_ROOT, "verify")
if _VERIFY not in sys.path:
    sys.path.insert(0, _VERIFY)

import heuristic_distance as hd  # noqa: E402


def lemma31_margin(n, t, r):
    """log2 of the Lemma-31 union-bound sum minus ``r`` (negative = feasible).

    ``r`` is the rank of the check matrix on the side being sheared
    (``r_X`` for the (x, Mx) shear above). A random dense shear reaches
    distance ``t`` only when this margin is negative.
    """
    if t <= 1:
        return -float(r)
    terms = [
        (math.lgamma(n + 1) - math.lgamma(w + 1) - math.lgamma(n - w + 1)) / math.log(2.0)
        + w * math.log2(3.0)
        for w in range(1, t)
    ]
    mx = max(terms)
    return mx + math.log2(sum(2.0 ** (x - mx) for x in terms)) - r


def shear_generators(HX, HZ, M):
    """Return (A, B) with S = (A | B) the sheared stabilizer generators."""
    HX = np.asarray(HX, dtype=np.int8) % 2
    HZ = np.asarray(HZ, dtype=np.int8) % 2
    M = np.asarray(M, dtype=np.int8) % 2
    A = np.vstack([HX, np.zeros_like(HZ)])
    B = np.vstack([(HX @ M) % 2, HZ])
    return A.astype(np.int8), B.astype(np.int8)


def max_check_weight(A, B):
    """Max Pauli weight over the rows of S = (A | B)."""
    if A.shape[0] == 0:
        return 0
    return int(((A | B).sum(axis=1)).max())


def find_lightest(A, B, trials=4000, seed=0):
    """Lightest logical Pauli found by the accelerator on the doubling.

    Returns ``(weight, v)`` with ``v`` a validated (x | z) 2n-vector, or
    ``(None, None)``. The accelerator searches the doubled CSS code by
    Hamming weight (an upper bound on Pauli weight); its proposal is mapped
    back and validated with the pinned python stack, exactly as in
    ``heuristic_distance._estimate_stabilizer``.
    """
    n = A.shape[1]
    if hd._fast is None:  # pragma: no cover - accelerator is built in this repo
        return hd.ris_min_pauli_logical(A, B, trials, seed)
    HX2, HZ2 = hd.doubled_matrices(A, B)
    d_fast, side, sup = hd._fast.distance_rand_witness(HX2, HZ2, int(trials), int(seed), 8, 8)
    if d_fast is None or side not in ("X", "Z") or sup is None:
        return None, None
    v = np.zeros(2 * n, dtype=np.int8)
    v[list(sup)] = 1
    v = hd._pauli_from_doubled(v, side, n)
    if not hd.valid_pauli_logical(v, A, B):
        return None, None
    return int(hd.pauli_weight_rows(v[None, :], n)[0]), v


def _supports(H):
    return [set(int(q) for q in np.nonzero(row)[0]) for row in H]


def greedy_shear(HX, HZ, target, *, w_cap=32, trials=4000, rounds=100, seed=0, verbose=False):
    """Greedy sparse shear lifting the light side toward ``target``.

    Returns ``(M, history, ok)``: ``M`` the symmetric GF(2) shear matrix,
    ``history`` a list of ``(round, lightest_found, edge_or_None)``, and
    ``ok`` whether the lightest logical found reached ``target`` (found, not
    proven: the caller still owes the code the usual gate search).
    """
    HX = np.asarray(HX, dtype=np.int8) % 2
    HZ = np.asarray(HZ, dtype=np.int8) % 2
    n = HX.shape[1]
    M = np.zeros((n, n), dtype=np.int8)
    x_supps = _supports(HX)
    col_rows = [[] for _ in range(n)]
    for i, s in enumerate(x_supps):
        for q in s:
            col_rows[q].append(i)
    col_has = np.fromiter((len(c) > 0 for c in col_rows), dtype=bool, count=n)

    history = []
    ok = False
    for rnd in range(rounds):
        A, B = shear_generators(HX, HZ, M)
        w, v = find_lightest(A, B, trials=trials, seed=seed + rnd)
        edges = int(M.sum() // 2)
        history.append((rnd, w, edges))
        if verbose:
            print(f"round {rnd}: lightest={w} edges={edges}", flush=True)
        if w is None or w >= target:
            ok = w is not None
            break
        x = v[:n]
        z = v[n:]
        supp_x = [int(q) for q in np.nonzero(x)[0]]
        if not supp_x:
            # A pure-Z logical: the shear cannot touch it, target unreachable.
            if verbose:
                print("lightest logical is pure-Z; shear cannot lift it", flush=True)
            break
        union_xz = set(supp_x) | set(int(q) for q in np.nonzero(z)[0])
        zpart = _supports(B[: HX.shape[0]])
        cur_max = max_check_weight(A, B)

        best = None  # (growth, -new_max, -increase, p, q)
        for p in supp_x:
            for q in range(n):
                if q in union_xz or not col_has[q]:
                    continue
                # Toggling (p, q) adds e_q to Mx for this logical (growth +1)
                # and changes check row i by x_i[p] e_q + x_i[q] e_p.
                new_max = cur_max
                increase = 0
                feasible = True
                for i in set(col_rows[p]) | set(col_rows[q]):
                    zs = set(zpart[i])
                    if p in x_supps[i]:
                        zs ^= {q}
                    if q in x_supps[i]:
                        zs ^= {p}
                    new_w = len(x_supps[i] | zs)
                    if new_w > w_cap:
                        feasible = False
                        break
                    increase += max(0, new_w - len(x_supps[i] | zpart[i]))
                    new_max = max(new_max, new_w)
                if not feasible:
                    continue
                cand = (1, -new_max, -increase, -p, -q)
                if best is None or cand > best[0]:
                    best = (cand, p, q)
        if best is None:
            if verbose:
                print("no feasible edge under the weight cap", flush=True)
            break
        _, p, q = best
        M[p, q] ^= 1
        M[q, p] ^= 1
        if verbose:
            print(f"  toggle CZ({p}, {q})", flush=True)
    return M, history, ok
