"""The bundle-cycle constructor reproduces the [[a*w, a*(w-2), 2]] family.

The construction is documented in
``fieldnotes/2026-12-16-css-support-and-shorter-codes.md`` as the even-weight
escape from the support bound: two qubits between ``X_i`` and ``Z_i`` and
``w-2`` between ``X_i`` and ``Z_{i+1}``, indices modulo ``a``. The constructor
in ``research/kit/bundle_cycle.py`` turns that description into the two check
matrices; these tests fix the parameters, the weight-two witnesses, and the
input guards, so a convention drift shows up as a failure rather than as a
silently different code.

Run: uv run pytest research/test_bundle_cycle.py
"""

import numpy as np
import pytest
from bundle_cycle import build_bundle_cycle
from css import commutes, compute_k, in_rowspace, rank, verify_css

# Small and large, odd and even a, and the instances filed with this family
# ([[12,6,2]], [[42,36,2]], [[56,48,2]], [[96,64,2]]).
CASES = [(1, 4), (3, 4), (3, 12), (3, 16), (4, 14), (8, 10), (16, 6), (3, 32)]


@pytest.mark.parametrize("a,w", CASES)
def test_parameters_and_commutation(a, w):
    HX, HZ = build_bundle_cycle(a, w)
    assert HX.shape == (a, a * w)
    assert HZ.shape == (a, a * w)
    assert verify_css(HX, HZ)
    assert rank(HX) == a and rank(HZ) == a
    assert compute_k(HX, HZ) == a * (w - 2)


@pytest.mark.parametrize("a,w", CASES)
def test_check_weights_and_coverage(a, w):
    HX, HZ = build_bundle_cycle(a, w)
    for H in (HX, HZ):
        assert set(np.unique(H).tolist()) <= {0, 1}
        assert set(H.sum(axis=1).tolist()) == {w}
        # Every qubit is checked exactly once per sector, so the rank is a and
        # no single-qubit Pauli can be logical.
        assert set(H.sum(axis=0).tolist()) == {1}


@pytest.mark.parametrize("a,w", CASES)
def test_distance_two_witnesses(a, w):
    HX, HZ = build_bundle_cycle(a, w)
    # A bundle pair A_0 = {0, 1} has even overlap with every check, so it is a
    # logical of each type; its weight 2 is below the minimum nonzero row-space
    # weight w, so it is nontrivial. This gives d_X = d_Z = 2.
    v = np.zeros(a * w, dtype=np.int64)
    v[[0, 1]] = 1
    for own, opp in ((HX, HZ), (HZ, HX)):
        assert commutes(v, opp)
        assert not in_rowspace(v, own)


@pytest.mark.parametrize("a,w", [(0, 4), (3, 3), (3, 2), (3, 5), (-1, 4)])
def test_rejects_bad_parameters(a, w):
    with pytest.raises(ValueError):
        build_bundle_cycle(a, w)


def test_rejects_non_integer_parameters():
    for a, w in [(2.0, 4), (3, 4.0), ("3", 4), (3, "4")]:
        with pytest.raises(ValueError):
            build_bundle_cycle(a, w)
