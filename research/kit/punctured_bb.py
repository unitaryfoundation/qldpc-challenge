"""Punctured bivariate-bicycle (BB) codes (arXiv:2612.11514).

The construction of Pecorari and Pupillo, "Ultra-high-rate qLDPC codes with
static qubits".

An ordinary BB code on Z_l x Z_m has l*m XX-type and l*m ZZ-type stabilizers,
one per label (i, j). Puncturing keeps only the rows whose first label i is in
``kept_rows`` (the same set for both types) and switches the rest off: their
ancillas are removed while all data qubits stay. Each switched-off stabilizer
that is independent of the kept ones frees one logical qubit and remains a
weight-w logical operator, which caps the distance at the check weight
``w = len(A_terms) + len(B_terms)``. The kept rows are independent for most
draws, in which case ``k = 2*l*m - 2*len(kept_rows)*m`` exactly.

``contiguous(l, J)`` and ``symmetric(l, J, p)`` give the two kept-row patterns
the paper defines: rows 0..J-1, and J rows spread periodically with p repeats
around the l values of i (requires p to divide both l and J).

Returns ``(HX, HZ)`` as int8 arrays of shape (J*m, 2*l*m). CSS commutation is
automatic: deleting rows cannot break it. Every qubit must stay covered by at
least one kept stabilizer of each type -- ``coverage_ok`` checks that, since a
drop makes an error undetectable (the verifier refuses such a code).
"""

import numpy as np
from bb import poly_matrix
from gf2 import in_rowspace


def contiguous(l, J):  # noqa: E741
    return list(range(J))


def symmetric(l, J, p):  # noqa: E741
    """J kept rows repeating p times around l; p must divide l and J.

    The paper's pattern: the first J/p consecutive rows, repeated at spacing
    l/p -- e.g. (l=6, J=4, p=2) gives {0,1,3,4} and (l=8, J=6, p=2) gives
    {0,1,2,4,5,6}, the two symmetric examples of arXiv:2612.11514.
    """
    if l % p or J % p:
        raise ValueError(f"p={p} must divide both l={l} and J={J}")
    rows = {(b + t * (l // p)) % l for b in range(J // p) for t in range(p)}
    if len(rows) != J:
        raise ValueError(f"pattern collapsed to {len(rows)} rows for l={l}, J={J}, p={p}")
    return sorted(rows)


def build_punctured_bb(l, m, A_terms, B_terms, kept_rows):  # noqa: E741
    """Punctured BB code: only the rows with first label i in kept_rows remain.

    ``kept_rows`` is a list of first-coordinate values in 0..l-1, applied to
    both the XX- and the ZZ-type rows. Row (i, j) of A acts on qubits
    (i+a, j+b) of the first half, so its row index in the full check matrix is
    i*m + j.
    """
    A = poly_matrix(l, m, A_terms)
    B = poly_matrix(l, m, B_terms)
    full_X = np.concatenate([A, B], axis=1).astype(np.int8)
    full_Z = np.concatenate([B.T, A.T], axis=1).astype(np.int8)
    rows = [i * m + j for i in kept_rows for j in range(m)]
    HX = full_X[rows, :]
    HZ = full_Z[rows, :]
    if ((HX.astype(np.int64) @ HZ.T) % 2).any():
        raise ValueError("constructed checks do not commute")
    return HX, HZ


def coverage_ok(l, m, A_terms, B_terms, kept_rows):  # noqa: E741
    """Every data qubit must sit in at least one kept stabilizer of each type.

    A qubit (i, j) of the first half is covered by an XX row labelled
    (i-a, j-b) whenever (a, b) is a term of A and i-a is kept, and by a ZZ row
    (i+c, j+d) whenever (c, d) is a term of B and i+c is kept. The second half
    mirrors this with the roles of A and B exchanged. The condition factors
    over j, so this checks it per first coordinate.
    """
    ka = {a for a, _ in A_terms}
    kb = {c for c, _ in B_terms}
    keep = set(kept_rows)

    def hit(shifts):
        return any((i + s) % l in keep for s in shifts)

    for i in range(l):
        # first half: X rows at (i-a, .) cover it, Z rows at (i+c, .) cover it
        if not hit({-a for a in ka}) or not hit(set(kb)):
            return False
        # second half: X rows at (i-c, .) cover it, Z rows at (i-a, .) cover it
        if not hit({-c for c in kb}) or not hit(set(ka)):
            return False
    return True


def switched_off_witnesses(l, m, A_terms, B_terms, kept_rows, HX, HZ):  # noqa: E741
    """Return ``(x_support, z_support)``: one switched-off stabilizer per side.

    A switched-off row is a weight-w logical exactly when it commutes with the
    kept checks (automatic here) and is not a product of them (not in the kept
    rowspace). With independent kept rows (``k = n - 2*J*m``) one exists; this
    scans the switched-off rows and returns the first qualifying support per
    side, or ``None`` for a side where every switched-off row is redundant --
    in which case the caller must search for a witness instead.
    """
    A = poly_matrix(l, m, A_terms)
    B = poly_matrix(l, m, B_terms)
    full_X = np.concatenate([A, B], axis=1).astype(np.int8)
    full_Z = np.concatenate([B.T, A.T], axis=1).astype(np.int8)
    keep = set(kept_rows)
    out = []
    for full, M in ((full_X, HX), (full_Z, HZ)):
        found = None
        for i in range(l):
            if i in keep:
                continue
            for j in range(m):
                row = full[i * m + j]
                if not in_rowspace(row, M):
                    found = np.nonzero(row)[0].tolist()
                    break
            if found is not None:
                break
        out.append(found)
    return tuple(out)
