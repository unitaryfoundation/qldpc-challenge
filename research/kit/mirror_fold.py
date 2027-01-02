"""Reversed mirror-fold stabilizer codes from pair-partition CSS parents.

The symplectic halving of a pair-partition CPM CSS code (Lee, Okada, Maskara,
Kasai and Zhou, arXiv:2609.30069) produces a *non-CSS* stabilizer code at half
the length. The mirror form used by the board's reversed-fold entries writes
the generators directly: for a ``J x L`` array of shifts over ``Z_P``, the
generator ``(i, r)`` places

    X on  L * bl + ((r + a[i][bl]) mod P)
    Z on  L * bl + ((b[i][bl] - r) mod P)

for ``bl = 0 .. L - 1`` (``None`` in ``a`` or ``b`` drops that block), and
``r = 0 .. P - 1``. A qubit in both parts carries ``Y``. The construction is
the mirror code of Khesin and Lu (arXiv:2603.05496) in the halving
correspondence; its parent is a pair-partition CPM CSS code (Okada and Kasai,
arXiv:2607.14091).

This module builds the generator list, assembles the symplectic matrix
``[X | Z]``, checks the pairwise commutation that makes the generators a
stabilizer code, and reports ``k = n - rank`` over GF(2). It is the generator
form of ``research/build_halved_pp.py``'s ``halve`` (which folds an explicit
CSS parent); the two agree on the same code and either can be used to rebuild a
committed entry. ``research/kit/pair_partition_cpm.py`` builds the CSS side.
"""

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from css import rank  # noqa: E402


def _validate(P, a, b):
    """Check ``P >= 2`` and that ``a`` and ``b`` are equally shaped rectangular arrays."""
    if int(P) < 2:
        raise ValueError(f"P must be >= 2, got {P}")
    if not a or not b:
        raise ValueError("shift arrays must be non-empty")
    L = len(a[0])
    if len(a) != len(b):
        raise ValueError(f"a has {len(a)} rows, b has {len(b)}")
    for name, M in (("a", a), ("b", b)):
        for i, row in enumerate(M):
            if len(row) != L:
                raise ValueError(f"{name} row {i} has {len(row)} cells, expected {L}")
            for c, s in enumerate(row):
                if s is not None and not isinstance(s, (int, np.integer)):
                    raise ValueError(f"{name}[{i}][{c}] is {s!r}, expected int or None")
    return L


def mirror_generators(P, a, b):
    """Return the ``(X, Z)`` qubit-support pairs of the ``J * P`` generators.

    ``a``/``b`` are ``J x L`` arrays of shifts mod ``P`` with ``None`` for an
    absent block; the result matches the committed ``checks['S']`` of a
    reversed-fold entry (a list of ``{"X": [...], "Z": [...]}``).
    """
    P = int(P)
    L = _validate(P, a, b)
    J = len(a)
    out = []
    for i in range(J):
        for r in range(P):
            X = sorted(bl * P + (r + int(a[i][bl])) % P for bl in range(L) if a[i][bl] is not None)
            Z = sorted(bl * P + (int(b[i][bl]) - r) % P for bl in range(L) if b[i][bl] is not None)
            out.append((X, Z))
    return out


def symplectic_matrix(generators, n):
    """Assemble the ``m x 2n`` binary matrix ``[X | Z]`` of the generators."""
    M = np.zeros((len(generators), 2 * int(n)), dtype=np.int8)
    for i, (X, Z) in enumerate(generators):
        for q in X:
            M[i, q] ^= 1
        for q in Z:
            M[i, n + q] ^= 1
    return M


def symplectic_gram(generators, n):
    """Return ``(A B^T + B A^T) mod 2``, the pairwise symplectic inner products.

    All entries zero is exactly the condition that the generators commute and
    so define a stabilizer code.
    """
    M = symplectic_matrix(generators, n)
    A, B = M[:, :n], M[:, n:]
    return (A @ B.T + B @ A.T) % 2


def pairwise_commuting(generators, n):
    """Return ``True`` when every pair of generators commutes symplectically."""
    return not bool(symplectic_gram(generators, n).any())


def parameters(generators, n):
    """Return ``(n, k, rank)`` with ``k = n - rank`` over GF(2)."""
    M = symplectic_matrix(generators, n)
    r = int(rank(M))
    return int(n), int(n) - r, r


def pauli_weight(generators):
    """Return the maximum Pauli weight ``|X union Z|`` over the generators."""
    return max((len(set(X) | set(Z)) for X, Z in generators), default=0)
