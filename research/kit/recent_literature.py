"""Constructors for two recent sparse qLDPC constructions.

Both are deterministic CSS constructions with the kit's usual two-block form
``H_X = [A | B]``, ``H_Z = [B^T | A^T]``.

* ``build_bb_twisted`` builds a bivariate-bicycle code on the twisted torus
  ``Gamma = Z^2 / <(ell, s), (0, m)>`` from arXiv:2612.11714, Appendix A:
  supports F and G are integer labels ``q = i*m + j`` of the group cells
  (``0 <= i < ell``, ``0 <= j < m``), with translation reduced by
  ``x^ell y^s = 1``.  This is the registry construction of that paper's
  Table ``tab:figure1registry``.

* ``build_lp_three_block`` builds the commuting three-block polynomial code
  of arXiv:2612.07655: over ``R = F_2[x]/(x^N - 1)``,
  ``A = a_0 I_3 + a_1 S + a_2 S^2`` and ``B = b I_3``, where ``S^3 = I`` and
  each ``a_i, b`` is the circulant of an exponent support.  ``H_X = [A | B]``
  and ``H_Z = [B^T | A^T]`` on ``n = 6N`` qubits.
"""

import numpy as np

import gf2poly


def _reduce_bb(ell, m, s, u, v):
    """Canonical ``(i, j)`` of ``(u, v)`` on the twisted torus."""
    t, i = divmod(u, ell)
    j = (v - t * s) % m
    return i, j


def _cell_add(ell, m, s, a, b):
    """Add two cell labels ``q = i*m + j`` in the twisted torus group."""
    ia, ja = divmod(a, m)
    ib, jb = divmod(b, m)
    i, j = _reduce_bb(ell, m, s, ia + ib, ja + jb)
    return i * m + j


def _translation_matrix(ell, m, s, support):
    """Sum of the cell translations named by ``support``."""
    N = ell * m
    M = np.zeros((N, N), dtype=np.int8)
    for t in range(N):
        for q in support:
            M[t, _cell_add(ell, m, s, t, q)] ^= 1
    return M


def build_bb_twisted(ell, m, s, F, G):
    """Return ``(H_X, H_Z)`` for a twisted-torus bivariate-bicycle code.

    Parameters
    ----------
    ell, m, s : int
        Period tuple of ``Gamma = Z^2 / <(ell, s), (0, m)>``.
    F, G : list[int]
        Cell labels ``q = i*m + j`` in the two support sets.
    """
    A = _translation_matrix(ell, m, s, F)
    B = _translation_matrix(ell, m, s, G)
    HX = np.concatenate([A, B], axis=1).astype(np.int8)
    HZ = np.concatenate([B.T, A.T], axis=1).astype(np.int8)
    return HX, HZ


def build_lp_three_block(N, E0, E1, E2, Eb):
    """Return ``(H_X, H_Z)`` for arXiv:2612.07655's three-block construction.

    ``E0, E1, E2, Eb`` are exponent supports of the polynomials
    ``a_0, a_1, a_2, b`` in ``F_2[x]/(x^N - 1)``.  The matrices are
    ``A = a_0 I_3 + a_1 S + a_2 S^2`` and ``B = b I_3`` with ``S^3 = I``,
    and the check matrices are ``H_X = [A | B]``, ``H_Z = [B^T | A^T]``.
    """
    blocks = [
        gf2poly.circulant(gf2poly.to_vector(gf2poly.from_support(E, N), N))
        for E in (E0, E1, E2)
    ]
    b = gf2poly.circulant(gf2poly.to_vector(gf2poly.from_support(Eb, N), N))
    A = np.zeros((3 * N, 3 * N), dtype=np.int8)
    for r in range(3):
        for c in range(3):
            A[r * N : (r + 1) * N, c * N : (c + 1) * N] = blocks[(c - r) % 3]
    B = np.zeros((3 * N, 3 * N), dtype=np.int8)
    for r in range(3):
        B[r * N : (r + 1) * N, r * N : (r + 1) * N] = b
    HX = np.concatenate([A, B], axis=1).astype(np.int8)
    HZ = np.concatenate([B.T, A.T], axis=1).astype(np.int8)
    return HX, HZ
