"""Finite univariate quadracycle rows from arXiv:2612.37575.

The appendix table of defining polynomials gives four weight-4 elements of
F_2[x]/(x^ell-1), with n = 6*ell. Those are quadcycle codes on the cyclic
group: research/quadcycle4d.py builds the same six-block chain complex.
This module only transcribes the three headline rows and checks n, k, and
check weight. It does not search distance.
"""

from __future__ import annotations

from css import compute_k, verify_css
from quadcycle4d import build_quadcycle, quadcycle_shape

# (name, ell, A, B, C, D, claimed k). Exponents are the support of each polynomial.
ROWS = (
    ("210-24", 35, (0, 2, 10, 18), (0, 4, 10, 16), (0, 10, 23, 32), (0, 9, 10, 11), 24),
    ("306-54", 51, (0, 1, 7, 44), (0, 4, 23, 28), (0, 10, 16, 41), (0, 11, 13, 40), 54),
    ("510-54", 85, (0, 2, 20, 26), (0, 8, 19, 80), (0, 32, 65, 76), (0, 5, 43, 49), 54),
)


def _terms(exponents):
    return [(int(e),) for e in exponents]


def build_row(ell, a, b, c, d):
    """Return (HX, HZ) for one published cyclic quadcycle row."""
    return build_quadcycle((ell,), _terms(a), _terms(b), _terms(c), _terms(d))


def row_report(ell, a, b, c, d):
    """Return n, k, check weight, and whether the two check matrices commute."""
    factors = (_terms(a), _terms(b), _terms(c), _terms(d))
    n, weight = quadcycle_shape((ell,), *factors)
    hx, hz = build_quadcycle((ell,), *factors)
    return {
        "n": n,
        "k": compute_k(hx, hz),
        "weight": weight,
        "css": verify_css(hx, hz),
    }
