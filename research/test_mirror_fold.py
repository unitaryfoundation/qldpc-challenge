"""Round-trip test for the reversed mirror-fold generator constructor.

The constructor under test is ``research/kit/mirror_fold.py``. The committed
entry ``codes/664-83-51.json`` states its ``a`` and ``b`` shift arrays in full
in ``notes/664-83-51.md``, so rebuilding the generators from them must
reproduce the committed ``checks['S']`` exactly, the generators must commute
symplectically, and ``k = n - rank`` must be the committed ``k = 83``.
A distance revision renames the entry to ``664-83-48-b`` (code and note), so
the test finds it under either name.

No distance search runs here: the entry's distance is a witness-backed upper
bound, not certified by this test.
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

import mirror_fold as mf  # noqa: E402

# [[664, 83, 51]]: 7 x 8 reversed mirror fold at prime P = 83, 581 generators.
P_664, J_664, L_664 = 83, 7, 8
A_664 = [
    [72, None, None, None, None, 81, None, 69],
    [None, None, 0, 0, None, 32, None, None],
    [None, 15, 82, 75, None, 62, 15, None],
    [None, 0, None, None, 0, None, 33, 17],
    [None, None, None, 48, 67, None, 75, 28],
    [75, None, 75, None, 72, None, 0, None],
    [39, 1, 0, None, None, 0, None, 0],
]
B_664 = [
    [39, None, None, 62, None, 11, 47, 0],
    [74, None, 35, 13, 32, 0, None, None],
    [None, 2, None, None, None, 68, 0, None],
    [None, 65, None, None, 39, 64, None, 0],
    [None, None, 0, 0, None, None, 16, 0],
    [None, 0, 82, None, 0, None, 0, None],
    [0, 0, 0, None, None, None, None, None],
]


def _committed(*slugs):
    for slug in slugs:
        path = os.path.join(ROOT, "codes", f"{slug}.json")
        if os.path.exists(path):
            with open(path) as fh:
                return json.load(fh)
    raise FileNotFoundError(f"none of {slugs} under codes/")


def test_rebuilds_664_83_51():
    entry = _committed("664-83-48-b", "664-83-51")
    n = L_664 * P_664
    assert entry["n"] == n

    gens = mf.mirror_generators(P_664, A_664, B_664)
    assert len(gens) == J_664 * P_664

    built = {(tuple(X), tuple(Z)) for X, Z in gens}
    committed = {(tuple(g["X"]), tuple(g["Z"])) for g in entry["checks"]["S"]}
    assert built == committed

    assert mf.pairwise_commuting(gens, n)
    assert mf.parameters(gens, n) == (n, 83, 581)
    assert mf.parameters(gens, n)[1] == entry["k"]
    assert mf.pauli_weight(gens) <= 8


def test_generator_form_on_a_tiny_instance():
    # P = 2, L = 2, J = 1: one generator type, two shifts.
    gens = mf.mirror_generators(2, [[0, 1]], [[1, 0]])
    assert gens == [([0, 3], [1, 2]), ([1, 2], [0, 3])]
    n = 4
    assert mf.pairwise_commuting(gens, n)
    assert mf.parameters(gens, n)[0] == n


def test_symplectic_gram_is_symmetric_zero_diagonal():
    gens = mf.mirror_generators(2, [[0, 1]], [[1, 0]])
    G = mf.symplectic_gram(gens, 4)
    assert np.array_equal(G, G.T)
    assert not G.diagonal().any()
