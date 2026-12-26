"""Quasi-cyclic protograph CSS codes: the lift and its structure recovery.

A ``J x L`` protograph of shifts over the cyclic group ``Z_m`` lifts to a CSS
code by replacing cell ``(i, c)`` with the circulant permutation matrix of
exponent ``S[i][c]`` over ``Z_m``

    H[i*m + r, c*m + ((r + S[i][c]) mod m)] = 1

and an empty cell with the zero block. The X and Z sides may use different
shift arrays ``S_X`` and ``S_Z``; the CSS condition ``H_X H_Z^T = 0`` is checked
directly.

This is the constructor of the board's quasi-cyclic "self-dual-involution
protograph" entries (for example ``codes/546-234-3.json``, a 4 x 14 lift over
``Z_39`` filed as ``other``), and the inverse direction: :func:`extract_shifts`
and :func:`detect_block_structure` recover ``(m, J, L, S_X, S_Z)`` from a
committed parity-check matrix, so an entry whose note states only its
dimensions can still be rebuilt and checked. The Okada-Kasai pair-partition
rule is the special case of this lift whose shifts satisfy the pairing
equations; the general protograph and its structure recovery are what this
module provides.
"""

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from css import compute_k, rank, verify_css  # noqa: E402


def _validate(m, S):
    """Check ``m >= 2`` and that ``S`` is a rectangular array of ints or None."""
    if int(m) < 2:
        raise ValueError(f"m must be >= 2, got {m}")
    if S is None or len(S) == 0:
        raise ValueError("shift array has no block rows")
    L = len(S[0])
    for i, row in enumerate(S):
        if len(row) != L:
            raise ValueError(f"row {i} has {len(row)} cells, expected {L}")
        for c, s in enumerate(row):
            if s is not None and not isinstance(s, (int, np.integer)):
                raise ValueError(f"cell ({i}, {c}) is {s!r}, expected int or None")
    return L


def lift(m, S_X, S_Z):
    """Return ``(H_X, H_Z)`` as ``int8`` arrays for the shift arrays over ``Z_m``."""
    m = int(m)
    L = _validate(m, S_X)
    _validate(m, S_Z)
    n = L * m
    out = []
    for S in (S_X, S_Z):
        H = np.zeros((len(S) * m, n), dtype=np.int8)
        for i, row in enumerate(S):
            for c in range(L):
                if row[c] is None:
                    continue
                s = int(row[c]) % m
                for r in range(m):
                    H[i * m + r, c * m + (r + s) % m] = 1
        out.append(H)
    return out[0], out[1]


def extract_shifts(H, m):
    """Return the ``(J, L)`` shift array of ``H`` over ``Z_m``, or ``None``.

    ``None`` is returned when ``H`` is not a block-circulant matrix with ``m``
    rows and columns per block: a nonzero block must be a permutation matrix
    whose row ``r`` has its single 1 in column ``(r + s) mod m`` for one shift
    ``s``; an all-zero block reads as an empty cell (``None``).
    """
    H = (np.asarray(H) % 2).astype(np.int8)
    R, n = H.shape
    m = int(m)
    if m < 1 or n % m or R % m:
        return None
    L, J = n // m, R // m
    S = np.empty((J, L), dtype=object)
    for i in range(J):
        for c in range(L):
            blk = H[i * m : (i + 1) * m, c * m : (c + 1) * m]
            if not blk.any():
                S[i, c] = None
                continue
            if int(blk.sum()) != m or not np.array_equal(blk.sum(axis=0), np.ones(m, dtype=np.int64)):
                return None
            shift = None
            for r in range(m):
                ones = np.nonzero(blk[r])[0]
                if len(ones) != 1:
                    return None
                cand = int((ones[0] - r) % m)
                if shift is None:
                    shift = cand
                elif cand != shift:
                    return None
            S[i, c] = shift
    return S


def detect_block_structure(H):
    """Return ``(m, J, L, S)`` for the coarsest block-circulant structure of ``H``.

    Tries every block size ``m`` dividing both dimensions and returns the
    largest that yields a valid shift array (the fewest, widest blocks). Raises
    ``ValueError`` when no block-circulant structure exists.
    """
    H = np.asarray(H) % 2
    R, n = H.shape
    for m in range(n // 2, 1, -1):
        if n % m or R % m:
            continue
        S = extract_shifts(H, m)
        if S is not None:
            return m, R // m, n // m, S
    raise ValueError("no block-circulant structure found")


def parameters(m, S_X, S_Z):
    """Return ``(n, k, rank_X, rank_Z)`` for the lifted code over GF(2)."""
    HX, HZ = lift(m, S_X, S_Z)
    rx, rz = int(rank(HX)), int(rank(HZ))
    return HX.shape[1], int(compute_k(HX, HZ)), rx, rz


def is_css(m, S_X, S_Z):
    """Return ``True`` when the lifted code is CSS (``H_X H_Z^T = 0``)."""
    HX, HZ = lift(m, S_X, S_Z)
    return bool(verify_css(HX, HZ))


def empty_cell_count(S):
    """Return the number of empty cells (``None``) in a shift array."""
    return sum(1 for row in S for cell in row if cell is None)
