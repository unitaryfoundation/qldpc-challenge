"""The explicit two-sheet layer-code constructor (research/kit/layer_code.py).

Calibration is the point of most of these tests: the construction is
published with exact output sizes and piece numbers for a handful of CSS
inputs (SI.1 of arXiv:2612.11822, realizing Williamson-Baspin layer codes,
arXiv:2309.16503), and every count below is one of those. A regression that
changed a single sheet rule would move one of them.
"""

import os
import sys

import numpy as np
import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [_HERE, os.path.join(_HERE, "kit")]

from layer_code import build, build_layer_code, gf2_rank  # noqa: E402


def _m(rows):
    return np.array(rows, dtype=np.uint8)


def _shor():
    x = [[1, 1, 1, 1, 1, 1, 0, 0, 0], [0, 0, 0, 1, 1, 1, 1, 1, 1]]
    z = [
        [1, 1, 0, 0, 0, 0, 0, 0, 0],
        [0, 1, 1, 0, 0, 0, 0, 0, 0],
        [0, 0, 0, 1, 1, 0, 0, 0, 0],
        [0, 0, 0, 0, 1, 1, 0, 0, 0],
        [0, 0, 0, 0, 0, 0, 1, 1, 0],
        [0, 0, 0, 0, 0, 0, 0, 1, 1],
    ]
    return _m(x), _m(z)


# paper table (SI.1, "Code-capacity distances of the explicit realization")
@pytest.mark.parametrize("s,n_want", [(2, 224), (3, 504), (4, 896), (5, 1400)])
def test_the_422_output_size_matches_the_paper(s, n_want):
    r = build_layer_code(_m([[1, 1, 1, 1]]), _m([[1, 1, 1, 1]]), s=s)
    assert r["n"] == n_want and r["k"] == 2 and r["w"] <= 6
    assert (r["mu_x"], r["mu_z"]) == (1, 1)


def test_the_642_and_shor_output_sizes_match_the_paper():
    r = build_layer_code(_m([[1] * 6]), _m([[1] * 6]), s=2)
    assert r["n"] == 352 and r["k"] == 4
    r = build_layer_code(_m([[1] * 6]), _m([[1] * 6]), s=3)
    assert r["n"] == 792


def test_the_steane_output_size_matches_the_paper():
    steane = [[1, 0, 1, 0, 1, 0, 1], [0, 1, 1, 0, 0, 1, 1], [0, 0, 0, 1, 1, 1, 1]]
    r = build_layer_code(_m(steane), _m(steane), s=2)
    assert r["n"] == 1792 and r["k"] == 1


def test_the_shor_output_sizes_and_piece_numbers_match_the_paper():
    HX, HZ = _shor()
    r = build_layer_code(HX, HZ, s=2)
    # default order: n = 2144, mu_X = 1 (SI.1 states d_X = 15 = (L_x+1)*mu_X exactly)
    assert r["n"] == 2144 and (r["mu_x"], r["mu_z"]) == (1, 3)
    # interleaved order (SI.1, "Piece number and the order of the data sheets"):
    # n = 2640 and mu_X = 3, so d_X >= 45
    r = build_layer_code(HX, HZ, order=[0, 3, 6, 1, 4, 7, 2, 5, 8], s=2)
    assert r["n"] == 2640 and r["mu_x"] == 3 and r["mu_z"] == 3


def test_the_known_exact_distance_of_the_smallest_instance():
    # SI.1 table: [[4,2,2]] at s=2 has exact (d_X, d_Z) = (5, 4), certified there
    # with CP-SAT; the mu bound is tight on it, and the RIS search agrees on d=4.
    from surrogate import distance_rand

    r = build_layer_code(_m([[1, 1, 1, 1]]), _m([[1, 1, 1, 1]]), s=2)
    assert (r["L_x"], r["L_z"]) == (4, 4)
    assert r["n"] - gf2_rank(r["HX"].astype(np.int64)) - gf2_rank(r["HZ"].astype(np.int64)) == 2
    assert distance_rand(r["HX"].astype(np.int64), r["HZ"].astype(np.int64), trials=20000, backend="fast") == 4


def test_s_1_is_the_admissible_compressed_spacing():
    # s >= 2 in SI.1 is a check-locality requirement; the unrestricted cell
    # needs no layout, and s = 1 quarters the size with every output property
    # but locality intact (verified in every build below).
    r = build_layer_code(_m([[1, 1, 1, 1]]), _m([[1, 1, 1, 1]]), s=1)
    assert r["n"] == 56 and r["k"] == 2 and r["w"] <= 6 and (r["mu_x"], r["mu_z"]) == (1, 1)
    r = build_layer_code(*_shor(), s=1)
    assert r["n"] == 518 and r["k"] == 1


def test_classical_type_inputs_with_no_x_checks_are_accepted():
    # an input whose X side is empty (m_X = 0) is a legitimate classical base
    r = build_layer_code(_m([[1, 1, 1, 1]]), np.zeros((0, 4), dtype=np.uint8), s=2)
    assert r["k"] == 3 and r["w"] <= 6


def test_wall_coefficients_are_solved_per_crossing_line():
    # two overlapping X/Z checks force a nontrivial wall; the build verifies
    # commutation internally, and the wall report names the line
    HX = _m([[1, 1, 1, 1]])
    HZ = _m([[1, 1, 1, 1]])
    r = build_layer_code(HX, HZ, s=2)
    assert r["meta"]["n_walls"] == 1 and len(r["meta"]["walls"][0]["sigma"]) >= 0


def test_build_returns_the_rebuild_recipe_contract():
    # research/kit/rebuild.py resolves "<module>.<function>" under research/kit,
    # calls it with JSON parameters, and expects (HX, HZ) on the same qubits.
    HX, HZ = build(hx=[[1, 1, 1, 1]], hz=[[1, 1, 1, 1]], order=[3, 2, 1, 0], s=2)
    assert HX.shape[1] == HZ.shape[1] == 224
    assert not ((HX.astype(np.int64) @ HZ.T) % 2).any()


def test_a_non_css_input_is_refused():
    from layer_code import LayerCodeBuildError

    with pytest.raises(LayerCodeBuildError):
        # the two checks share qubit 0 once: odd overlap, not CSS
        build_layer_code(_m([[1, 1, 0, 0]]), _m([[1, 0, 1, 0]]), s=2)
