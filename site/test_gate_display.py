"""Verified transversal gates on the board table (issue #11082)."""

import glob
import importlib.util
import json
import os

import pytest
import site_detail
import site_rules

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_site_build():
    spec = importlib.util.spec_from_file_location("site_build_gate_display", os.path.join(ROOT, "site", "build.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _build(tmp_path, docs):
    build = load_site_build()
    codes = tmp_path / "codes"
    codes.mkdir()
    for slug, doc in docs.items():
        with open(codes / f"{slug}.json", "w") as f:
            json.dump(doc, f)
    build.ROOT = str(tmp_path)
    build.DOCS = str(tmp_path / "docs")
    build.CERTS = str(tmp_path / "certs")
    os.makedirs(os.path.join(build.DOCS, "codes"), exist_ok=True)
    build.build()
    return build


def test_verified_gate_kinds_keeps_only_verified_claims_in_chip_order():
    build = load_site_build()
    e = {"gates": [{"gate": "S", "verified": True}, {"gate": "H", "verified": True}, {"gate": "CX", "verified": False}]}
    assert build.verified_gate_kinds(e) == ["H", "S"]
    assert build.verified_gate_kinds({"gates": []}) == []
    assert build.verified_gate_kinds({}) == []


def test_a_verified_gate_gets_a_chip_search_terms_and_a_tab(tmp_path):
    with open(os.path.join(ROOT, "codes", "7-1-3.json")) as f:
        steane = json.load(f)
    with open(os.path.join(ROOT, "verify", "fixtures", "72-6-6.json")) as f:
        plain = json.load(f)
    build = _build(tmp_path, {"7-1-3": steane, "72-6-6": plain})
    with open(os.path.join(build.DOCS, "index.html")) as f:
        index = f.read()
    # one row carries the chips (H, S, CX on 7-1-3); its search terms hold the filter tokens
    assert index.count('class="tchip gate"') == 3
    assert 'href="?q=gate-h"' in index
    assert "logical Hadamard" in index
    assert "with-gates gate-h" in index
    assert "hadamard" in index.lower()
    assert 'data-q="with-gates"' in index
    with open(os.path.join(build.DOCS, "codes", build.INDEX_MANIFEST)) as f:
        manifest = json.load(f)
    by_id = {row["id"]: row for row in manifest["codes"]}
    assert by_id["7-1-3"]["gates"] == ["H", "S", "CX"]
    assert by_id["72-6-6"]["gates"] == []


def test_no_tab_without_a_verified_gate(tmp_path):
    with open(os.path.join(ROOT, "verify", "fixtures", "72-6-6.json")) as f:
        plain = json.load(f)
    build = _build(tmp_path, {"72-6-6": plain})
    with open(os.path.join(build.DOCS, "index.html")) as f:
        index = f.read()
    assert 'data-q="with-gates"' not in index
    assert 'class="tchip gate"' not in index


build = load_site_build()


def _summary(action):
    return site_detail.gate_action_summary(*site_detail.gate_action_matrix(action))


def test_the_action_summary_names_the_common_logical_cliffords():
    assert _summary({"X0": ["Z0"], "Z0": ["X0"]}) == "logical H on every logical qubit"
    assert _summary({"X0": ["Z1"], "X1": ["Z0"], "Z0": ["X1"], "Z1": ["X0"]}) == (
        "logical H on every logical qubit composed with a permutation of the logical qubits"
    )
    assert _summary({"X0": ["Z0", "Z1"], "X1": ["Z1"], "Z0": ["X0"], "Z1": ["X0", "X1"]}) == (
        "logical H on every logical qubit composed with a logical CNOT circuit"
    )
    assert _summary({"X0": ["X0", "Z0"]}) == "logical S on every logical qubit"
    assert _summary({"X0": ["X0", "Z1"], "X1": ["X1", "Z0"], "X2": ["X2", "Z2"]}) == (
        "logical S on 1 logical qubit and CZ on 1 pair"
    )
    # the Hadamard conjugate of a phase layer: Z_i -> Z_i X_j and Z_j -> Z_j X_i
    # with every X fixed is CZ conjugated by H on both qubits, and Z_i -> Z_i X_i
    # is HSH
    assert _summary({"Z0": ["Z0", "X1"], "Z1": ["Z1", "X0"], "Z2": ["Z2", "X2"]}) == (
        "logical HSH on 1 logical qubit and CZ conjugated by H on both qubits on 1 pair"
    )
    assert _summary({"X0": ["X0", "X0'"], "Z0'": ["Z0", "Z0'"]}) == (
        "logical CNOT from each logical qubit of one block to its partner in the other"
    )
    assert _summary({"X0": ["X1"], "X1": ["X0"], "Z0": ["Z1"], "Z1": ["Z0"]}) == (
        "permutes the logical qubits (2 qubits moved)"
    )


def test_the_action_matrix_puts_images_in_rows_x_part_first():
    qubits, rows = site_detail.gate_action_matrix({"X0": ["Z1"], "Z1": ["X0", "Z1"]})
    assert qubits == [(0, 0), (0, 1)]
    # rows X0, X1, Z0, Z1; bits X0, X1, Z0, Z1
    assert rows == [0b1000, 0b0010, 0b0100, 0b1001]


def test_a_long_action_is_summarized_and_drawn_not_inlined():
    k = 30
    action = {f"X{i}": [f"X{i}"] + [f"Z{j}" for j in range(k) if j != i] for i in range(k)}
    qubits, rows = site_detail.gate_action_matrix(action)
    assert site_detail.gate_action_summary(qubits, rows) == f"logical CZ on {k * (k - 1) // 2} pairs"
    svg = site_detail.gate_action_svg(qubits, rows)
    assert svg.startswith("<svg") and 'aria-label="logical action matrix, 60 by 60"' in svg


@pytest.mark.board
def test_every_verified_gate_on_the_board_gets_a_named_summary():
    """No committed claim falls back to "a general logical Clifford"."""
    fallback = []
    for path in sorted(glob.glob(os.path.join(ROOT, "codes", "*.json"))):
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        circ = doc.get("circuit") if isinstance(doc.get("circuit"), dict) else {}
        src = doc["transversal_gates"] if isinstance(doc.get("transversal_gates"), dict) else circ
        for i, g in enumerate(src.get("gates") or []):
            action = g.get("logical_action")
            if not action:
                continue  # a basis-free claim carries no action to name
            if site_detail.gate_action_summary(*site_detail.gate_action_matrix(action)) == "a general logical Clifford":
                fallback.append(f"{os.path.basename(path)} gates[{i}]")
    assert not fallback, f"claims with no named summary: {fallback}"


def test_derived_cx_for_a_css_code_with_a_verified_basis_and_no_stored_cx():
    """A block-to-block CX is derived for a basis-bearing CSS code (issue #11597)."""
    import sys

    sys.path.insert(0, os.path.join(ROOT, "verify"))
    import qldpc_verify

    build = load_site_build()

    def entry_for(path):
        with open(os.path.join(ROOT, "codes", path)) as f:
            doc = json.load(f)
        rep = qldpc_verify.verify(doc, refute=False)
        gates = rep["computed"].get("transversal_gates") or []
        return {"code_type": doc.get("code_type", "CSS"), "doc": doc, "gates": gates}, rep

    # 18-4-4 is a circuitful CSS entry with a declared logical basis and no stored CX
    e, rep = entry_for("18-4-4.json")
    assert not any(g.get("gate") == "CX" for g in e["gates"]), "the entry stores no CX"
    cx = build.derived_cx_gate(e, rep)
    assert cx is not None
    assert cx["gate"] == "CX" and cx["blocks"] == 2 and cx["verified"] and cx["derived"]
    assert cx["action"]["X0"] == ["X0", "X0'"] and cx["action"]["Z0'"] == ["Z0", "Z0'"]
    # the action matches exactly what the verifier computes for a stored CX of the same k
    _, rep_stored = entry_for("20-2-6.json")
    verifier_cx = next(g for g in rep_stored["computed"]["transversal_gates"] if g["gate"] == "CX")
    assert site_rules.derived_cx_action(2) == verifier_cx["action"]


def test_derived_cx_is_suppressed_by_a_stored_claim_and_by_a_missing_basis():
    import sys

    sys.path.insert(0, os.path.join(ROOT, "verify"))
    import qldpc_verify

    build = load_site_build()

    def entry_for(path):
        with open(os.path.join(ROOT, "codes", path)) as f:
            doc = json.load(f)
        rep = qldpc_verify.verify(doc, refute=False)
        gates = rep["computed"].get("transversal_gates") or []
        return {"code_type": doc.get("code_type", "CSS"), "doc": doc, "gates": gates}, rep

    # a stored CX claim: the verifier's own entry wins, nothing is derived
    e, rep = entry_for("20-2-6.json")
    assert any(g.get("gate") == "CX" and g.get("verified") for g in e["gates"])
    assert build.derived_cx_gate(e, rep) is None
    # no declared logical basis: there is no action to write a CX claim in
    e, rep = entry_for("7-1-3.json")
    assert build.derived_cx_gate(e, rep) is None
