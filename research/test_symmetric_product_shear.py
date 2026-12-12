"""Tests for kit symmetric products and sparse diagonal-Clifford shears.

Covers the two constructions from Kuehnke--Eisert (arXiv:2612.16818) that
produce board entries on the stabilizer board: the symmetric product
(Example 35, ``codes/49-16-3.json``) and the sparse shear search
(Lemma 31 / Example 27, ``codes/576-298-11.json``). Both tests are anchored
to those committed entries' parameters, not to fresh searches.
"""

import os
import sys

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "kit"))
sys.path.insert(0, os.path.join(_HERE, "..", "verify"))

from products import symmetric_product  # noqa: E402
from shear import greedy_shear, lemma31_margin, max_check_weight, shear_generators  # noqa: E402


def test_symmetric_product_hamming7_matches_49_16_3():
    # Hamming [7,4,3]: columns are the nonzero 3-bit vectors in counting order.
    cols = [[(v >> b) & 1 for b in range(3)] for v in range(1, 8)]
    H = np.array([[cols[j][i] for j in range(7)] for i in range(3)], dtype=np.int8)
    A, B = symmetric_product(H)
    # [[49,16,3]] at w=8: 33 independent generators (notes/49-16-3.md).
    assert A.shape == (33, 49)
    assert 49 - A.shape[0] == 16
    assert max_check_weight(A, B) == 8
    assert not ((A @ B.T + B @ A.T) % 2).any()


def test_lemma31_margin_576_parent():
    # notes/576-298-11.md: margin ~ -48 bits at t=12 for the 576-298-6 parent
    # (r_X = 141 stored X rows there; rank here is 139, same sign and scale).
    m = lemma31_margin(576, 12, 141)
    assert -60 < m < -35


def test_shear_generators_preserve_pure_z_rows():
    # Steane [[7,1,3]] as a tiny CSS parent: the shear must leave the
    # pure-Z generator rows untouched and keep n, k (rank) unchanged.
    import json

    root = os.path.dirname(_HERE)
    doc = json.load(open(os.path.join(root, "codes", "7-1-3.json")))
    n = doc["n"]

    def mat(rows):
        H = np.zeros((len(rows), n), dtype=np.int8)
        for i, r in enumerate(rows):
            H[i, list(r)] = 1
        return H

    HX = mat(doc["checks"]["X"])
    HZ = mat(doc["checks"]["Z"])
    M = np.zeros((n, n), dtype=np.int8)
    M[0, 3] = M[3, 0] = 1
    A, B = shear_generators(HX, HZ, M)
    assert not ((B[HX.shape[0] :] - HZ) % 2).any()
    assert (A[: HX.shape[0]] == HX).all()


def test_greedy_shear_reaches_target_on_small_css():
    # On a code whose light side the accelerator can actually find, the
    # greedy loop terminates ok=True at the target (here: no shear needed
    # beyond what the finder confirms at t=3 for the Steane code).
    import json

    root = os.path.dirname(_HERE)
    doc = json.load(open(os.path.join(root, "codes", "7-1-3.json")))
    n = doc["n"]

    def mat(rows):
        H = np.zeros((len(rows), n), dtype=np.int8)
        for i, r in enumerate(rows):
            H[i, list(r)] = 1
        return H

    HX = mat(doc["checks"]["X"])
    HZ = mat(doc["checks"]["Z"])
    M, history, ok = greedy_shear(HX, HZ, target=3, trials=200, rounds=3, seed=0)
    assert ok
    assert history[0][1] >= 3
