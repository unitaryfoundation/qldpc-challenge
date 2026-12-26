"""Pair-partition (CPM) CSS codes on general block templates.

Okada and Kasai (arXiv:2607.14091) build a CSS code from a ``J x L`` template
of cells over the cyclic group ``Z_P``. The X-side cell ``(i, c)`` carries a
circulant permutation matrix (CPM) of exponent ``S_X[i][c]``, the Z-side cell
``(i, c)`` one of exponent ``S_Z[i][c]``, and an empty cell ``'-'`` is the zero
block. The lift is

    H_X[i*P + r, c*P + ((r + S_X[i][c]) mod P)] = 1,

and likewise for ``H_Z`` with ``S_Z``. The CSS condition ``H_X H_Z^T = 0``
holds exactly when the two exponent arrays obey the pair-partition rule: for
every pair of block rows ``(i, j)`` the ``L`` block columns split into pairs
whose relative differences ``S_X[i][a] - S_Z[j][a]`` agree on each pair, i.e.

    S_X[i][a] - S_Z[j][a] - S_X[i][b] + S_Z[j][b] = 0  (mod P)

for every paired ``(a, b)``. This module checks that condition directly (as
``H_X H_Z^T = 0``) and sizes the pairing system a lift search enumerates.

It generalizes ``research/build_halved_pp.py``'s ``circulant_build`` (a full
``J x L`` template, used there for the symplectic-halving recipe) to irregular
templates with empty cells; the pair-partition campaign
``research/campaigns/pairpartition-cpu-enum-2026-11`` recorded the irregular
constructor as missing from ``research/kit/``. The sign convention here is the
notes' ``(r + S)``; ``build_halved_pp`` uses ``(r - E)``, so ``E = -S mod P``
names the same code.

The 4-cycle count is the decisive screen: two check rows sharing two columns
are parallel columns of a lift and force a weight-2 logical, so a lift with
``c4 = 0`` is the minimum a search should require. ``projective_orbit_count``
sizes the orbit space of a ``dim``-dimensional exponent solution space over
``F_P`` (``P^2 + P + 1`` for the 3-dimensional space of the 6 x 14 lifts).
"""

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from css import compute_k, rank, verify_css  # noqa: E402


def _validate(P, S):
    """Check ``P >= 2`` and that ``S`` is a rectangular array of ints or None."""
    if int(P) < 2:
        raise ValueError(f"P must be >= 2, got {P}")
    if not S:
        raise ValueError("exponent array has no block rows")
    L = len(S[0])
    for i, row in enumerate(S):
        if len(row) != L:
            raise ValueError(f"row {i} has {len(row)} cells, expected {L}")
        for c, s in enumerate(row):
            if s is not None and not isinstance(s, (int, np.integer)):
                raise ValueError(f"cell ({i}, {c}) is {s!r}, expected int or None")
    return L


def build_supports(P, S_X, S_Z):
    """Return ``(supports_X, supports_Z)`` as sorted qubit-index rows.

    ``S_X`` and ``S_Z`` are rectangular ``J x L`` arrays of exponents mod ``P``
    with ``None`` for an empty cell; the two sides share ``L`` and ``P`` but
    may have different block-row counts. Each returned row lists the qubit
    indices carrying a 1 in that check, matching the committed ``checks`` of a
    pair-partition entry.
    """
    P = int(P)
    L = _validate(P, S_X)
    _validate(P, S_Z)
    out = []
    for S in (S_X, S_Z):
        rows = []
        for i, row in enumerate(S):
            for r in range(P):
                rows.append(sorted(c * P + (r + int(row[c])) % P for c in range(L) if row[c] is not None))
        out.append(rows)
    return out[0], out[1]


def _to_matrix(rows, n):
    H = np.zeros((len(rows), n), dtype=np.int8)
    for i, supp in enumerate(rows):
        for q in supp:
            H[i, q] = 1
    return H


def build_css(P, S_X, S_Z):
    """Return ``(H_X, H_Z)`` as ``int8`` arrays for the exponent arrays."""
    sx, sz = build_supports(P, S_X, S_Z)
    n = len(S_X[0]) * int(P)
    return _to_matrix(sx, n), _to_matrix(sz, n)


def parameters(P, S_X, S_Z):
    """Return ``(n, k, rank_X, rank_Z)`` for the built code over GF(2)."""
    HX, HZ = build_css(P, S_X, S_Z)
    rx, rz = int(rank(HX)), int(rank(HZ))
    return HX.shape[1], int(compute_k(HX, HZ)), rx, rz


