"""Round-trip tests for the quasi-cyclic protograph lift and its inverse.

The module under test is ``research/kit/qc_protograph.py``. The committed
entries ``codes/546-234-3.json`` (4 x 14 over ``Z_39``) and
``codes/658-94-29.json`` (6 x 14 over ``Z_47``) are both block-circulant, so
extracting their shift arrays and lifting them back must reproduce the
committed ``checks`` exactly, and the rebuilt code must be CSS with the
committed ``k``.

No distance search runs here: the entries' distances are witness-backed upper
bounds, not certified by this test.
"""

import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for _p in (os.path.join(HERE, "kit"), HERE, os.path.join(ROOT, "verify")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import qc_protograph as qp  # noqa: E402


def _committed(slug):
    with open(os.path.join(ROOT, "codes", f"{slug}.json")) as fh:
        return json.load(fh)


def _matrix(rows, n):
    H = np.zeros((len(rows), n), dtype=np.int8)
    for i, row in enumerate(rows):
        for q in row:
            H[i, q] = 1
    return H


def _roundtrip(slug, m_expected, J_expected, L_expected, k_expected):
    entry = _committed(slug)
    n = entry["n"]
    HX = _matrix(entry["checks"]["X"], n)
    HZ = _matrix(entry["checks"]["Z"], n)

    m, J, L, SX = qp.detect_block_structure(HX)
    assert (m, J, L) == (m_expected, J_expected, L_expected)
    mz, Jz, Lz, SZ = qp.detect_block_structure(HZ)
    assert (mz, Jz, Lz) == (m_expected, J_expected, L_expected)

    bX, bZ = qp.lift(m, SX, SZ)
    assert np.array_equal(bX, HX)
    assert np.array_equal(bZ, HZ)
    assert qp.is_css(m, SX, SZ)
    assert qp.parameters(m, SX, SZ)[:2] == (n, k_expected)
    return SX, SZ


def test_detects_and_rebuilds_546_234_3():
    SX, SZ = _roundtrip("546-234-3", 39, 4, 14, 234)
    assert qp.empty_cell_count(SX) == 32
    assert qp.empty_cell_count(SZ) == 32


def test_detects_and_rebuilds_658_94_29():
    SX, _ = _roundtrip("658-94-29", 47, 6, 14, 94)
    # The pair-closed 6 x 14 template has 36 empty X cells (6 per block row).
    assert qp.empty_cell_count(SX) == 36


def test_extract_shifts_rejects_a_non_circulant_block():
    # Two 1s in one row of a 2 x 2 block is not a permutation matrix.
    H = np.array([[1, 1], [0, 0]], dtype=np.int8)
    assert qp.extract_shifts(H, 2) is None


def test_lift_matches_a_hand_built_shift():
    S = [[0]]
    HX, HZ = qp.lift(3, S, S)
    assert np.array_equal(HX, np.array([[1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=np.int8))
    assert np.array_equal(HX, HZ)
