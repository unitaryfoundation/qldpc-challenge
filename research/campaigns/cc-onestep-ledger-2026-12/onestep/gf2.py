"""Bit-vector helpers: a check is an int whose bit i is qubit i."""


def bits(support):
    v = 0
    for q in support:
        v |= 1 << q
    return v


def wt(v):
    return bin(v).count("1")


def support(v):
    return [q for q in range(v.bit_length()) if v >> q & 1]


def drop(v, q):
    """Delete qubit q and shift the higher qubits down by one."""
    return (v & ((1 << q) - 1)) | ((v >> (q + 1)) << q)


def rank(rows):
    basis, r = {}, 0
    for row in rows:
        v = row
        while v:
            h = v.bit_length() - 1
            if h not in basis:
                basis[h] = v
                r += 1
                break
            v ^= basis[h]
    return r


def refine(n, X, Z):
    """Colour classes of qubits and rows on the Tanner graph (1-dimensional Weisfeiler-Leman).

    Moves in one automorphism orbit give equivalent children, and every orbit lies inside one class, so
    one move per qubit class is a lower bound on the orbit-deduplicated queue.
    """
    qcol, xcol, zcol = [0] * n, [1] * len(X), [2] * len(Z)
    qnb = [[] for _ in range(n)]
    xnb, znb = [], []
    for i, g in enumerate(X):
        sup = support(g)
        xnb.append(sup)
        for q in sup:
            qnb[q].append(("x", i))
    for i, g in enumerate(Z):
        sup = support(g)
        znb.append(sup)
        for q in sup:
            qnb[q].append(("z", i))
    seen = -1
    for _ in range(50):
        sig = {}
        nq = [
            sig.setdefault(("q", qcol[q], tuple(sorted((xcol if t == "x" else zcol)[i] for t, i in qnb[q]))), len(sig))
            for q in range(n)
        ]
        nx = [sig.setdefault(("x", xcol[i], tuple(sorted(qcol[q] for q in xnb[i]))), len(sig)) for i in range(len(X))]
        nz = [sig.setdefault(("z", zcol[i], tuple(sorted(qcol[q] for q in znb[i]))), len(sig)) for i in range(len(Z))]
        qcol, xcol, zcol = nq, nx, nz
        if len(sig) == seen:
            break
        seen = len(sig)
    return qcol, xcol, zcol
