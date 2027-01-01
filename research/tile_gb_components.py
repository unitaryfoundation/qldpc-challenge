"""Twisted-torus generalized-bicycle components from arXiv:2612.40289.

The semi-hyperbolic tile stabilizers are drawn, not listed. Two components
are given as Laurent polynomials on Z^2 modulo a pair of period vectors:
[[146,36,14]] with periods (8,-3) and (3,8), and [[254,42,18]] with periods
(14,-1) and (1,9). X checks use (f, g) and Z checks use (g-bar, f-bar).
"""

from __future__ import annotations

import numpy as np
from css import compute_k, verify_css

# (label, period1, period2, f exponents, g exponents, claimed n, claimed k)
COMPONENTS = (
    (
        "146-36",
        (8, -3),
        (3, 8),
        ((0, 0), (1, 0), (3, 0), (-2, 3), (-2, -1), (1, 2), (2, -3)),
        ((0, 0), (0, 1), (1, 0), (4, 0), (3, 3), (5, 2), (-4, -3)),
        146,
        36,
    ),
    (
        "254-42",
        (14, -1),
        (1, 9),
        ((0, 0), (1, 0), (-3, -2), (-2, -3), (5, 1)),
        ((0, 0), (0, 1), (1, -1), (1, -3), (2, 2), (-2, -1)),
        254,
        42,
    ),
)


def _det(p1, p2):
    return p1[0] * p2[1] - p1[1] * p2[0]


def _on_lattice(dx, dy, p1, p2):
    """Return whether (dx, dy) is an integer combination of the two periods."""
    det = _det(p1, p2)
    m_num = dx * p2[1] - dy * p2[0]
    n_num = p1[0] * dy - p1[1] * dx
    return m_num % det == 0 and n_num % det == 0


def _cosets(p1, p2):
    """Return one representative per coset of the period lattice, origin first."""
    index = abs(_det(p1, p2))
    reps = [(0, 0)]
    seen = [(0, 0)]
    cursor = 0
    while cursor < len(seen):
        x, y = seen[cursor]
        cursor += 1
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nxt = (x + dx, y + dy)
            if any(_on_lattice(nxt[0] - r[0], nxt[1] - r[1], p1, p2) for r in reps):
                continue
            reps.append(nxt)
            seen.append(nxt)
            if len(reps) == index:
                return reps
    if len(reps) != index:
        raise RuntimeError(f"found {len(reps)} cosets, lattice index is {index}")
    return reps


def _circulant(reps, p1, p2, terms):
    """Regular representation of a Laurent polynomial on the quotient."""
    n = len(reps)
    where = {rep: i for i, rep in enumerate(reps)}

    def locate(x, y):
        for rep, i in where.items():
            if _on_lattice(x - rep[0], y - rep[1], p1, p2):
                return i
        raise RuntimeError(f"no coset for {(x, y)}")

    support = []
    for a, b in terms:
        i = locate(a, b)
        if i in support:
            support.remove(i)
        else:
            support.append(i)
    mat = np.zeros((n, n), dtype=np.int8)
    for i, (x, y) in enumerate(reps):
        for s in support:
            sx, sy = reps[s]
            mat[i, locate(x + sx, y + sy)] ^= 1
    return mat


def build_component(p1, p2, f_terms, g_terms):
    """Return (HX, HZ) for one twisted-torus generalized bicycle component."""
    reps = _cosets(p1, p2)
    f = _circulant(reps, p1, p2, f_terms)
    g = _circulant(reps, p1, p2, g_terms)
    hx = np.concatenate([f, g], axis=1).astype(np.int8)
    hz = np.concatenate([g.T, f.T], axis=1).astype(np.int8)
    return hx, hz


def component_report(p1, p2, f_terms, g_terms):
    """Return n, k, check weight, and CSS commutation for one component."""
    hx, hz = build_component(p1, p2, f_terms, g_terms)
    weight = int(max(int(row.sum()) for row in hx))
    weight = max(weight, int(max(int(row.sum()) for row in hz)))
    return {"n": int(hx.shape[1]), "k": compute_k(hx, hz), "weight": weight, "css": verify_css(hx, hz)}