def is_pair_partition(P, S_X, S_Z):
    """Return ``True`` when the built code is CSS (``H_X H_Z^T = 0`` over GF(2))."""
    HX, HZ = build_css(P, S_X, S_Z)
    return bool(verify_css(HX, HZ))


def four_cycle_count(H):
    """Count 4-cycles in the Tanner graph of ``H``.

    Two rows sharing ``s >= 2`` columns contribute ``C(s, 2)`` 4-cycles. A
    positive count means two lifted columns are parallel (equal), so the code
    has a weight-2 logical; the pair-partition searches require ``c4 = 0``.
    """
    H = np.asarray(H)
    supps = [set(np.nonzero(row)[0].tolist()) for row in H]
    total = 0
    for a in range(len(supps)):
        sa = supps[a]
        for b in range(a + 1, len(supps)):
            s = len(sa & supps[b])
            if s >= 2:
                total += s * (s - 1) // 2
    return total


def projective_orbit_count(P, dim):
    """Return the number of projective points of ``PG(dim - 1, P)``, ``(P**dim - 1)/(P - 1)``.

    A ``dim``-dimensional exponent solution space mod ``P`` has its nonzero
    vectors in bijection with the affine points of ``PG(dim - 1, P)`` up to
    ``Z_P*`` scaling, so this is the number of distinct lifts a search that
    enumerates the space must evaluate.
    """
    P, dim = int(P), int(dim)
    if dim < 2:
        raise ValueError(f"dim must be >= 2, got {dim}")
    return (P**dim - 1) // (P - 1)


def nullspace_mod_p(rows, P):
    """Return ``(basis, nullity)`` of ``{x : rows @ x = 0}`` over the field ``F_P``.

    ``rows`` is a list of integer vectors; ``P`` must be prime. The basis is a
    list of integer numpy arrays. This is the solution space of the pairing
    equations, whose dimension the lift searches enumerate projectively.
    """
    P = int(P)
    A = [list(int(v) % P for v in row) for row in np.atleast_2d(np.asarray(rows, dtype=np.int64))]
    if not A:
        raise ValueError("no equations")
    m, n = len(A), len(A[0])
    piv_cols, r = [], 0
    for c in range(n):
        piv = next((i for i in range(r, m) if A[i][c] % P), None)
        if piv is None:
            continue
        A[r], A[piv] = A[piv], A[r]
        inv = pow(A[r][c], P - 2, P)
        A[r] = [(v * inv) % P for v in A[r]]
        for i in range(m):
            if i != r and A[i][c] % P:
                f = A[i][c]
                A[i] = [(a - f * b) % P for a, b in zip(A[i], A[r])]
        piv_cols.append(c)
        r += 1
        if r == m:
            break
    free = [c for c in range(n) if c not in piv_cols]
    basis = []
    for fc in free:
        x = [0] * n
        x[fc] = 1
        for i, pc in enumerate(piv_cols):
            x[pc] = (-A[i][fc]) % P
        basis.append(np.array(x, dtype=np.int64))
    return basis, len(free)


def pairing_equations(mask_X, mask_Z, pairing):
    """Build the pairing linear system's equation matrix over ``Z``.

    ``mask_X``/``mask_Z`` are ``J x L`` boolean present-cell arrays and
    ``pairing[(i, j)]`` lists the column pairs ``(a, b)`` for the block-row
    pair ``(i, j)``. Variables are the ``J * L`` X exponents followed by the
    ``J * L`` Z exponents (``2 * J * L`` in all). Each paired ``(a, b)``
    contributes ``S_X[i][a] - S_Z[j][a] - S_X[i][b] + S_Z[j][b] = 0``.

    Returns a list of integer rows; feed it to :func:`nullspace_mod_p` with the
    lift prime to get the solution space's dimension.
    """
    Jx, L = len(mask_X), len(mask_X[0])
    Jz = len(mask_Z)
    nvar = (Jx + Jz) * L

    def var(block, i, c):
        return (0 if block == 0 else Jx * L) + i * L + c

    rows = []
    for (i, j), pairs in pairing.items():
        for a, b in pairs:
            if not (mask_X[i][a] and mask_Z[j][a] and mask_X[i][b] and mask_Z[j][b]):
                raise ValueError(f"pair ({a}, {b}) touches an empty cell at rows ({i}, {j})")
            row = [0] * nvar
            row[var(0, i, a)] += 1
            row[var(1, j, a)] -= 1
            row[var(0, i, b)] -= 1
            row[var(1, j, b)] += 1
            rows.append(row)
    return rows
