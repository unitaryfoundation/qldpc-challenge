"""The gate-set prototype reads each claim as a logical symplectic matrix and sizes the group they generate."""

import importlib.util
import itertools
import json
import math
import os

import numpy as np
import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(_HERE))


def _script():
    spec = importlib.util.spec_from_file_location("gate_set_script", os.path.join(_HERE, "gate_set.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MOD = _script()


def _load(slug):
    with open(os.path.join(ROOT, "codes", f"{slug}.json"), encoding="utf-8") as f:
        return json.load(f)


def _closure(mats):
    """Brute-force group closure of small GF(2) matrices, as the reference for Schreier-Sims."""
    eye = np.eye(len(mats[0]), dtype=np.int8)
    seen = {eye.tobytes()}
    frontier = [eye]
    while frontier:
        nxt = []
        for A in frontier:
            for M in mats:
                B = (A.astype(np.int64) @ M % 2).astype(np.int8)
                if B.tobytes() not in seen:
                    seen.add(B.tobytes())
                    nxt.append(B)
        frontier = nxt
    return len(seen)


def test_schreier_sims_orders_symmetric_and_cyclic_groups():
    for m in (3, 5, 7):
        swap = np.arange(m)
        swap[[0, 1]] = [1, 0]
        cycle = np.roll(np.arange(m), 1)
        G = MOD.PermGroup([swap, cycle], m)
        assert G.order() == math.factorial(m)
        assert G.contains(np.roll(np.arange(m), 2))
    C = MOD.PermGroup([np.roll(np.arange(6), 1)], 6)
    assert C.order() == 6
    swap = np.arange(6)
    swap[[0, 1]] = [1, 0]
    assert not C.contains(swap)


def test_the_order_of_sp2_and_sp4():
    assert MOD._sp_order(1) == 6
    assert MOD._sp_order(2) == 720


def test_steane_h_and_s_generate_the_single_qubit_clifford_group():
    row = MOD.analyse(_load("7-1-3"), "7-1-3")
    assert row["source"] in ("circuit", "transversal_gates") and row["stored_basis"]
    kinds = {g["gate"]: g["kind"] for g in row["generators"]}
    assert kinds == {"H": "hadamard", "S": "z-phase"}
    assert all(g["claim_matches"] and g["residual_ok"] for g in row["generators"])
    grp = row["group"]
    assert grp["order"] == 6 and grp["is_full_clifford_group"]
    assert grp["full_clifford_list"] == [0] and grp["global_H"] and grp["global_S"]
    assert grp["min_moved_rank"] == 1
    (cx,) = row["block_to_block"]["stored_cx"]
    assert cx["pattern"] == "identity" and cx["claim_matches"]


def test_a_diagonal_layer_is_listed_apart_from_the_group():
    """A `diagonal` layer may be non-Clifford, so it has no symplectic matrix (issue #19939)."""
    doc = _load("7-1-3")
    block, source = MOD.gate_block(doc)
    before = MOD.analyse(doc, "7-1-3")
    layer = [{"gate": "SDG", "qubits": [q]} for q in range(7)]
    claim = {"gate": "diagonal", "layer": layer, "level": 2, "width": 1}
    doc[source] = {**block, "gates": [*block["gates"], claim]}
    after = MOD.analyse(doc, "7-1-3")
    assert [g["gate"] for g in after["not_included"]] == ["diagonal"] and before["not_included"] == []
    assert after["generators"] == before["generators"] and after["group"] == before["group"]


def test_422_group_matches_brute_force_closure_and_addresses_no_single_logical():
    doc = _load("4-2-2")
    row = MOD.analyse(doc, "4-2-2")
    block, _ = MOD.gate_block(doc)
    n, k = doc["n"], doc["k"]
    HX, HZ = MOD._support_rows(doc["checks"]["X"], n), MOD._support_rows(doc["checks"]["Z"], n)
    LX, LZ, _ = MOD.basis(doc, block)
    rx, rz = MOD.tg._Reducer(HX), MOD.tg._Reducer(HZ)
    mats = [
        MOD.generator_matrix(g, i, n, k, LX, LZ, rx, rz)[0] for i, g in enumerate(block["gates"]) if g["gate"] != "CX"
    ]
    assert row["group"]["order"] == _closure(mats)
    # H acts as H on both logicals with a swap; neither logical is addressed alone
    h = next(g for g in row["generators"] if g["gate"] == "H")
    assert h["local"] and h["global_clifford"] == "H" and h["logical_permutation_cycle_type"] == [2]
    assert row["group"]["addressable_logicals"] == 0


def test_a_permutation_claim_with_a_computed_basis_matches_brute_force():
    doc = _load("8-4-2-b")
    row = MOD.analyse(doc, "8-4-2-b")
    assert row["basis"] == "gram-canonical" and not row["stored_basis"]
    (g,) = row["generators"]
    assert g["gate"] == "permutation" and g["basis_free"] and g["kind"] == "css" and g["residual_ok"]
    assert row["group"]["order"] == g["order"] == 2


def test_bounded_order_reduces_to_the_exact_order():
    k = 3
    cyc = np.eye(2 * k, dtype=np.int8)[[1, 2, 0, 4, 5, 3]]  # logical 3-cycle
    assert MOD.bounded_order(cyc, 6) == 3
    assert MOD.bounded_order(cyc, 4) is None


def test_derived_cx_is_the_identity_pattern_in_any_basis():
    doc = _load("4-2-2")
    n, k = doc["n"], doc["k"]
    HX = MOD._support_rows(doc["checks"]["X"], n)
    lx, lz = MOD.gb._new_logicals(doc)
    LX, LZ = MOD._bits_to_rows(lx, n), MOD._bits_to_rows(lz, n)
    A, ok = MOD.cx_pattern({"gate": "CX"}, 0, n, k, LX, LZ, MOD.tg._Reducer(HX))
    assert ok and np.array_equal(A, np.eye(k, dtype=np.int8))


def test_partition_keeps_a_cz_pair_together_and_splits_a_permutation():
    k = 4
    cz = np.eye(2 * k, dtype=np.int8)
    cz[0, k + 1] = cz[1, k + 0] = 1  # CZ on logicals 0 and 1
    swap = np.eye(2 * k, dtype=np.int8)[[2, 3, 0, 1, 6, 7, 4, 5]]  # swap (0 2)(1 3)
    assert MOD.partition([cz], k) == [[0, 1], [2], [3]]
    assert MOD.partition([cz, swap], k) == [[0, 1], [2, 3]]
    grp, _ = MOD.group_structure([cz, swap], k)
    assert grp["mode"] == "blocks" and grp["order"] == _closure([cz, swap])
    assert grp["block_permutation_group"]["order"] == 2


def test_local_clifford_names_cover_sp2():
    names = set()
    for M in itertools.product([0, 1], repeat=4):
        A = np.array(M, dtype=np.int8).reshape(2, 2)
        if round(np.linalg.det(A)) % 2:
            names.add(MOD._local_form(A, 1)[1][0])
    assert names == set(MOD._LOCAL_NAMES.values())


@pytest.mark.fullboard
def test_main_writes_json_for_named_slugs(tmp_path, capsys):
    out = tmp_path / "gs.json"
    assert MOD.main(["--slugs", "7-1-3", "4-2-2", "--json", str(out)]) == 0
    data = json.loads(out.read_text())
    assert data["summary"]["entries"] == 2 and data["summary"]["claim_mismatches"] == 0
    assert "7-1-3" in capsys.readouterr().out
