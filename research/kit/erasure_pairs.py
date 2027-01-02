"""Exact conditional pair-loss histogram for small codes (research only)."""

import itertools

import numpy as np
from erasure import _column_rank, _columns, _mat, kernel_basis


def pair_loss_histogram(kind, M1, M2, erased=()):
    """Count unordered pairs of surviving qubits by final logical Pauli dimension.

    The initial erased set stays fixed; bin 0 is correctable. Bin j counts
    pairs whose final erased set supports j independent binary logical Pauli
    classes (not j lost logical qubits). Only occupied bins are returned.
    This exact diagnostic enumerates pairs and is intended for small codes.
    """
    M1, M2 = _mat(M1), _mat(M2)
    n = M1.shape[1]
    if kind not in ("CSS", "stabilizer") or M2.shape[1] != n:
        raise ValueError("invalid code kind or check matrix widths")
    if kind == "stabilizer" and M1.shape != M2.shape:
        raise ValueError("stabilizer halves must have identical shapes")
    lost = set()
    for q in erased:
        if isinstance(q, (bool, np.bool_)) or not isinstance(q, (int, np.integer)) or not 0 <= q < n or q in lost:
            raise ValueError("erased must contain distinct integer indices in range")
        lost.add(int(q))

    # The kernel checks annihilate the stabilizer row space. On erased
    # coordinates, their rank minus the commutation-check rank is the
    # dimension of supported logical Pauli classes.
    if kind == "CSS":
        parts = [(M2, kernel_basis(M1)), (M1, kernel_basis(M2))]
    else:
        parts = [(np.concatenate([M2, M1], axis=1), kernel_basis(np.concatenate([M1, M2], axis=1)))]
    packed = [(_columns(checks), _columns(kernel)) for checks, kernel in parts]
    counts = {}
    for pair in itertools.combinations(sorted(set(range(n)) - lost), 2):
        E = sorted(lost.union(pair))
        if kind == "stabilizer":
            E += [q + n for q in E]
        j = sum(_column_rank([k[q] for q in E]) - _column_rank([c[q] for q in E]) for c, k in packed)
        counts[j] = counts.get(j, 0) + 1
    return dict(sorted(counts.items()))
