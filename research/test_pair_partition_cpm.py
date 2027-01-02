"""Round-trip tests for the irregular pair-partition CPM constructor.

The constructor under test is ``research/kit/pair_partition_cpm.py``. The two
committed entries below state their exponent arrays in full in their notes
(``notes/658-94-29.md``, ``notes/996-166-32.md``), so rebuilding ``H_X`` and
``H_Z`` from those arrays must reproduce the committed ``checks`` byte for
byte as row-support sets, and the rebuilt code must be CSS with ``c4 = 0``.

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

import pair_partition_cpm as pp  # noqa: E402

# [[658, 94, 29]]: 6 x 14 pair-closed template, prime lift P = 47.
P_658, J_658, L_658 = 47, 6, 14
SX_658 = [
    [18, 5, 5, 18, 16, 16, None, None, None, None, 8, 0, None, None],
    [43, 13, None, None, 13, 43, 0, 34, None, None, 34, 0, None, None],
    [26, 34, None, None, None, None, 0, 38, 26, 34, None, None, 34, 0],
    [None, None, 18, 18, None, None, 25, 25, None, None, 6, 6, 17, 0],
    [None, None, 44, 1, 44, 1, None, None, 45, 45, None, None, 26, 0],
    [45, 19, 45, 19, 26, 0, None, None, 26, 0, None, None, None, None],
]
SZ_658 = [
    [25, 33, 12, 46, 42, 16, None, None, None, None, 34, 0, None, None],
    [15, 6, None, None, 13, 17, 19, 27, None, None, 8, 0, None, None],
    [4, 38, None, None, None, None, 25, 42, 45, 6, None, None, 34, 0],
    [None, None, 44, 18, None, None, 0, 0, None, None, 0, 0, 43, 0],
    [None, None, 18, 1, 46, 29, None, None, 26, 0, None, None, 0, 0],
    [0, 0, 0, 0, 0, 0, None, None, 0, 0, None, None, None, None],
]

# [[996, 166, 32]]: 5 x 12 "pair-complement-2" template, prime lift P = 83.
P_996, J_996, L_996 = 83, 5, 12
SX_996 = [
    [None, None, None, None, 41, 27, 53, 11, 75, 4, 59, 74],
    [None, None, 68, 51, None, None, 58, 36, 65, 65, 24, 7],
    [49, 62, None, None, None, None, 29, 45, 0, 23, 22, 73],
    [9, 38, 37, 51, 77, 43, None, None, None, None, 39, 74],
    [55, 33, 63, 71, 78, 18, None, None, 75, 50, None, None],
]
SZ_996 = [
    [None, None, None, None, 9, 78, 45, 3, 52, 64, 74, 6],
    [None, None, 34, 17, None, None, 50, 28, 21, 21, 5, 71],
    [4, 17, None, None, None, None, 37, 53, 59, 82, 18, 69],
    [82, 28, 1, 15, 73, 39, None, None, None, None, 71, 23],
    [13, 74, 73, 81, 24, 47, None, None, 12, 70, None, None],
]


def _committed(slug):
    with open(os.path.join(ROOT, "codes", f"{slug}.json")) as fh:
        return json.load(fh)


def _support_set(rows):
    return {tuple(row) for row in rows}


def _check_roundtrip(slug, P, SX, SZ, J, L, k_expected):
    entry = _committed(slug)
    assert entry["n"] == L * P
    built_x, built_z = pp.build_supports(P, SX, SZ)
    assert len(built_x) == J * P
    assert _support_set(built_x) == _support_set(entry["checks"]["X"])
    assert _support_set(built_z) == _support_set(entry["checks"]["Z"])

    HX, HZ = pp.build_css(P, SX, SZ)
    assert pp.is_pair_partition(P, SX, SZ)
    n, k, rx, rz = pp.parameters(P, SX, SZ)
    assert (n, k) == (L * P, k_expected)
    assert k == entry["k"]
    assert pp.four_cycle_count(HX) == 0
    assert pp.four_cycle_count(HZ) == 0
    return rx, rz


def test_rebuilds_658_94_29():
    rx, rz = _check_roundtrip("658-94-29", P_658, SX_658, SZ_658, J_658, L_658, 94)
    assert (rx, rz) == (282, 282)


def test_rebuilds_996_166_32():
    rx, rz = _check_roundtrip("996-166-32", P_996, SX_996, SZ_996, J_996, L_996, 166)
    assert (rx, rz) == (415, 415)


def test_projective_orbit_count_matches_note():
    # notes/658-94-29.md: the 3-DOF non-gauge space mod 47 has P^2 + P + 1 orbits.
    assert pp.projective_orbit_count(47, 3) == 2257
    assert pp.projective_orbit_count(2, 2) == 3  # PG(1, 2): three projective points


def test_nullspace_mod_p_dimension():
    # x0 - x1 = 0 and x0 + x1 = 0 over F_3 force x0 = x1 = 0.
    _, nullity = pp.nullspace_mod_p([[1, -1], [1, 1]], 3)
    assert nullity == 0
    # One equation in three unknowns leaves a 2-dimensional solution space.
    basis, nullity = pp.nullspace_mod_p([[1, 1, 1]], 5)
    assert nullity == 2
    assert all((np.asarray(b) % 5).sum() % 5 == 0 for b in basis)


def test_pairing_equations_shape():
    mask = [[True, True], [True, True]]
    rows = pp.pairing_equations(mask, mask, {(0, 1): [(0, 1)]})
    assert len(rows) == 1
    assert len(rows[0]) == 2 * 2 * 2
    # S_X[0][0] - S_Z[1][0] - S_X[0][1] + S_Z[1][1]
    assert rows[0] == [1, -1, 0, 0, 0, 0, -1, 1]
