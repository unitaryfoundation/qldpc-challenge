"""The hinge annealer's capacity and target are search parameters (not constants).

The tool documents ``capacity is layers per site`` and its own defaults as
``target 7.0, layers 2``, but both were hardcoded: ``occ_ok`` returned
``cnt <= 1`` (two per site) and every ``cost_of`` call read the module-level
``TARGET``, so ``--target`` only re-validated the result and one qubit per site
was unreachable. These tests pin the parameterisation, because the single-layer
class is the strictly tighter one and is the whole reason to run the search.
"""

import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import hinge_anneal as ha  # noqa: E402


def cycle4():
    """A 4-qubit ring: four weight-2 checks, n = 4."""
    return [[0, 1], [1, 2], [2, 3], [3, 0]]


def run(checks, n, layers, target, iters=4000, seed=0):
    start = ha.integer_init(checks, n, seed=seed, iters=iters, layers=layers)
    h, w, hh = 1.0, 24, 20
    return ha.run_job((seed, h, w, hh, start, iters, checks, n, layers, target))


def test_one_qubit_per_site_puts_no_two_qubits_on_a_site():
    checks, n = cycle4(), 4
    r, coords, it, seed, tag = run(checks, n, layers=1, target=4.0)
    mult, spacing = ha.honesty(coords, layers=1)
    assert mult == 1, f"layers=1 produced {mult} qubits on a site"
    assert spacing >= 1.0 - 1e-9
    assert mult <= 1


def test_two_per_site_is_still_allowed_at_layers_two():
    """The default must keep the behaviour the committed tool had."""
    checks, n = cycle4(), 4
    r, coords, it, seed, tag = run(checks, n, layers=2, target=7.0)
    mult, spacing = ha.honesty(coords, layers=2)
    assert mult <= 2
    assert spacing >= 1.0 - 1e-9


def test_target_reaches_the_search_not_only_the_final_check():
    """``--target`` used to be read by main() alone; the cost must use the job's target.

    A 4.0 hinge may not accept a layout the 7.0 hinge would, and a feasible
    result must respect the target it was given.
    """
    checks, n = cycle4(), 4
    for target in (4.0, 5.0, 7.0):
        r, coords, it, seed, tag = run(checks, n, layers=2, target=target)
        if tag == "feasible":
            assert r <= target + 1e-9, f"feasible at r={r} against target {target}"


def test_integer_init_sizes_its_box_for_the_capacity():
    """The one-layer start needs n distinct integer sites, not n/2."""
    checks = [[i, (i + 1) % 30] for i in range(30)]
    n = 30
    for layers in (1, 2):
        start = ha.integer_init(checks, n, iters=2000, layers=layers)
        assert len(start) == n
        if layers == 1:
            assert len({tuple(p) for p in start}) == n, "layers=1 start must be injective"


def test_honesty_rejects_a_shared_site_at_one_layer():
    shared = [[0.0, 0.0], [0.0, 0.0]]
    mult, spacing = ha.honesty(shared, layers=1)
    assert mult == 2 and mult > 1
