"""
Tests for the transversal-gate claims of the circuit block (issue #1850,
stage 1): the verifier must ACCEPT a gate that preserves the stabilizer group
and induces the claimed logical action, and REJECT a claim that is wrong in
any one way -- a wrong action, a basis that is not symplectic, a permutation
that is not one, an S on a code whose X checks are not doubly even, a
claimed gate that fixes every logical operator.

Known-good claims come from textbook facts: the Steane code has transversal
H (X <-> Z) and S (X -> Y), any CSS code has a block-to-block CX, and the
[[4,2,2]] code's qubit swap 1 <-> 2 is a logical SWAP. Each is checked through
qldpc_verify.verify, the same path CI and the site take, so the claims also
exercise the schema. The site test renders one code page with verified gates.

Run: uv run pytest verify/test_transversal_gates.py
"""

import collections
import copy
import glob
import importlib.util
import json
import os

import pytest
import qldpc_verify as qv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STEANE = json.load(open(os.path.join(ROOT, "codes", "7-1-3.json")))
FOUR22 = json.load(open(os.path.join(ROOT, "codes", "4-2-2.json")))

# a symplectic logical basis for each test code: X_i and Z_j anticommute iff
# i == j (odd overlap exactly on the diagonal)
STEANE_LOGICALS = {"X": [list(range(7))], "Z": [list(range(7))]}
FOUR22_LOGICALS = {"X": [[0, 1], [0, 2]], "Z": [[0, 2], [0, 1]]}

# the S phase condition needs a code with an X check of weight 2 mod 4: the
# [[6,4,2]] code with one weight-6 check per side, and the basis
# X_i = X_{i+1} X_5, Z_i = Z_0 Z_{i+1} (overlap {i+1} iff i == j)
SIX42 = {
    "schema_version": "0.2",
    "name": "[[6,4,2]] test code",
    "code_type": "CSS",
    "n": 6,
    "k": 4,
    "checks": {"X": [[0, 1, 2, 3, 4, 5]], "Z": [[0, 1, 2, 3, 4, 5]]},
    "distance": {
        "d": 2,
        "X": {"value": 2, "confidence": "upper_bound", "witness": [0, 1]},
        "Z": {"value": 2, "confidence": "upper_bound", "witness": [0, 1]},
    },
    "provenance": {"authors": ["@tester"], "origin": "submission", "construction": "test", "date": "2026-09-22"},
}
SIX42_LOGICALS = {"X": [[i + 1, 5] for i in range(4)], "Z": [[0, i + 1] for i in range(4)]}


def with_gates(base, logicals, gates):
    """The base code plus a circuit block carrying the gate claims. The
    memory-tier fields are schema-required and inert here: qldpc_verify does
    not open circuit files, circuit_verify does and is not under test.
    """
    doc = copy.deepcopy(base)
    doc.pop("transversal_gates", None)
    doc["schema_version"] = "0.2"
    d = doc["distance"]["d"]
    doc["circuit"] = {
        "d_circ": {s: {"value": d, "confidence": "upper_bound", "witness": list(range(d))} for s in ("X", "Z")},
        "rounds": d,
        "stim_version": "1.16.0",
        "logicals": logicals,
        "gates": gates,
    }
    return doc


def with_top_level_gates(base, logicals, gates, *, keep_circuit=False):
    """The base code plus the schema-0.8 top-level transversal_gates block
    (no circuit tier required). With keep_circuit, retain a circuit block
    stripped of gate claims to exercise the coexisting schedule case."""
    doc = copy.deepcopy(base)
    doc["schema_version"] = "0.8"
    if "circuit" in doc:
        if keep_circuit:
            doc["circuit"].pop("gates", None)
            doc["circuit"].pop("logicals", None)
        else:
            doc.pop("circuit")
    doc["transversal_gates"] = {"logicals": copy.deepcopy(logicals), "gates": copy.deepcopy(gates)}
    return doc


def status(report, label):
    return next(c["ok"] for c in report["checks"] if c["check"] == label)


def test_steane_transversal_hadamard():
    doc = with_gates(
        STEANE,
        STEANE_LOGICALS,
        [{"gate": "H", "name": "logical Hadamard", "logical_action": {"X0": ["Z0"], "Z0": ["X0"]}}],
    )
    r = qv.verify(doc)
    assert r["ok"], [c for c in r["checks"] if not c["ok"]]
    assert status(r, "transversal_logicals_valid")
    assert status(r, "gate_0_preserves_stabilizers")
    assert status(r, "gate_0_logical_action")
    [g] = r["computed"]["transversal_gates"]
    assert g["verified"] and g["gate"] == "H" and g["blocks"] == 1
    assert g["action"] == {"X0": ["Z0"], "Z0": ["X0"]}


def test_steane_transversal_s():
    # S on every qubit sends X^7 to Y^7 = X^7 Z^7 up to phase; Z is fixed
    # and may be left out of the claim
    doc = with_gates(STEANE, STEANE_LOGICALS, [{"gate": "S", "logical_action": {"X0": ["X0", "Z0"]}}])
    r = qv.verify(doc)
    assert r["ok"], [c for c in r["checks"] if not c["ok"]]
    [g] = r["computed"]["transversal_gates"]
    assert g["action"] == {"X0": ["X0", "Z0"], "Z0": ["Z0"]}


def test_block_to_block_cx_on_422():
    # CX from block A (unprimed) to block B (primed), identity pairing:
    # X_i -> X_i X_i', Z_i' -> Z_i Z_i', the rest fixed, for both logicals
    doc = with_gates(
        FOUR22,
        FOUR22_LOGICALS,
        [
            {
                "gate": "CX",
                "logical_action": {
                    "X0": ["X0", "X0'"],
                    "X1": ["X1", "X1'"],
                    "Z0'": ["Z0", "Z0'"],
                    "Z1'": ["Z1", "Z1'"],
                },
            }
        ],
    )
    r = qv.verify(doc)
    assert r["ok"], [c for c in r["checks"] if not c["ok"]]
    [g] = r["computed"]["transversal_gates"]
    assert g["blocks"] == 2 and g["verified"]
    assert g["action"]["Z0"] == ["Z0"] and g["action"]["X1'"] == ["X1'"]
    assert g["action"]["Z1'"] == ["Z1", "Z1'"]


def test_qubit_permutation_is_logical_swap_on_422():
    # swapping qubits 1 and 2 maps X0 X1 <-> X0 X2 and Z0 Z2 <-> Z0 Z1
    doc = with_gates(
        FOUR22,
        FOUR22_LOGICALS,
        [
            {
                "gate": "permutation",
                "permutation": [0, 2, 1, 3],
                "name": "logical SWAP",
                "logical_action": {"X0": ["X1"], "X1": ["X0"], "Z0": ["Z1"], "Z1": ["Z0"]},
            }
        ],
    )
    r = qv.verify(doc)
    assert r["ok"], [c for c in r["checks"] if not c["ok"]]
    [g] = r["computed"]["transversal_gates"]
    assert g["verified"] and not g["permutation_trivial"]


def test_wrong_logical_action_rejected():
    # H swaps X and Z; claiming it fixes them is a wrong claim about a gate
    # that does preserve the code, so preservation passes and the action
    # check fails, and the entry fails with it
    doc = with_gates(STEANE, STEANE_LOGICALS, [{"gate": "H", "logical_action": {"X0": ["X0"], "Z0": ["Z0"]}}])
    r = qv.verify(doc)
    assert not r["ok"]
    assert status(r, "gate_0_preserves_stabilizers")
    assert not status(r, "gate_0_logical_action")
    assert not r["computed"]["transversal_gates"][0]["verified"]

    # and a wrong CX claim (target's Z claimed fixed)
    doc = with_gates(
        FOUR22, FOUR22_LOGICALS, [{"gate": "CX", "logical_action": {"X0": ["X0", "X0'"], "X1": ["X1", "X1'"]}}]
    )
    r = qv.verify(doc)
    assert not r["ok"] and not status(r, "gate_0_logical_action")


def test_s_phase_condition_rejects_non_doubly_even_code():
    # weight-6 X check: S^6 sends X^6 to i^6 X^6 Z^6 = -(stabilizer), so the
    # gate leaves the code space although the GF(2) image is a stabilizer
    doc = with_gates(
        SIX42, SIX42_LOGICALS, [{"gate": "S", "logical_action": {f"X{i}": [f"X{i}", f"Z{i}"] for i in range(4)}}]
    )
    r = qv.verify(doc)
    assert not r["ok"]
    assert not status(r, "gate_0_preserves_stabilizers")
    assert "0 mod 4" in next(c["detail"] for c in r["checks"] if c["check"] == "gate_0_preserves_stabilizers")
    # the same code's transversal H is fine (H_X = H_Z, no phase). In this
    # basis H sends X_i = X_{i+1} X_5 to Z_{i+1} Z_5 = Z_i (Z_0 Z_5), and
    # Z_0 Z_5 = Z^6 Z_1 Z_2 Z_3 Z_4 is the product of every Z_j modulo the
    # stabilizer, so X_i goes to the product of the Z_j with j != i; the
    # naive claim X_i -> Z_i is wrong in this basis and must be rejected
    others = lambda p, i: [f"{p}{j}" for j in range(4) if j != i]  # noqa: E731
    doc = with_gates(
        SIX42,
        SIX42_LOGICALS,
        [
            {
                "gate": "H",
                "logical_action": {
                    **{f"X{i}": others("Z", i) for i in range(4)},
                    **{f"Z{i}": others("X", i) for i in range(4)},
                },
            }
        ],
    )
    r = qv.verify(doc)
    assert r["ok"], [c for c in r["checks"] if not c["ok"]]
    doc["circuit"]["gates"][0]["logical_action"] = {
        **{f"X{i}": [f"Z{i}"] for i in range(4)},
        **{f"Z{i}": [f"X{i}"] for i in range(4)},
    }
    r = qv.verify(doc)
    assert not r["ok"] and not status(r, "gate_0_logical_action")


def test_bad_logical_basis_rejected():
    # X0 and Z0 commuting (even overlap) is not a symplectic pair
    doc = with_gates(
        FOUR22,
        {"X": [[0, 1], [0, 2]], "Z": [[0, 1], [0, 2]]},
        [{"gate": "H", "logical_action": {"X0": ["Z0"], "Z0": ["X0"]}}],
    )
    r = qv.verify(doc)
    assert not r["ok"] and not status(r, "transversal_logicals_valid")
    # an operator that is not a logical (anticommutes with a check)
    doc = with_gates(
        STEANE, {"X": [[0]], "Z": [list(range(7))]}, [{"gate": "H", "logical_action": {"X0": ["Z0"], "Z0": ["X0"]}}]
    )
    r = qv.verify(doc)
    assert not r["ok"] and not status(r, "transversal_logicals_valid")


def test_malformed_permutation_and_unknown_labels_rejected():
    doc = with_gates(
        STEANE,
        STEANE_LOGICALS,
        [{"gate": "permutation", "permutation": [0, 0, 2, 3, 4, 5, 6], "logical_action": {"X0": ["X0"]}}],
    )
    r = qv.verify(doc)
    assert not r["ok"] and not status(r, "gate_0_preserves_stabilizers")
    # a primed label needs a CX; X1 needs k >= 2
    for claim in ({"X0'": ["X0"]}, {"X1": ["Z1"]}):
        doc = with_gates(STEANE, STEANE_LOGICALS, [{"gate": "H", "logical_action": claim}])
        r = qv.verify(doc)
        assert not r["ok"] and not status(r, "gate_0_logical_action")


def test_code_automorphism_with_trivial_action_rejected():
    # swapping bits 0 and 1 of q+1 permutes the Steane code's checks among
    # themselves and fixes X^7 and Z^7: an automorphism, not a logical gate
    doc = with_gates(
        STEANE,
        STEANE_LOGICALS,
        [{"gate": "permutation", "permutation": [1, 0, 2, 3, 5, 4, 6], "logical_action": {"X0": ["X0"]}}],
    )
    r = qv.verify(doc)
    assert not r["ok"]
    assert status(r, "gate_0_preserves_stabilizers")
    assert not status(r, "gate_0_logical_action")


def test_schema_requires_logicals_and_permutation():
    # an explicit action without a basis passes the schema (basis-free claims
    # need none) and is refused by the gate verifier instead
    doc = with_gates(STEANE, STEANE_LOGICALS, [{"gate": "H", "logical_action": {"X0": ["Z0"], "Z0": ["X0"]}}])
    del doc["circuit"]["logicals"]
    r = qv.verify(doc)
    assert not r["ok"] and not status(r, "transversal_logicals_valid")
    doc = with_gates(STEANE, STEANE_LOGICALS, [{"gate": "permutation", "logical_action": {"X0": ["Z0"]}}])
    assert qv.structure_errors(doc)
    doc = with_gates(STEANE, STEANE_LOGICALS, [{"gate": "T", "logical_action": {"X0": ["Z0"]}}])
    assert qv.structure_errors(doc)


def test_both_gate_locations_conflict_returns_no_computed_block():
    doc = with_gates(
        STEANE,
        STEANE_LOGICALS,
        [{"gate": "H", "logical_action": {"X0": ["Z0"], "Z0": ["X0"]}}],
    )
    doc["schema_version"] = "0.8"
    doc["transversal_gates"] = {
        "logicals": copy.deepcopy(STEANE_LOGICALS),
        "gates": [{"gate": "H", "logical_action": {"X0": ["Z0"], "Z0": ["X0"]}}],
    }
    import transversal_gates as TG

    n = doc["n"]
    checks, computed = TG.verify_gates(doc, qv._matrix(doc["checks"]["X"], n), qv._matrix(doc["checks"]["Z"], n))
    assert checks and not checks[0][1] and checks[0][0] == "transversal_gates_conflict"
    assert computed is None


def test_stabilizer_with_top_level_gates_and_old_schema_reports_one_error():
    with open(os.path.join(ROOT, "verify", "fixtures", "5-1-3.json")) as f:
        stab = json.load(f)
    stab["schema_version"] = "0.4"
    stab["transversal_gates"] = {
        "logicals": copy.deepcopy(STEANE_LOGICALS),
        "gates": [{"gate": "H", "logical_action": {"X0": ["Z0"], "Z0": ["X0"]}}],
    }
    old = qv._VALIDATOR
    try:
        qv._VALIDATOR = None
        errs = qv.structure_errors(stab)
    finally:
        qv._VALIDATOR = old
    assert errs == ["transversal gate claims are not accepted on a stabilizer entry"]


@pytest.mark.fullboard
def test_existing_board_files_still_validate():
    # the fields are optional: every committed entry passes the schema
    # unchanged, and none of them has gates, so nothing is computed for them
    bad = []
    for p in sorted(glob.glob(os.path.join(ROOT, "codes", "*.json"))):
        doc = json.load(open(p))
        if qv.structure_errors(doc):
            bad.append(os.path.basename(p))
    assert not bad, bad
    # The shared Steane baseline can itself acquire optional tiers such as
    # circuit.gates. Strip those tiers here to keep this assertion focused on
    # the backward-compatible code-only document shape.
    legacy_steane = copy.deepcopy(STEANE)
    legacy_steane.pop("circuit", None)
    legacy_steane.pop("transversal_gates", None)
    legacy_steane["schema_version"] = "0.2"
    r = qv.verify(legacy_steane)
    assert r["ok"] and "transversal_gates" not in r["computed"]


def test_site_lists_verified_gates_on_code_page(tmp_path):
    spec = importlib.util.spec_from_file_location("site_build", os.path.join(ROOT, "site", "build.py"))
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    codes = tmp_path / "codes"
    codes.mkdir()
    hostile = '"><img src=x onerror=globalThis.qldpcXssRegression=3>'
    doc = with_gates(
        STEANE,
        STEANE_LOGICALS,
        [
            {"gate": "H", "name": "logical Hadamard", "logical_action": {"X0": ["Z0"], "Z0": ["X0"]}},
            {
                "gate": "CX",
                "name": f"CX {hostile}",
                "notes": hostile,
                "logical_action": {"X0": ["X0", "X0'"], "Z0'": ["Z0", "Z0'"]},
            },
            {"gate": "permutation", "permutation": [1, 0, 2, 3, 5, 4, 6], "logical_action": {"X0": ["X0"]}},
        ],
    )
    # the third claim is a rejected automorphism: with it the entry fails
    # and never reaches the board
    (codes / "7-1-3.json").write_text(json.dumps(doc))
    build.ROOT = str(tmp_path)
    assert build.load_entries() == []
    doc["circuit"]["gates"].pop()
    (codes / "7-1-3.json").write_text(json.dumps(doc))
    [e] = build.load_entries()
    assert len(e["gates"]) == 2 and all(g["verified"] for g in e["gates"])
    page = "".join(build.detail_page(e))
    assert "transversal gates</b> 2 verified" in page
    # the site names the action it read from the verified mapping, and a
    # short mapping list stays inline beside it
    assert (
        "logical Hadamard</b> H on every qubit &middot; logical H on every logical qubit "
        "<span class=claimed>(X0 \u2192 Z0, Z0 \u2192 X0)</span>"
    ) in page
    # the free-text label renders escaped (site/test_security's coverage
    # list points here), and notes never render
    assert "CX &quot;&gt;&lt;img src=x" in page
    assert hostile not in page and "<img src=x" not in page
    assert "X0 \u2192 X0 X0&#x27;" in page
    assert "logical basis the gate actions refer to" in page


def test_top_level_gates_without_a_circuit_tier_verify():
    doc = with_top_level_gates(
        STEANE,
        STEANE_LOGICALS,
        [
            {"gate": "H", "name": "logical Hadamard", "logical_action": {"X0": ["Z0"], "Z0": ["X0"]}},
            {"gate": "S", "logical_action": {"X0": ["X0", "Z0"]}},
            {"gate": "CX", "logical_action": {"X0": ["X0", "X0'"], "Z0'": ["Z0", "Z0'"]}},
        ],
    )
    assert "circuit" not in doc
    r = qv.verify(doc)
    assert r["ok"], [c for c in r["checks"] if not c["ok"]]
    assert len(r["computed"]["transversal_gates"]) == 3
    assert all(g["verified"] for g in r["computed"]["transversal_gates"])
    assert status(r, "transversal_logicals_valid")
    assert status(r, "gate_0_logical_action")


def test_top_level_gates_may_coexist_with_a_circuit_schedule():
    doc = with_top_level_gates(
        STEANE,
        STEANE_LOGICALS,
        [{"gate": "H", "logical_action": {"X0": ["Z0"], "Z0": ["X0"]}}],
        keep_circuit=True,
    )
    assert "circuit" in doc and "gates" not in doc["circuit"] and "logicals" not in doc["circuit"]
    r = qv.verify(doc)
    assert r["ok"], [c for c in r["checks"] if not c["ok"]]
    assert len(r["computed"]["transversal_gates"]) == 1


def test_top_level_gates_schema_version_and_placement():
    base = with_top_level_gates(
        STEANE,
        STEANE_LOGICALS,
        [{"gate": "H", "logical_action": {"X0": ["Z0"], "Z0": ["X0"]}}],
    )
    doc = copy.deepcopy(base)
    doc["schema_version"] = "0.7"
    assert qv.structure_errors(doc)
    assert any("0.8" in e for e in qv.structure_errors(doc))

    # Two declarations of the same claim (top-level and in-circuit) are refused.
    doc = with_gates(STEANE, STEANE_LOGICALS, [{"gate": "H", "logical_action": {"X0": ["Z0"], "Z0": ["X0"]}}])
    doc["schema_version"] = "0.8"
    doc["transversal_gates"] = copy.deepcopy(base["transversal_gates"])
    assert qv.structure_errors(doc)

    # A missing gate list or gate type is refused by the schema. A missing
    # logical basis is not (basis-free claims need none); an explicit action
    # without one is refused by the gate verifier.
    doc = copy.deepcopy(base)
    del doc["transversal_gates"]["gates"]
    assert qv.structure_errors(doc)
    doc = copy.deepcopy(base)
    del doc["transversal_gates"]["logicals"]
    assert qv.structure_errors(doc) == []
    assert not status(qv.verify(doc), "transversal_logicals_valid")
    doc = copy.deepcopy(base)
    doc["transversal_gates"]["gates"][0]["gate"] = "T"
    assert qv.structure_errors(doc)

    # Top-level gate claims stay CSS-only.
    with open(os.path.join(ROOT, "verify", "fixtures", "5-1-3.json")) as f:
        stab = json.load(f)
    stab["schema_version"] = "0.8"
    stab["transversal_gates"] = copy.deepcopy(base["transversal_gates"])
    assert any("transversal" in e for e in qv.structure_errors(stab))


def test_top_level_wrong_gate_claim_rejected():
    doc = with_top_level_gates(
        STEANE,
        STEANE_LOGICALS,
        [{"gate": "H", "logical_action": {"X0": ["X0"], "Z0": ["Z0"]}}],
    )
    r = qv.verify(doc)
    assert not r["ok"] and status(r, "gate_0_preserves_stabilizers")
    assert not status(r, "gate_0_logical_action")


def test_site_lists_top_level_gates_without_a_circuit_section(tmp_path):
    spec = importlib.util.spec_from_file_location("site_build_top_gates", os.path.join(ROOT, "site", "build.py"))
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    codes = tmp_path / "codes"
    codes.mkdir()
    hostile = '"><img src=x onerror=globalThis.qldpcXssRegression=4>'
    doc = with_top_level_gates(
        STEANE,
        STEANE_LOGICALS,
        [
            {"gate": "H", "name": "logical Hadamard", "logical_action": {"X0": ["Z0"], "Z0": ["X0"]}},
            {
                "gate": "CX",
                "name": f"CX {hostile}",
                "notes": hostile,
                "logical_action": {"X0": ["X0", "X0'"], "Z0'": ["Z0", "Z0'"]},
            },
        ],
    )
    (codes / "7-1-3.json").write_text(json.dumps(doc))
    build.ROOT = str(tmp_path)
    [e] = build.load_entries()
    page = "".join(build.detail_page(e))
    assert "transversal gates</b> 2 verified" in page
    assert "Circuit tier</h3>" not in page
    assert "CX &quot;&gt;&lt;img src=x" in page
    assert hostile not in page and "<img src=x" not in page
    assert "logical basis the gate actions refer to" in page


# ---------------------------------------------------------------------------
# stage 2 (issue #2894): W <= 2 diagonal layers, gate type "match"
# ---------------------------------------------------------------------------

import itertools

import numpy as np


def _dense_truth(n, HX, HZ, support, pairs, clifford, X_list=(), Z_list=()):
    """Ground truth for a match claim by dense conjugation: does the layer
    send every stabilizer generator to a +1 element of the stabilizer group?
    Enumerates the group with signs, so no modelling and no convention: the
    only inputs are the 2x2 gates and the CZ matrix.
    """
    I2 = np.eye(2, dtype=complex)
    X = np.array([[0, 1], [1, 0]], dtype=complex)
    Z = np.diag([1, -1]).astype(complex)
    Hd = np.array([[1, 1], [1, -1]], dtype=complex) / np.sqrt(2)
    S = np.diag([1, 1j])
    single = {"S": S, "SHS": S @ Hd @ S, "HSH": Hd @ S @ Hd}[clifford]

    def kron(ops):
        out = np.array([[1]], dtype=complex)
        for o in ops:
            out = np.kron(out, o)
        return out

    def pauli(x, z):
        return kron([(X @ Z if (x[q] and z[q]) else X if x[q] else Z if z[q] else I2) for q in range(n)])

    def cz(i, j):
        M = np.eye(2**n, dtype=complex)
        for b in range(2**n):
            if (b >> (n - 1 - i)) & 1 and (b >> (n - 1 - j)) & 1:
                M[b, b] = -1
        if clifford == "S":
            return M
        Hn = kron([Hd if q in (i, j) else I2 for q in range(n)])
        return Hn @ M @ Hn

    U = kron([single if q in support else I2 for q in range(n)])
    for i, j in pairs:
        U = U @ cz(i, j)
    # the Pauli correction of issue #17705, applied after the layer
    U = pauli([q in X_list for q in range(n)], [q in Z_list for q in range(n)]) @ U
    zero = np.zeros(n, dtype=int)
    gens = [pauli(a, zero) for a in HX] + [pauli(zero, b) for b in HZ]
    group = []
    for bitsel in itertools.product([0, 1], repeat=len(gens)):
        G = np.eye(2**n, dtype=complex)
        for b, g in zip(bitsel, gens):
            if b:
                G = G @ g
        group.append(G)
    Ud = U.conj().T
    return all(any(np.allclose(U @ g @ Ud, G, atol=1e-9) for G in group) for g in gens)


def _matchings(n):
    out = {()}

    def rec(avail, cur):
        if len(avail) < 2:
            return
        first = avail[0]
        for other in avail[1:]:
            m = tuple(sorted(cur + [(first, other)]))
            out.add(m)
            rec([a for a in avail if a not in (first, other)], list(m))
        rec(avail[1:], cur)

    rec(list(range(n)), [])
    return [list(map(list, m)) for m in out]


def _match_verdict(base, logicals, clifford, support, pairs):
    """The verifier's preservation verdict for a match claim with a dummy
    action (the action check is separate; a trivial action is rejected
    only on the action label, which this helper ignores).
    """
    doc = with_gates(
        base,
        logicals,
        [
            {
                "gate": "match",
                "clifford": clifford,
                "support": list(support),
                "pairs": [list(p) for p in pairs],
                "logical_action": {"X0": ["X0", "Z0"]},
            }
        ],
    )
    r = qv.verify(doc)
    return status(r, "gate_0_preserves_stabilizers")


def _rows(code):
    n = code["n"]
    return (
        [[1 if q in r else 0 for q in range(n)] for r in code["checks"]["X"]],
        [[1 if q in r else 0 for q in range(n)] for r in code["checks"]["Z"]],
    )


def test_match_rule_matches_dense_conjugation_on_422_and_642():
    # T1: every support x every matching, S and SHS families, against 16x16
    # ([[4,2,2]]) and 64x64 ([[6,4,2]], whose weight-6 check makes the phase
    # term decisive) conjugation. 160 + 160 cases on [[4,2,2]], 4864 + 4864
    # on [[6,4,2]].
    for base, logicals in ((FOUR22, FOUR22_LOGICALS), (SIX42, SIX42_LOGICALS)):
        n = base["n"]
        HX, HZ = _rows(base)
        subsets = [list(c) for r in range(n + 1) for c in itertools.combinations(range(n), r)]
        for clifford in ("S", "SHS"):
            disagreements = []
            positives = 0
            for sup in subsets:
                for pairs in _matchings(n):
                    if not sup and not pairs:
                        continue  # the identity is rejected as a claim
                    truth = _dense_truth(n, HX, HZ, sup, pairs, clifford)
                    verdict = _match_verdict(base, logicals, clifford, sup, pairs)
                    positives += truth
                    if truth != verdict:
                        disagreements.append((sup, pairs, truth, verdict))
            assert not disagreements, (base["name"], clifford, disagreements[:3])
            assert positives > 0


def _agl15_core():
    """The [[20,2,6]] core of arXiv:2606.13521 Construction 4: self-dual
    group-algebra code over AGL(1,5), c = {0,1,2,4,6,7,10,16} in the paper's
    indexing ((a, b) -> 4b + j with a = 2^j mod 5; M(c)[g, h] = 1 iff
    g h^-1 in c), H a row basis of rowspan M(c), with the paper's canonical
    logicals.
    """
    import gf2

    elems, index = [], {}
    for b in range(5):
        for j in range(4):
            a = pow(2, j, 5)
            elems.append((a, b))
            index[(a, b)] = 4 * b + j

    def mul(g, h):
        (a, b), (c, d) = g, h
        return ((a * c) % 5, (a * d + b) % 5)

    def inv(g):
        a, b = g
        ai = pow(a, -1, 5)
        return (ai, (-ai * b) % 5)

    c = {0, 1, 2, 4, 6, 7, 10, 16}
    M = np.zeros((20, 20), dtype=np.int8)
    for g in elems:
        for h in elems:
            if index[mul(g, inv(h))] in c:
                M[index[g], index[h]] = 1
    R, piv = gf2.rref(M)
    H = R[: len(piv)]
    rows = [sorted(np.flatnonzero(r).tolist()) for r in H]
    assert len(rows) == 9
    LX = [[0, 2, 5, 6, 8, 10], [1, 3, 4, 5, 9, 11]]
    LZ = [[1, 3, 4, 5, 9, 11], [0, 2, 5, 6, 8, 10]]
    doc = {
        "schema_version": "0.2",
        "name": "[[20,2,6]] AGL(1,5) core (test)",
        "code_type": "CSS",
        "n": 20,
        "k": 2,
        "checks": {"X": rows, "Z": rows},
        "distance": {
            "d": 6,
            "X": {"value": 6, "confidence": "upper_bound", "witness": LX[0]},
            "Z": {"value": 6, "confidence": "upper_bound", "witness": LZ[0]},
        },
        "provenance": {"authors": ["@tester"], "origin": "submission", "construction": "test", "date": "2026-10-08"},
    }
    return doc, {"X": LX, "Z": LZ}


AGL_LAYERS = {
    # the five depth-1 generators of Construction 4 and the logical action
    # each should induce: S on logical 0 and 1, CZ on the pair, and the
    # SHS mirrors (all actions modulo stabilizers)
    "S0": (
        "S",
        [0, 1, 4, 6, 9, 10, 11, 12, 13, 15, 16, 17, 18, 19],
        [[0, 1], [4, 6], [9, 16], [10, 12], [11, 17], [13, 19], [15, 18]],
        {"X0": ["X0", "Z0"]},
    ),
    "S1": (
        "S",
        [2, 3, 4, 5, 8, 9, 10, 11, 12, 13, 14, 15, 16, 19],
        [[2, 3], [4, 5], [8, 9], [10, 15], [11, 12], [13, 14], [16, 19]],
        {"X1": ["X1", "Z1"]},
    ),
    "CZ01": ("S", list(range(20)), [], {"X0": ["X0", "Z1"], "X1": ["X1", "Z0"]}),
    "SHS0": (
        "SHS",
        [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 15, 17, 18],
        [[0, 4], [1, 18], [2, 8], [3, 9], [5, 17], [6, 15], [7, 10]],
        {"Z0": ["X0", "Z0"]},
    ),
    "SHS1": (
        "SHS",
        [0, 1, 2, 3, 4, 5, 6, 7, 9, 10, 11, 12, 18, 19],
        [[0, 10], [1, 5], [2, 19], [3, 9], [4, 11], [6, 18], [7, 12]],
        {"Z1": ["X1", "Z1"]},
    ),
}


def test_construction_4_layers_verify_on_the_agl15_core():
    # T2: all five depth-1 generators of the paper's [[20,2,6]] core pass
    # end to end with the textbook actions (logical S_0, S_1, CZ_01, and
    # the SHS mirrors); the uniform-S layer is the logical CZ
    doc, logicals = _agl15_core()
    gates = [
        {"gate": "match", "name": name, "clifford": cl, "support": sup, "pairs": pairs, "logical_action": act}
        for name, (cl, sup, pairs, act) in AGL_LAYERS.items()
    ]
    r = qv.verify(doc | {"circuit": with_gates(doc, logicals, gates)["circuit"]})
    assert r["ok"], [c for c in r["checks"] if not c["ok"]]
    comps = r["computed"]["transversal_gates"]
    assert [g["verified"] for g in comps] == [True] * 5
    assert comps[0]["clifford"] == "S" and comps[0]["support_size"] == 14
    assert comps[0]["pairs"] == 7 and comps[2]["pairs"] == 0
    assert comps[3]["action"] == {"X0": ["X0"], "X1": ["X1"], "Z0": ["X0", "Z0"], "Z1": ["Z1"]}
    # a wrong action on the same layer is rejected
    gates[0]["logical_action"] = {"X0": ["X0", "Z1"]}
    r = qv.verify(doc | {"circuit": with_gates(doc, logicals, gates)["circuit"]})
    assert not r["ok"] and not status(r, "gate_0_logical_action")


def test_match_phase_clause_is_load_bearing():
    # T3: on the [[6,4,2]] code, S on {0,1} with CZ on (2,3),(4,5) maps the
    # weight-6 X check to X^6 Z^6 (a stabilizer over GF(2)) with phase
    # i^2 (-1)^2 = -1, so the GF(2) image passes and the phase clause must
    # be what rejects it; the dense truth agrees
    HX, HZ = _rows(SIX42)
    assert not _dense_truth(6, HX, HZ, [0, 1], [[2, 3], [4, 5]], "S")
    doc = with_gates(
        SIX42,
        SIX42_LOGICALS,
        [
            {
                "gate": "match",
                "clifford": "S",
                "support": [0, 1],
                "pairs": [[2, 3], [4, 5]],
                "logical_action": {f"X{i}": [f"X{i}", f"Z{i}"] for i in range(4)},
            }
        ],
    )
    r = qv.verify(doc)
    assert not r["ok"] and not status(r, "gate_0_preserves_stabilizers")
    detail = next(c["detail"] for c in r["checks"] if c["check"] == "gate_0_preserves_stabilizers")
    assert "phase" in detail and "0 mod 4" in detail
    # adding S on all six qubits with three CZ pairs: count 6 + 6 = 12,
    # phase +1, GF(2) image zero: accepted by both
    assert _dense_truth(6, HX, HZ, list(range(6)), [[0, 1], [2, 3], [4, 5]], "S")
    assert _match_verdict(SIX42, SIX42_LOGICALS, "S", list(range(6)), [[0, 1], [2, 3], [4, 5]])


def test_uniform_match_equals_gate_s():
    # T4: {clifford S, support all, pairs []} is today's gate "S": same
    # verdict and action on the Steane code (accepted) and on [[6,4,2]]
    # (rejected on the phase clause)
    for base, logicals, action in (
        (STEANE, STEANE_LOGICALS, {"X0": ["X0", "Z0"]}),
        (SIX42, SIX42_LOGICALS, {f"X{i}": [f"X{i}", f"Z{i}"] for i in range(4)}),
    ):
        n = base["n"]
        r_s = qv.verify(with_gates(base, logicals, [{"gate": "S", "logical_action": action}]))
        r_m = qv.verify(
            with_gates(
                base,
                logicals,
                [{"gate": "match", "clifford": "S", "support": list(range(n)), "pairs": [], "logical_action": action}],
            )
        )
        assert r_s["ok"] == r_m["ok"]
        for label in ("gate_0_preserves_stabilizers", "gate_0_logical_action"):
            assert status(r_s, label) == status(r_m, label), label
        if r_s["ok"]:
            assert (
                r_s["computed"]["transversal_gates"][0]["action"] == r_m["computed"]["transversal_gates"][0]["action"]
            )


def test_malformed_match_claims_rejected():
    # T5: overlapping pairs, a self-pair, support out of range, a
    # permutation on a match, and match fields on a non-match gate
    # S on qubits 0 and 1 with CZ on (2, 3): the X check 1111 goes to
    # X^4 Z^{1100 ^ 0011} = X^4 Z^4 with count 2 + 2 = 4, phase +1; in the
    # basis X0 = X_0 X_1, X1 = X_0 X_2, Z0 = Z_0 Z_2, Z1 = Z_0 Z_1 the layer
    # sends X0 to X0 Z1 and X1 to X1 Z_0 Z_3 = X1 Z0 Z1 modulo Z^4
    good = {
        "gate": "match",
        "clifford": "S",
        "support": [0, 1],
        "pairs": [[2, 3]],
        "logical_action": {"X0": ["X0", "Z1"], "X1": ["X1", "Z0", "Z1"]},
    }
    for bad in (
        {**good, "pairs": [[2, 3], [3, 1]]},
        {**good, "pairs": [[2, 2]]},
        {**good, "support": [0, 1, 7]},
        {**good, "pairs": [[2, 9]]},
        {**good, "support": [], "pairs": []},
        {**good, "permutation": [1, 0, 2, 3]},
        {**good, "clifford": "H"},
        {"gate": "S", "support": [0, 1], "logical_action": {"X0": ["X0", "Z0"]}},
        {"gate": "match", "support": [0, 1], "pairs": [[2, 3]], "logical_action": {"X0": ["X0", "Z1"]}},
    ):
        r = qv.verify(with_gates(FOUR22, FOUR22_LOGICALS, [bad]))
        assert not r["ok"], bad
    HX, HZ = _rows(FOUR22)
    assert _dense_truth(4, HX, HZ, [0, 1], [[2, 3]], "S")
    r = qv.verify(with_gates(FOUR22, FOUR22_LOGICALS, [good]))
    assert r["ok"], [c for c in r["checks"] if not c["ok"]]
    [g] = r["computed"]["transversal_gates"]
    assert g["action"] == {"X0": ["X0", "Z1"], "X1": ["X1", "Z0", "Z1"], "Z0": ["Z0"], "Z1": ["Z1"]}


# --- basis-free claims (no logical_action, no logicals) ---------------------


def basis_free(base, gates, *, top_level=True):
    """Return the base code with basis-free gate claims and no logical basis."""
    doc = (with_top_level_gates if top_level else with_gates)(base, STEANE_LOGICALS, gates)
    (doc["transversal_gates"] if top_level else doc["circuit"]).pop("logicals")
    return doc


def test_basis_free_h_s_cx_verify_without_a_basis():
    for top in (True, False):
        doc = basis_free(STEANE, [{"gate": "H"}, {"gate": "S"}, {"gate": "CX"}], top_level=top)
        assert qv.structure_errors(doc) == []
        r = qv.verify(doc)
        assert r["ok"], [c for c in r["checks"] if not c["ok"]]
        assert not any(c["check"] == "transversal_logicals_valid" for c in r["checks"])
        gates = r["computed"]["transversal_gates"]
        assert [g["gate"] for g in gates] == ["H", "S", "CX"]
        assert all(g["verified"] and g["basis_free"] and g["action"] == {} for g in gates)


def test_basis_free_and_explicit_claims_may_share_a_block():
    doc = with_top_level_gates(
        STEANE,
        STEANE_LOGICALS,
        [{"gate": "H", "logical_action": {"X0": ["Z0"], "Z0": ["X0"]}}, {"gate": "S"}],
    )
    r = qv.verify(doc)
    assert r["ok"], [c for c in r["checks"] if not c["ok"]]
    assert status(r, "transversal_logicals_valid")
    h, s = r["computed"]["transversal_gates"]
    assert not h.get("basis_free") and h["action"] == {"X0": ["Z0"], "Z0": ["X0"]}
    assert s["basis_free"]


def test_basis_free_automorphism_rejected():
    # the Steane automorphism of test_code_automorphism_with_trivial_action_rejected,
    # now without a basis: the kernel test must still see that it fixes every logical
    doc = basis_free(STEANE, [{"gate": "permutation", "permutation": [1, 0, 2, 3, 5, 4, 6]}])
    r = qv.verify(doc)
    assert not r["ok"]
    assert status(r, "gate_0_preserves_stabilizers")
    assert not status(r, "gate_0_logical_action")


def test_basis_free_logical_swap_on_422_verifies():
    # the [[4,2,2]] swap 1 <-> 2 exchanges the logical qubits: non-trivial
    doc = basis_free(FOUR22, [{"gate": "permutation", "permutation": [0, 2, 1, 3]}])
    r = qv.verify(doc)
    assert r["ok"], [c for c in r["checks"] if not c["ok"]]


def test_basis_free_claims_keep_the_preservation_and_phase_checks():
    # H on a code whose X and Z check spaces differ leaves the code space
    shor = json.load(open(os.path.join(ROOT, "codes", "9-1-3.json")))
    r = qv.verify(basis_free(shor, [{"gate": "H"}]))
    assert not r["ok"] and not status(r, "gate_0_preserves_stabilizers")
    # S on the [[6,4,2]] code, whose weight-6 X check is 2 mod 4
    r = qv.verify(basis_free(SIX42, [{"gate": "S"}]))
    assert not r["ok"] and not status(r, "gate_0_preserves_stabilizers")


def test_site_shows_basis_free_gates_without_a_basis_section(tmp_path):
    spec = importlib.util.spec_from_file_location("site_build_basis_free", os.path.join(ROOT, "site", "build.py"))
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    codes = tmp_path / "codes"
    codes.mkdir()
    doc = basis_free(STEANE, [{"gate": "H", "name": "SWAP of logical qubits 0 and 1"}, {"gate": "CX"}])
    (codes / "7-1-3.json").write_text(json.dumps(doc))
    build.ROOT = str(tmp_path)
    [e] = build.load_entries()
    page = "".join(build.detail_page(e))
    assert "transversal gates</b> 2 verified" in page
    assert "basis-free claim" in page
    assert "logical basis the gate actions refer to" not in page
    assert build.verified_gate_kinds(e) == ["H", "CX"]
    # the verifier did not check which logical operation a basis-free claim
    # implements, so its free-text name is not shown beside "verified"
    assert "SWAP of logical qubits" not in page
    assert "<b>H</b>" in page


# ---------------------------------------------------------------------------
# stage 3 (issue #11702): signed-sublattice XS / XS^dagger, gate type "signed_s"
# ---------------------------------------------------------------------------

# a [[5,2,1]] code whose Z checks {0,1,4} and {2,3,4} share qubit 4, which no
# X check touches: XS on qubit 4 alone passes the GF(2) image and the X-check
# balance and fails only on the odd Z-check overlap (basis X0 = X_0 X_1,
# X1 = X_0 X_2 X_4, Z0 = Z_0 Z_2, Z1 = Z_4)
FIVE21 = {
    "schema_version": "0.2",
    "name": "[[5,2,1]] test code",
    "code_type": "CSS",
    "n": 5,
    "k": 2,
    "checks": {"X": [[0, 1, 2, 3]], "Z": [[0, 1, 4], [2, 3, 4]]},
    "distance": {
        "d": 1,
        "X": {"value": 2, "confidence": "upper_bound", "witness": [0, 1]},
        "Z": {"value": 1, "confidence": "upper_bound", "witness": [4]},
    },
    "provenance": {"authors": ["@tester"], "origin": "submission", "construction": "test", "date": "2026-12-18"},
}
FIVE21_LOGICALS = {"X": [[0, 1], [0, 2, 4]], "Z": [[0, 2], [4]]}

# on [[6,4,2]] any layer with the GF(2) image of S on every qubit sends
# X_i = X_{i+1} X_5 to X_i Z_{i+1} Z_5, and Z_{i+1} Z_5 = Z_i (Z_0 Z_5) with
# Z_0 Z_5 = Z_0 Z_1 Z_2 Z_3 modulo the check Z^6: X_i -> X_i prod_{j != i} Z_j
_SIX42_SIGNED_ACTION = {f"X{i}": [f"X{i}"] + [f"Z{j}" for j in range(4) if j != i] for i in range(4)}


def _signed_dense_truth(n, HX, HZ, support_a, support_b):
    """Decide a signed_s claim by dense conjugation.

    Built only from the 2x2 matrices X and S: True iff
    U = prod_A XS prod_B XS^dagger sends every stabilizer generator to a +1
    element of the signed stabilizer group.
    """
    I2 = np.eye(2, dtype=complex)
    X = np.array([[0, 1], [1, 0]], dtype=complex)
    Z = np.diag([1, -1]).astype(complex)
    S = np.diag([1, 1j])

    def kron(ops):
        out = np.array([[1]], dtype=complex)
        for o in ops:
            out = np.kron(out, o)
        return out

    def pauli(x, z):
        return kron([(X @ Z if (x[q] and z[q]) else X if x[q] else Z if z[q] else I2) for q in range(n)])

    U = kron([X @ S if q in support_a else X @ S.conj().T if q in support_b else I2 for q in range(n)])
    zero = np.zeros(n, dtype=int)
    gens = [pauli(a, zero) for a in HX] + [pauli(zero, b) for b in HZ]
    group = []
    for bitsel in itertools.product([0, 1], repeat=len(gens)):
        G = np.eye(2**n, dtype=complex)
        for b, g in zip(bitsel, gens):
            if b:
                G = G @ g
        group.append(G)
    Ud = U.conj().T
    return all(any(np.allclose(U @ g @ Ud, G, atol=1e-9) for G in group) for g in gens)


def _signed_claim(support_a, support_b, action):
    return {"gate": "signed_s", "support_a": list(support_a), "support_b": list(support_b), "logical_action": action}


def _signed_verdict(base, logicals, support_a, support_b):
    """Return the verifier's preservation verdict for a signed_s claim.

    The action check is separate and ignored here.
    """
    r = qv.verify(with_gates(base, logicals, [_signed_claim(support_a, support_b, {"X0": ["X0", "Z0"]})]))
    return status(r, "gate_0_preserves_stabilizers")


def test_single_qubit_signed_conjugations():
    # the four single-qubit facts the phase rule is built from
    X = np.array([[0, 1], [1, 0]], dtype=complex)
    Z = np.diag([1, -1]).astype(complex)
    S = np.diag([1, 1j])
    XS, XSd = X @ S, X @ S.conj().T
    assert np.allclose(XS @ X @ XS.conj().T, -1j * X @ Z)
    assert np.allclose(XS @ Z @ XS.conj().T, -Z)
    assert np.allclose(XSd @ X @ XSd.conj().T, 1j * X @ Z)
    assert np.allclose(XSd @ Z @ XSd.conj().T, -Z)


def test_signed_rule_matches_dense_conjugation():
    # every assignment of each qubit to A, B or neither (3^n - 1 nontrivial
    # cases) on [[4,2,2]], [[6,4,2]] and [[5,2,1]], against dense
    # conjugation; both phase clauses must be decisive somewhere
    for base, logicals in ((FOUR22, FOUR22_LOGICALS), (SIX42, SIX42_LOGICALS), (FIVE21, FIVE21_LOGICALS)):
        n = base["n"]
        HX, HZ = _rows(base)
        disagreements = []
        positives = 0
        for lab in itertools.product((0, 1, 2), repeat=n):
            A = [q for q in range(n) if lab[q] == 1]
            B = [q for q in range(n) if lab[q] == 2]
            if not A and not B:
                continue
            truth = _signed_dense_truth(n, HX, HZ, A, B)
            verdict = _signed_verdict(base, logicals, A, B)
            positives += truth
            if truth != verdict:
                disagreements.append((A, B, truth, verdict))
        assert not disagreements, (base["name"], disagreements[:3])
        assert positives > 0


def test_signed_s_accepts_weight_6_check_that_uniform_s_rejects():
    # [[6,4,2]]: the weight-6 X check fails uniform S (6 != 0 mod 4) but a
    # 3/3 split has |a & B| - |a & A| = 0 and the Z check overlaps A | B on
    # 6 qubits; the GF(2) action is the uniform-S one
    HX, HZ = _rows(SIX42)
    A, B = [0, 1, 2], [3, 4, 5]
    assert _signed_dense_truth(6, HX, HZ, A, B)
    r_s = qv.verify(with_gates(SIX42, SIX42_LOGICALS, [{"gate": "S", "logical_action": _SIX42_SIGNED_ACTION}]))
    assert not r_s["ok"] and not status(r_s, "gate_0_preserves_stabilizers")
    r = qv.verify(with_gates(SIX42, SIX42_LOGICALS, [_signed_claim(A, B, _SIX42_SIGNED_ACTION)]))
    assert r["ok"], [c for c in r["checks"] if not c["ok"]]
    [g] = r["computed"]["transversal_gates"]
    assert g["verified"] and g["support_a_size"] == 3 and g["support_b_size"] == 3
    assert g["action"]["X0"] == ["X0", "Z1", "Z2", "Z3"] and g["action"]["Z2"] == ["Z2"]
    detail = next(c["detail"] for c in r["checks"] if c["check"] == "gate_0_preserves_stabilizers")
    assert "XS on 3 qubits and XS^dagger on 3 qubits" in detail
    # the top-level block and a basis-free claim take the same gate
    r = qv.verify(with_top_level_gates(SIX42, SIX42_LOGICALS, [_signed_claim(A, B, _SIX42_SIGNED_ACTION)]))
    assert r["ok"], [c for c in r["checks"] if not c["ok"]]
    r = qv.verify(basis_free(SIX42, [{"gate": "signed_s", "support_a": A, "support_b": B}]))
    assert r["ok"], [c for c in r["checks"] if not c["ok"]]
    # a wrong action on the same layer is rejected
    bad = dict(_SIX42_SIGNED_ACTION, X0=["X0", "Z0"])
    r = qv.verify(with_gates(SIX42, SIX42_LOGICALS, [_signed_claim(A, B, bad)]))
    assert not r["ok"] and not status(r, "gate_0_logical_action")


def test_signed_s_sublattice_imbalance_rejected():
    # [[6,4,2]] with A | B every qubit: the GF(2) image of the X check is
    # X^6 Z^6 (a stabilizer) and the Z check overlaps A | B on 6 qubits, so
    # the X clause decides. A 5/1 split has |a & B| - |a & A| = -4, phase +1,
    # accepted; a 4/2 split has -2, phase -1, rejected
    HX, HZ = _rows(SIX42)
    assert _signed_dense_truth(6, HX, HZ, [0, 1, 2, 3, 4], [5])
    assert _signed_verdict(SIX42, SIX42_LOGICALS, [0, 1, 2, 3, 4], [5])
    assert not _signed_dense_truth(6, HX, HZ, [0, 1, 2, 3], [4, 5])
    r = qv.verify(with_gates(SIX42, SIX42_LOGICALS, [_signed_claim([0, 1, 2, 3], [4, 5], _SIX42_SIGNED_ACTION)]))
    assert not r["ok"] and not status(r, "gate_0_preserves_stabilizers")
    detail = next(c["detail"] for c in r["checks"] if c["check"] == "gate_0_preserves_stabilizers")
    assert "not balanced across the sublattices" in detail and "Z checks" not in detail


def test_signed_s_odd_overlap_z_check_rejected():
    # [[5,2,1]], XS on qubit 4 only: no X check touches 4, so the GF(2)
    # image and the X clause pass, but both Z checks overlap {4} once and
    # go to minus themselves; the Z clause alone rejects it
    HX, HZ = _rows(FIVE21)
    assert not _signed_dense_truth(5, HX, HZ, [4], [])
    r = qv.verify(with_gates(FIVE21, FIVE21_LOGICALS, [_signed_claim([4], [], {"X1": ["X1", "Z1"]})]))
    assert not r["ok"] and not status(r, "gate_0_preserves_stabilizers")
    detail = next(c["detail"] for c in r["checks"] if c["check"] == "gate_0_preserves_stabilizers")
    assert "odd number of qubits" in detail and "balanced" not in detail


def test_malformed_signed_s_claims_rejected():
    # overlapping sublattices, out-of-range and repeated qubits, the
    # identity, a permutation, a missing list, match fields on signed_s, and
    # signed_s fields on another gate: each refused by the schema or the
    # verifier, while the well-formed claim verifies
    good = _signed_claim([0, 1, 2], [3, 4, 5], _SIX42_SIGNED_ACTION)
    r = qv.verify(with_gates(SIX42, SIX42_LOGICALS, [good]))
    assert r["ok"], [c for c in r["checks"] if not c["ok"]]
    missing_b = {k: v for k, v in good.items() if k != "support_b"}
    for bad in (
        {**good, "support_b": [2, 3, 4, 5]},
        {**good, "support_a": [0, 1, 6]},
        {**good, "support_a": [0, 0, 1, 2]},
        {**good, "support_a": [], "support_b": []},
        {**good, "permutation": [0, 1, 2, 3, 4, 5]},
        missing_b,
        {**good, "support": [0]},
        {**good, "clifford": "S"},
        {"gate": "S", "support_a": [0, 1, 2], "logical_action": _SIX42_SIGNED_ACTION},
        {"gate": "match", "clifford": "S", "support": [], "pairs": [[0, 1]], "support_b": [2]},
    ):
        r = qv.verify(with_gates(SIX42, SIX42_LOGICALS, [bad]))
        assert not r["ok"], bad
    # the verifier's own range and disjointness checks, independent of the
    # schema (structure errors would stop verify before the gate check)
    import transversal_gates as TG

    HX, HZ = (np.array(m, dtype=np.int8) for m in _rows(SIX42))
    for bad, needle in (
        ({**good, "support_b": [2, 3, 4, 5]}, "in both support_a and support_b"),
        ({**good, "support_a": [0, 1, 6]}, "below n=6"),
        ({**good, "support_a": [0, 0, 1, 2]}, "distinct"),
        ({**good, "support_a": [], "support_b": []}, "the identity"),
        ({**good, "permutation": [0, 1, 2, 3, 4, 5]}, "does not take a permutation"),
        (missing_b, "needs `support_a` and `support_b`"),
    ):
        errs, _, _ = TG._gate_errors(bad, 0, 6, 4, HX, HZ, None, None, TG._Reducer(HX), TG._Reducer(HZ))
        assert any(needle in e for e in errs), (bad, errs)


def test_full_partition_with_empty_b_equals_uniform_xs():
    # A = every qubit, B empty is XS on every qubit: on the Steane code it
    # has the S verdict and action (the X clause is |a| = 0 mod 4 and the
    # Z checks have even weight)
    r_s = qv.verify(with_gates(STEANE, STEANE_LOGICALS, [{"gate": "S", "logical_action": {"X0": ["X0", "Z0"]}}]))
    r_x = qv.verify(with_gates(STEANE, STEANE_LOGICALS, [_signed_claim(range(7), [], {"X0": ["X0", "Z0"]})]))
    assert r_s["ok"] and r_x["ok"], [c for c in r_x["checks"] if not c["ok"]]
    assert r_s["computed"]["transversal_gates"][0]["action"] == r_x["computed"]["transversal_gates"][0]["action"]


def test_site_shows_a_verified_signed_s_gate(tmp_path):
    # the code page and the board chip name the new kind (the site's kind
    # tables are indexed by gate type, so a missing entry would fail the build)
    spec = importlib.util.spec_from_file_location("site_build_signed_s", os.path.join(ROOT, "site", "build.py"))
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    codes = tmp_path / "codes"
    codes.mkdir()
    doc = with_gates(SIX42, SIX42_LOGICALS, [_signed_claim([0, 1, 2], [3, 4, 5], _SIX42_SIGNED_ACTION)])
    (codes / "6-4-2.json").write_text(json.dumps(doc))
    build.ROOT = str(tmp_path)
    [e] = build.load_entries()
    # the site adds the derived block-to-block CX every CSS entry has
    assert [g["gate"] for g in e["gates"]] == ["signed_s", "CX"] and e["gates"][0]["verified"]
    page = "".join(build.detail_page(e))
    assert "XS on 3 qubits, XS^dagger on 3 qubits" in page
    assert "signed_s" in build.verified_gate_kinds(e)
    assert "gate-signed_s" in build.verified_gate_search_terms(e)


# ---------------------------------------------------------------------------
# optional Pauli correction on "match" (issue #17705)
# ---------------------------------------------------------------------------


class _DenseCode:
    """The code space of a small code as dense state vectors.

    The truth it decides has no stabilizer signs or phase conventions in it:
    a gate, given by its 2x2 and CZ matrices, is valid iff it maps the code
    space, the joint +1 eigenspace of the checks, into itself.
    """

    def __init__(self, base):
        self.base, self.n = base, base["n"]
        self.HX, self.HZ = (np.array(m, dtype=np.int8) for m in _rows(base))
        # orthonormal states sum_{s in rowspace(H_X)} |x + s> for x in ker(H_Z)
        n = self.n
        weights = 1 << np.arange(n - 1, -1, -1)
        span = {0}
        for r in self.HX:
            span |= {s ^ int(r @ weights) for s in span}
        cosets = set()
        for x in itertools.product((0, 1), repeat=n):
            if not (self.HZ @ np.array(x) % 2).any():
                cosets.add(frozenset(int(np.dot(x, weights)) ^ s for s in span))
        assert len(cosets) == 2 ** base["k"]
        self.states = np.zeros((2**n, len(cosets)), dtype=complex)
        for c, coset in enumerate(cosets):
            self.states[sorted(coset), c] = len(coset) ** -0.5

    def preserved_by(self, clifford, support, pairs, X=(), Z=(), *, correction_first=False):
        """Return True iff the layer and then the correction map the code space to itself.

        A qubit in both X and Z gets Y. `correction_first` swaps the order.
        """
        n = self.n
        PX, PY, PZ = np.array([[0, 1], [1, 0]]), np.array([[0, -1j], [1j, 0]]), np.diag([1, -1])
        Hd, S = (PX + PZ) / np.sqrt(2), np.diag([1, 1j])

        def on_qubits(ops, psi):
            for q, op in ops:
                psi = np.moveaxis(np.tensordot(op, psi, axes=(1, q)), 0, q)
            return psi

        def layer(psi):
            psi = on_qubits([(q, S if clifford == "S" else S @ Hd @ S) for q in support], psi)
            for pair in pairs:
                basis_change = [] if clifford == "S" else [(q, Hd) for q in pair]
                psi = on_qubits(basis_change, psi).copy()
                both = [slice(None)] * (n + 1)
                both[pair[0]] = both[pair[1]] = 1
                psi[tuple(both)] *= -1  # CZ
                psi = on_qubits(basis_change, psi)
            return psi

        def correction(psi):
            return on_qubits([(q, PY if q in X and q in Z else PX if q in X else PZ) for q in {*X, *Z}], psi)

        psi = self.states.reshape((2,) * n + (-1,))
        psi = layer(correction(psi)) if correction_first else correction(layer(psi))
        out = psi.reshape(2**n, -1)
        return np.allclose(self.states @ (self.states.conj().T @ out), out, atol=1e-9)

    def verdict(self, clifford, support, pairs, X=(), Z=()):
        """Return the verifier's preservation verdict; no `pauli_correction` when X and Z are empty."""
        import transversal_gates as TG

        g = _corrected(clifford, support, pairs, X, Z)
        checks, _ = TG.verify_gates(
            {"n": self.n, "k": self.base["k"], "transversal_gates": {"gates": [g]}}, self.HX, self.HZ
        )
        return dict((c[0], c[1]) for c in checks)["gate_0_preserves_stabilizers"]


def _corrected(clifford, support, pairs, X=(), Z=(), **more):
    g = {"gate": "match", "clifford": clifford, "support": list(support), "pairs": [list(p) for p in pairs], **more}
    if len(X) or len(Z):
        g["pauli_correction"] = {"X": [int(q) for q in X], "Z": [int(q) for q in Z]}
    return g


def test_corrected_match_rule_matches_dense_conjugation_on_random_corrections():
    # layers: the folds (fixed points plus transpositions of an involution
    # that maps rowspace(H_X) to rowspace(H_Z), so the GF(2) image is good and
    # only signs decide) and random ones; corrections: random X and Z lists,
    # overlapping (Y) included, half of them drawn from the logical and
    # stabilizer operators so that both verdicts are common. The truth is
    # the dense action on the code space, with no phase convention in it;
    # dense conjugation of the checks (slower) is compared on a sample.
    import gf2

    rng = np.random.default_rng(17705)
    for base in (FOUR22, SIX42, STEANE):
        code = _DenseCode(base)
        n = code.n
        matchings = _matchings(n)
        folds = []
        for pairs in matchings:
            tau = np.arange(n)
            for i, j in pairs:
                tau[i], tau[j] = j, i
            if all(gf2.in_rowspace(r[tau], code.HZ) for r in code.HX):
                folds.append(([q for q in range(n) if tau[q] == q], pairs))
        kernels = (gf2.kernel_basis(code.HZ), gf2.kernel_basis(code.HX))
        seen = {"rescued": 0, "broken": 0, "wrong": 0, "Y": 0}
        for clifford in ("S", "SHS"):
            for t in range(400):
                if t % 4:
                    support, pairs = folds[rng.integers(len(folds))]
                else:
                    support = np.flatnonzero(rng.integers(0, 2, n)).tolist()
                    pairs = matchings[rng.integers(len(matchings))]
                    if not support and not pairs:
                        continue
                lists = []
                for K in kernels:
                    vec = rng.integers(0, 2, n) if rng.integers(2) else rng.integers(0, 2, len(K)) @ K % 2
                    lists.append(np.flatnonzero(vec).tolist())
                X, Z = lists
                truth = code.preserved_by(clifford, support, pairs, X, Z)
                case = (base["name"], clifford, support, pairs, X, Z)
                assert code.verdict(clifford, support, pairs, X, Z) == truth, case
                if t % (100 if n == 7 else 10) == 1:  # and the stage 2 truth, by conjugating the checks
                    assert _dense_truth(n, code.HX, code.HZ, support, pairs, clifford, X, Z) == truth, case
                bare = code.verdict(clifford, support, pairs)
                seen["rescued"] += truth and not bare
                seen["broken"] += bare and not truth
                seen["wrong"] += not bare and not truth
                seen["Y"] += truth and bool(set(X) & set(Z))
                # the documented order: accepted claims preserve the code in either order
                if truth:
                    assert code.preserved_by(clifford, support, pairs, X, Z, correction_first=True), case
        # every outcome occurs, except that no [[4,2,2]] layer with a good
        # GF(2) image needs a correction (the count on its one weight-4 check
        # is always 0 mod 4)
        assert (seen.pop("rescued") > 0) == (base is not FOUR22)
        assert all(seen.values()), (base["name"], seen)


def test_correction_on_the_side_the_layer_fixes_is_checked():
    # S on every Steane qubit is valid. X on one qubit commutes with every X
    # check but flips the Z checks through that qubit, a sign the mod-4 count
    # on the X checks alone would miss
    code = _DenseCode(STEANE)
    everyone = list(range(7))
    assert code.verdict("S", everyone, [])
    for q in range(7):
        assert not code.verdict("S", everyone, [], X=[q])
        assert not code.preserved_by("S", everyone, [], X=[q])
        assert not code.verdict("SHS", everyone, [], Z=[q])
    # the mirror on [[6,4,2]]: uniform S needs a Z correction of odd weight
    six = _DenseCode(SIX42)
    assert not six.verdict("S", range(6), [])
    assert six.verdict("S", range(6), [], Z=[0]) and not six.verdict("S", range(6), [], Z=[0, 1])


def _bb_fold(maps):
    """Return (fixed points, pairs) of an affine involution of the 72-qubit BB code.

    Qubit 36 b + 6 i + j is (block b, i, j); maps[b] = (b', A, t) sends it to
    (b', A (i, j) + t mod 6).
    """
    tau = []
    for b2, (p, q, r, s), (t, u) in maps:
        tau += [36 * b2 + 6 * ((p * i + q * j + t) % 6) + (r * i + s * j + u) % 6 for i in range(6) for j in range(6)]
    assert all(tau[tau[q]] == q for q in range(72))
    return [q for q in range(72) if tau[q] == q], [[q, tau[q]] for q in range(72) if q < tau[q]]


# four of the eleven fold layers AutKit 0.1.0 finds on 72-12-6 that need a
# correction, as affine involutions, with the correction it supplies
BB_FOLDS = [
    (
        "S",
        ((0, (3, 5, 2, 3), (0, 0)), (1, (3, 5, 2, 3), (2, 2))),
        [0, 3, 4, 6, 11, 12, 13, 15, 19, 20, 21, 22, 25, 26, 27, 30, 31, 37, 44, 48],
    ),
    (
        "S",
        ((1, (5, 0, 0, 5), (2, 5)), (0, (5, 0, 0, 5), (2, 5))),
        [4, 5, 6, 7, 8, 9, 10, 11, 22, 23, 24, 27],
    ),
    (
        "SHS",
        ((0, (3, 2, 5, 3), (0, 0)), (1, (3, 2, 5, 3), (4, 4))),
        [0, 2, 7, 10, 12, 17, 18, 19, 21, 23, 24, 25, 26, 27, 38, 39, 40, 41, 42, 44],
    ),
    (
        "SHS",
        ((1, (5, 0, 0, 5), (2, 2)), (0, (5, 0, 0, 5), (2, 2))),
        [0, 1, 6, 9, 12, 14, 16, 17, 18, 20, 22, 23, 24, 27, 30, 31],
    ),
]


def test_72_12_6_folds_verify_with_their_correction_and_not_without():
    import transversal_gates as TG

    doc = json.load(open(os.path.join(ROOT, "codes", "72-12-6.json")))
    HX, HZ = (np.array(m, dtype=np.int8) for m in _rows(doc))

    def verdicts(gates):
        return TG.verify_gates({"n": 72, "k": 12, "transversal_gates": {"gates": gates}}, HX, HZ)

    good, bare, wrong, wrong_type = [], [], [], []
    for clifford, maps, corr in BB_FOLDS:
        support, pairs = _bb_fold(maps)
        side, other = ("Z", "X") if clifford == "S" else ("X", "Z")
        good.append(_corrected(clifford, support, pairs, **{side: corr}))
        bare.append(_corrected(clifford, support, pairs))
        wrong.append(_corrected(clifford, support, pairs, **{side: corr[1:]}))
        wrong_type.append(_corrected(clifford, support, pairs, **{other: corr}))
    checks, comp = verdicts(good)
    assert all(ok for _, ok, _ in checks), [c for c in checks if not c[1]]
    assert [c["verified"] for c in comp] == [True] * 4
    assert comp[0]["pauli_correction"] == {"X": 0, "Z": 20} and comp[2]["pauli_correction"] == {"X": 20, "Z": 0}
    for gates in (bare, wrong, wrong_type):
        checks, comp = verdicts(gates)
        assert not any(c["verified"] for c in comp)
        # the layers are otherwise fine: only the phase check refuses them
        failed = {label for label, ok, _ in checks if not ok}
        assert failed == {f"gate_{i}_preserves_stabilizers" for i in range(4)}
        assert not any("outside the stabilizer group" in d for _, ok, d in checks if not ok)
    # end to end, schema included, beside the entry's own three claims
    full = copy.deepcopy(doc)
    full["transversal_gates"]["gates"] += good
    r = qv.verify(full)
    assert r["ok"], [c for c in r["checks"] if not c["ok"]]
    full["transversal_gates"]["gates"][-1] = bare[-1]
    assert not qv.verify(full)["ok"]


def test_correction_changes_no_action_and_earns_no_extra_claim():
    action = {"X0": ["X0", "Z0"]}
    s_all = _corrected("S", range(7), [], logical_action=action)
    bare = qv.verify(with_gates(STEANE, STEANE_LOGICALS, [s_all]))
    assert bare["ok"]
    assert "pauli_correction" not in bare["computed"]["transversal_gates"][0]
    # every logical Pauli as the correction: same recorded action, nothing
    # else in the report moves but the detail text and the correction sizes
    for X, Z in ((range(7), ()), ((), range(7)), (range(7), range(7))):
        g = _corrected("S", range(7), [], X, Z, logical_action=action)
        r = qv.verify(with_gates(STEANE, STEANE_LOGICALS, [g]))
        assert r["ok"], [c for c in r["checks"] if not c["ok"]]
        [got] = copy.deepcopy(r["computed"]["transversal_gates"])
        assert got.pop("pauli_correction") == {"X": len(X), "Z": len(Z)}
        assert [got] == bare["computed"]["transversal_gates"]
        rest = {k: v for k, v in r["computed"].items() if k != "transversal_gates"}
        assert rest == {k: v for k, v in bare["computed"].items() if k != "transversal_gates"}
        # a logical Pauli in the correction is not a factor of the claimed action
        bad = {**g, "logical_action": {"X0": ["X0", "Z0"], "Z0": ["X0", "Z0"]}}
        assert not status(qv.verify(with_gates(STEANE, STEANE_LOGICALS, [bad])), "gate_0_logical_action")
        # the same layer with another correction is not a second gate, in
        # either order and with the lists permuted
        twin = _corrected("S", list(range(6, -1, -1)), [], logical_action=action)
        for gates in ([twin, g], [g, twin]):
            r = qv.verify(with_gates(STEANE, STEANE_LOGICALS, gates))
            assert not r["ok"] and not status(r, "gate_1_logical_action") and status(r, "gate_0_logical_action")
            assert [c["verified"] for c in r["computed"]["transversal_gates"]] == [True, False]
    # two uncorrected copies are judged as before this field existed
    assert qv.verify(with_gates(STEANE, STEANE_LOGICALS, [s_all, s_all]))["ok"]


def test_correction_does_not_make_a_trivial_layer_a_gate():
    # the [[3,1,1]] code with checks X0 X1 and Z0 Z1 and a free qubit 2: S on
    # qubits 0 and 1 fixes every logical, so no Pauli correction, a logical X
    # or Y on qubit 2 included, turns it into a logical gate
    import transversal_gates as TG

    HX, HZ = np.array([[1, 1, 0]], dtype=np.int8), np.array([[1, 1, 0]], dtype=np.int8)
    for X, Z in (((), ()), ((), (0,)), ((2,), (0,)), ((2,), (0, 2))):
        g = _corrected("S", [0, 1], [], X, Z)
        checks, [comp] = TG.verify_gates({"n": 3, "k": 1, "transversal_gates": {"gates": [g]}}, HX, HZ)
        assert dict((c[0], c[1]) for c in checks) == {
            "gate_0_preserves_stabilizers": bool(Z),  # the bare layer has phase i^2 = -1
            "gate_0_logical_action": False,
        }
        assert not comp["verified"]


def test_malformed_pauli_corrections_rejected():
    import jsonschema
    import transversal_gates as TG

    schema = json.load(open(os.path.join(ROOT, "schema", "code.schema.json")))
    validator = jsonschema.Draft202012Validator({"$ref": "#/$defs/transversalGate", "$defs": schema["$defs"]})
    HX, HZ = (np.array(m, dtype=np.int8) for m in _rows(SIX42))

    def errors(g):
        errs, _, comp = TG._gate_errors(
            g, 0, 6, 4, HX, HZ, None, None, TG._Reducer(HX), TG._Reducer(HZ), lambda: (np.eye(6, dtype=np.int8),) * 2
        )
        assert not (errs and comp["verified"])
        return errs

    good = _corrected("S", range(6), [], Z=[0])
    assert validator.is_valid(good) and not errors(good)
    # (value, does the schema alone refuse it); the verifier refuses all of them
    for bad, schema_refuses in (
        (None, True),
        ([], True),
        ([0], True),
        ({}, True),
        ({"Z": [0]}, True),
        ({"X": [], "Z": []}, True),
        ({"X": [], "Z": [0], "Y": []}, True),
        ({"X": None, "Z": [0]}, True),
        ({"X": [], "Z": 0}, True),
        ({"X": [], "Z": [True]}, True),
        ({"X": [False], "Z": [0]}, True),
        ({"X": [], "Z": [0.0]}, False),
        ({"X": [], "Z": ["0"]}, True),
        ({"X": [], "Z": [[0]]}, True),
        ({"X": [], "Z": [-1]}, True),
        ({"X": [], "Z": [0, 0]}, True),
        ({"X": [2, 3, 2], "Z": [0]}, True),
        ({"X": [], "Z": [6]}, False),  # the schema does not know n
    ):
        g = {**good, "pauli_correction": bad}
        assert any("pauli_correction" in e for e in errors(g)), bad
        assert validator.is_valid(g) != schema_refuses, bad
        assert not qv.verify(basis_free(SIX42, [g]))["ok"], bad
    # refused on every other kind, by the schema and by the verifier
    corr = {"X": [], "Z": [0]}
    for other in (
        {"gate": "H"},
        {"gate": "S"},
        {"gate": "CX"},
        {"gate": "permutation", "permutation": [1, 0, 2, 3, 4, 5]},
        {"gate": "signed_s", "support_a": [0, 1, 2], "support_b": [3, 4, 5]},
    ):
        assert validator.is_valid(other)
        assert not validator.is_valid({**other, "pauli_correction": corr})
        assert any("does not take a pauli_correction" in e for e in errors({**other, "pauli_correction": corr}))


def test_site_shows_the_pauli_correction(tmp_path):
    spec = importlib.util.spec_from_file_location("site_build_corrected", os.path.join(ROOT, "site", "build.py"))
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    codes = tmp_path / "codes"
    codes.mkdir()
    g = _corrected("S", range(6), [], X=[1, 2], Z=[0, 1, 3], name="fold")
    (codes / "6-4-2.json").write_text(json.dumps(basis_free(SIX42, [g])))
    build.ROOT = str(tmp_path)
    [e] = build.load_entries()
    page = "".join(build.detail_page(e))
    assert "S on 6 qubits with CZ on 0 pairs, then a Pauli correction: X on 2 and Z on 3 qubits" in page
    assert "X = [1, 2]; Z = [0, 1, 3]" in page and "Y where both" in page
    # one diagonal-layer chip, and no S chip for S on every qubit up to a Pauli
    assert build.verified_gate_kinds(e) == ["match"]


# ---------------------------------------------------------------------------
# "diagonal": T, S, Z, CS, CZ, CCZ layers, possibly non-Clifford (issue #19939)
# ---------------------------------------------------------------------------

# gate -> its diagonal, written out so the tests share no weight table with the verifier
_W8 = np.exp(2j * np.pi / 8)
_DIAGONALS = {
    "T": [1, _W8],
    "TDG": [1, _W8.conjugate()],
    "S": [1, 1j],
    "SDG": [1, -1j],
    "Z": [1, -1],
    "CS": [1, 1, 1, 1j],
    "CSDG": [1, 1, 1, -1j],
    "CZ": [1, 1, 1, -1],
    "CCZ": [1, 1, 1, 1, 1, 1, 1, -1],
}

# X check: all 8 corners of the cube; Z checks: faces. Corner q has bits q.
CUBE832 = {
    "schema_version": "0.8",
    "name": "[[8,3,2]] cube code",
    "code_type": "CSS",
    "n": 8,
    "k": 3,
    "checks": {"X": [list(range(8))], "Z": [[0, 1, 2, 3], [4, 5, 6, 7], [0, 1, 4, 5], [0, 2, 4, 6]]},
    "distance": {
        "d": 2,
        "X": {"value": 4, "confidence": "upper_bound", "witness": [0, 1, 2, 3]},
        "Z": {"value": 2, "confidence": "upper_bound", "witness": [0, 1]},
    },
    "provenance": {"authors": ["@tester"], "origin": "submission", "construction": "test", "date": "2026-12-30"},
}
# qubit q carries q + 1: X checks on the 4 bits, Z checks on the bits and their pairwise products
_RM = [[q for q in range(15) if (q + 1) >> b & 1] for b in range(4)]
RM1513 = {
    **CUBE832,
    "name": "[[15,1,3]] code",
    "n": 15,
    "k": 1,
    "checks": {"X": _RM, "Z": _RM + [sorted(set(a) & set(b)) for a, b in itertools.combinations(_RM, 2)]},
    "distance": {
        "d": 3,
        "X": {"value": 7, "confidence": "upper_bound", "witness": [q for q in range(15) if not (q + 1) & 1]},
        "Z": {"value": 3, "confidence": "upper_bound", "witness": [0, 1, 2]},
    },
}


def _layer(*gates):
    """[{gate, qubits}] from (name, qubit, ...) tuples."""
    return [{"gate": name, "qubits": list(qubits)} for name, *qubits in gates]


def _diag(layer, level=3, width=1, **more):
    return {"gate": "diagonal", "layer": layer, "level": level, "width": width, **more}


CUBE_T = _layer(*[("T" if q.bit_count() % 2 == 0 else "TDG", q) for q in range(8)])


def _diagonal_report(HX, HZ, k, gates, logicals=None):
    """({check label: (ok, detail)}, computed) straight from verify_gates, without the schema."""
    import transversal_gates as TG

    HX, HZ = np.array(HX, dtype=np.int8), np.array(HZ, dtype=np.int8)
    block = {"gates": gates} if logicals is None else {"gates": gates, "logicals": logicals}
    checks, computed = TG.verify_gates({"n": HX.shape[1], "k": k, "transversal_gates": block}, HX, HZ)
    return {c[0]: (c[1], c[2]) for c in checks}, computed


def _dense_diagonal_truth(HX, HZ, layer):
    """(preserves, level, logical diagonal) from state vectors; level and diagonal are None if not preserved.

    The layer is applied to each code state as a 2^n vector. The logical gate
    is read off the code states, and its level from conjugating the logical X
    of every basis state shift: 1 if all images are X up to a phase, 2 if all
    are X times a Pauli Z^b, 3 otherwise.
    """
    n = HX.shape[1]
    weights = 1 << np.arange(n)
    bits = np.arange(2**n)[:, None] >> np.arange(n) & 1
    phase = np.ones(2**n, dtype=complex)
    for item in layer:
        index = sum(bits[:, q] << i for i, q in enumerate(item["qubits"]))
        phase *= np.array(_DIAGONALS[item["gate"]])[index]
    span = {0}
    for row in HX:
        span |= {s ^ int(row @ weights) for s in span}
    # logical X operators picked greedily, so the code states are labelled by a in F_2^k
    shifts, reached = [], set(span)
    for v in np.flatnonzero(~(bits @ HZ.T % 2).any(axis=1)).tolist():
        if v not in reached:
            shifts.append(v)
            reached |= {v ^ r for r in reached}
    k = len(shifts)
    states = np.zeros((2**n, 2**k))
    for a in range(2**k):
        rep = 0
        for i in range(k):
            rep ^= shifts[i] * (a >> i & 1)
        states[[rep ^ s for s in span], a] = len(span) ** -0.5
    out = phase[:, None] * states
    logical = states.T @ out
    if not np.allclose(states @ logical, out, atol=1e-9):
        return False, None, None
    D = np.diag(logical)
    assert np.allclose(logical, np.diag(D))
    a = np.arange(2**k)
    characters = np.array([[(-1) ** (x & b).bit_count() for x in a] for b in a])
    level = 1
    for i in range(k):
        ratio = D[a ^ (1 << i)] * D.conj()  # the diagonal of X_i^dagger D X_i D^dagger
        ratio = ratio / ratio[0]
        if not any(np.allclose(ratio, c) for c in characters):
            return True, 3, D
        if not np.allclose(ratio, 1):
            level = 2
    return True, level, D


def _blocks_width(layer):
    """Return the largest connected block by repeated merging, independently of the verifier."""
    blocks = []
    for item in layer:
        new = set(item["qubits"])
        blocks = [b for b in blocks if not (b & new and (new.update(b) or True))] + [new]
    return max(len(b) for b in blocks)


def _assert_diagonal_matches_dense(HX, HZ, layer):
    """Compare the verifier with the dense truth for every claimed level; return the true level or 0."""
    HX, HZ = np.array(HX, dtype=np.int8), np.array(HZ, dtype=np.int8)
    k = HX.shape[1] - qv.gf2.rank(HX) - qv.gf2.rank(HZ)
    preserves, level, _ = _dense_diagonal_truth(HX, HZ, layer)
    for claimed in (2, 3):
        checks, [comp] = _diagonal_report(HX, HZ, k, [_diag(layer, claimed, _blocks_width(layer))])
        assert checks["gate_0_preserves_stabilizers"][0] == preserves, (HX, HZ, layer, checks)
        assert comp["verified"] == (preserves and level == claimed), (HX, HZ, layer, level, comp)
        if preserves:
            assert comp["level"] == level, (HX, HZ, layer, level, comp)
    return level if preserves else 0


def test_cube_code_t_layer_is_a_logical_ccz():
    doc = basis_free(CUBE832, [_diag(CUBE_T, name="logical CCZ")])
    r = qv.verify(doc)
    assert r["ok"], [c for c in r["checks"] if not c["ok"]]
    [comp] = r["computed"]["transversal_gates"]
    assert comp["level"] == 3 and comp["width"] == 1 and comp["disjoint"] and comp["action"] == {}
    assert comp["logical_counts"] == {"T": 0, "S": 0, "Z": 0, "CS": 0, "CZ": 0, "CCZ": 1}
    json.dumps(r)  # plain JSON types only
    # the dense logical gate is diagonal with one -1 among its 8 entries: CCZ
    HX, HZ = (np.array(m, dtype=np.int8) for m in _rows(CUBE832))
    preserves, level, D = _dense_diagonal_truth(HX, HZ, CUBE_T)
    assert preserves and level == 3 and np.allclose(np.sort(D.real), [-1] + [1] * 7) and np.allclose(D.imag, 0)
    # the same claim in the legacy in-circuit form, with a declared basis
    logicals = {"X": [[0, 1, 2, 3], [0, 1, 4, 5], [0, 2, 4, 6]], "Z": [[0, 4], [0, 2], [0, 1]]}
    r = qv.verify(with_gates(CUBE832, logicals, [_diag(CUBE_T)]))
    assert r["ok"], [c for c in r["checks"] if not c["ok"]]
    assert r["computed"]["transversal_gates"][0]["counts_basis"] == "declared"


@pytest.mark.parametrize(("gate", "logical"), [("T", "TDG"), ("TDG", "T")])
def test_1513_transversal_t_is_a_logical_t_dagger(gate, logical):
    layer = _layer(*[(gate, q) for q in range(15)])
    r = qv.verify(basis_free(RM1513, [_diag(layer)]))
    assert r["ok"], [c for c in r["checks"] if not c["ok"]]
    counts = r["computed"]["transversal_gates"][0]["logical_counts"]
    assert {name: c for name, c in counts.items() if c} == {"T": 1}
    HX, HZ = (np.array(m, dtype=np.int8) for m in _rows(RM1513))
    preserves, level, D = _dense_diagonal_truth(HX, HZ, layer)
    assert preserves and level == 3 and np.allclose(D, _DIAGONALS[logical])
    # one T missing, or one turned into its inverse, leaves the code space
    for broken in (layer[1:], [*_layer(("TDG" if gate == "T" else "T", 0)), *layer[1:]]):
        r = qv.verify(basis_free(RM1513, [_diag(broken)]))
        assert not r["ok"] and not status(r, "gate_0_preserves_stabilizers")


def test_clifford_layers_agree_with_the_s_and_match_types():
    # [[4,2,2]] and the Steane code: uniform S as a diagonal layer, and an S/CZ match layer
    for base in (FOUR22, STEANE, SIX42):
        HX, HZ = _rows(base)
        uniform = _layer(*[("S", q) for q in range(base["n"])])
        s = qv.verify(basis_free(base, [{"gate": "S"}]))
        d = qv.verify(basis_free(base, [_diag(uniform, 2)]))
        assert status(s, "gate_0_preserves_stabilizers") == status(d, "gate_0_preserves_stabilizers")
        assert s["ok"] == d["ok"]
        for support, pairs in (([0, 1], [[2, 3]]), ([], [[0, 1], [2, 3]]), ([0], [[1, 2]]), ([0, 3], [[1, 2]])):
            match = {"gate": "match", "clifford": "S", "support": support, "pairs": pairs}
            layer = _layer(*[("S", q) for q in support], *[("CZ", *p) for p in pairs])
            m, _ = _diagonal_report(HX, HZ, base["k"], [match])
            d, _ = _diagonal_report(HX, HZ, base["k"], [_diag(layer, 2, 2)])
            verdicts = [(r["gate_0_preserves_stabilizers"][0], r["gate_0_logical_action"][0]) for r in (m, d)]
            # the action is compared only for a layer that preserves the code
            assert verdicts[0] == verdicts[1] or verdicts[0][0] is verdicts[1][0] is False, (
                base["name"],
                support,
                pairs,
            )


def test_diagonal_rule_matches_state_vectors_on_422():
    """Random layers with every gate on [[4,2,2]], whose logical gates can only be Clifford or not preserve."""
    rng = np.random.default_rng(19939)
    HX, HZ = _rows(FOUR22)
    seen = collections.Counter()
    seen[_assert_diagonal_matches_dense(HX, HZ, _layer(("S", 0), ("S", 1), ("SDG", 2), ("SDG", 3)))] += 1
    seen[_assert_diagonal_matches_dense(HX, HZ, _layer(("CZ", 0, 1), ("CZ", 2, 3)))] += 1
    seen[_assert_diagonal_matches_dense(HX, HZ, _layer(("Z", 0), ("Z", 1)))] += 1
    for _ in range(150):
        seen[_assert_diagonal_matches_dense(HX, HZ, _random_layer(rng, 4))] += 1
    assert seen[0] > 20 and seen[1] and seen[2], seen


def _random_layer(rng, n, clifford=False):
    """Return a random well-formed layer of 1 to 6 gates on distinct qubit sets."""
    names = [g for g in _DIAGONALS if not clifford or g in ("S", "SDG", "Z", "CZ")]
    while True:
        layer, sets = [], set()
        for _ in range(rng.integers(1, 7)):
            name = str(rng.choice(names))
            arity = len(_DIAGONALS[name]).bit_length() - 1
            if arity > n:
                continue
            qubits = [int(q) for q in rng.choice(n, arity, replace=False)]
            if (key := frozenset(qubits)) not in sets:
                sets.add(key)
                layer.append({"gate": name, "qubits": qubits})
        if layer:
            return layer


def test_diagonal_rule_matches_state_vectors_on_random_codes():
    """Random CSS codes and layers: verdict, level and width against dense simulation, both ways."""
    rng = np.random.default_rng(1)
    seen = collections.Counter()
    for _ in range(700):
        n = int(rng.integers(3, 7))
        HX = rng.integers(0, 2, (int(rng.integers(0, 3)), n)).astype(np.int8)
        K = qv.gf2.kernel_basis(HX) if len(HX) else np.eye(n, dtype=np.int8)
        mix = rng.integers(0, 2, (int(rng.integers(0, 3)), len(K)))
        HZ = (mix @ K % 2).astype(np.int8).reshape(-1, n)
        seen[_assert_diagonal_matches_dense(HX, HZ, _random_layer(rng, n, clifford=rng.random() < 0.3))] += 1
    # both verdicts and every level are exercised
    assert min(seen[level] for level in (0, 1, 2, 3)) >= 30, seen


def test_diagonal_coefficients_are_the_phase_polynomial():
    """c_J from the closed form, |J| <= 3, reproduces f on every combination of random generators."""
    import transversal_gates as TG

    rng = np.random.default_rng(7)
    for _ in range(60):
        n, m = int(rng.integers(3, 8)), 5
        G = rng.integers(0, 2, (m, n)).astype(np.int8)
        layer = _random_layer(rng, n)
        errs, net = TG._diagonal_errors(_diag(layer), 0, n)
        if errs:
            assert "cancel" in errs[0]
            continue
        phase = TG._PhaseLayer(net)
        coefficients = {}
        for i in range(m):
            single, pairs, triples = phase.coefficients(G[i], G[i + 1 :])
            coefficients[(i,)] = single
            for j in range(i + 1, m):
                coefficients[i, j] = int(pairs[j - i - 1])
                for h in range(j + 1, m):
                    coefficients[i, j, h] = 4 * int(triples[j - i - 1, h - i - 1])
        for t in itertools.product((0, 1), repeat=m):
            v = np.array(t) @ G % 2
            truth = np.prod([_DIAGONALS[g["gate"]][-1] for g in layer if all(v[q] for q in g["qubits"])] or [1])
            total = sum(c for J, c in coefficients.items() if all(t[j] for j in J))
            assert np.isclose(truth, _W8**total)


def _parity_phase_layer(blocks, zs):
    """T^(+-1) of the parity of each 4-qubit block, and Z on `zs`, written as T, CS and CCZ gates.

    The parity of bits is sum_B (-2)^(|B|-1) prod B, so T on it is T on each
    bit, CS^dagger on each pair and CCZ on each triple (the 4-fold term is 0 mod 8).
    """
    out = [("Z", q) for q in zs]
    for start, sign in blocks:
        block = range(start, start + 4)
        out += [("T" if sign > 0 else "TDG", q) for q in block]
        out += [("CSDG" if sign > 0 else "CS", *p) for p in itertools.combinations(block, 2)]
        out += [("CCZ", *t) for t in itertools.combinations(block, 3)]
    return _layer(*out)


def test_board_entry_64_20_8_has_a_width_4_non_clifford_layer():
    """Accept a level-3 layer on codes/64-20-8.json, the first case of issue #19939.

    The layer is not the paper's: it was found by solving c_J = 0 over Z/8 for
    gates inside the blocks {4i, .., 4i + 3}.
    """
    with open(os.path.join(ROOT, "codes", "64-20-8.json"), encoding="utf-8") as f:
        HX, HZ = _rows(json.load(f))
    blocks = [(16, -1), (20, 1), (24, 1), (28, -1), (32, 1), (36, -1), (40, -1), (44, 1)]
    layer = _parity_phase_layer(blocks, [3, 5, 10, 12, 16, 18, 21, 22, 24, 25, 32, 33, 35, 37, 40, 44, 45, 46])
    checks, [comp] = _diagonal_report(HX, HZ, 20, [_diag(layer, 3, 4)])
    assert comp["verified"] and comp["level"] == 3 and comp["width"] == 4 and not comp["disjoint"], checks
    assert comp["logical_counts"]["CCZ"] > 0

    def phase(v, gates):
        return np.prod([_DIAGONALS[g["gate"]][-1] for g in gates if all(v[q] for q in g["qubits"])] or [1])

    rng = np.random.default_rng(64)
    K, SX = qv.gf2.kernel_basis(np.array(HZ)), np.array(HX)
    pairs = [(rng.integers(0, 2, len(K)) @ K % 2, rng.integers(0, 2, len(SX)) @ SX % 2) for _ in range(200)]
    assert all(np.isclose(phase(v, layer), phase(v ^ x, layer)) for v, x in pairs)
    for drop in (0, 20, 30, len(layer) - 1):
        broken = layer[:drop] + layer[drop + 1 :]
        checks, _ = _diagonal_report(HX, HZ, 20, [_diag(broken, 3, 4)])
        assert not checks["gate_0_preserves_stabilizers"][0]
        assert not all(np.isclose(phase(v, broken), phase(v ^ x, broken)) for v, x in pairs)


def test_diagonal_wrong_level_width_and_trivial_layers_rejected():
    uniform_s = _layer(*[("S", q) for q in range(7)])
    assert qv.verify(basis_free(STEANE, [_diag(uniform_s, 2)]))["ok"]
    for base, layer, level, width, label, words in (
        (STEANE, uniform_s, 3, 1, "gate_0_logical_action", "claimed level 3, but the logical action is Clifford"),
        (CUBE832, CUBE_T, 2, 1, "gate_0_logical_action", "claimed level 2, but the logical action is non-Clifford"),
        (CUBE832, CUBE_T, 3, 2, "gate_0_preserves_stabilizers", "claimed width 2"),
        # a logical Pauli, and a Z check (the identity)
        (CUBE832, _layer(("Z", 0), ("Z", 1)), 3, 1, "gate_0_logical_action", "logical Pauli or the identity"),
        (
            CUBE832,
            _layer(*[("Z", q) for q in range(4)]),
            2,
            1,
            "gate_0_logical_action",
            "logical Pauli or the identity",
        ),
    ):
        r = qv.verify(basis_free(base, [_diag(layer, level, width)]))
        assert not r["ok"] and not r["computed"]["transversal_gates"][0]["verified"]
        [detail] = [c["detail"] for c in r["checks"] if c["check"] == label and not c["ok"]]
        assert words in detail


def test_diagonal_width_is_the_largest_coupled_block():
    import transversal_gates as TG

    for gates, width, disjoint in (
        ([("T", 0), ("T", 5)], 1, True),
        ([("T", 0), ("CZ", 1, 2), ("CCZ", 3, 4, 5)], 3, True),
        ([("T", 0), ("S", 0)], 1, False),
        ([("CS", 0, 1), ("CZ", 0, 1)], 2, False),
        ([("CZ", 0, 1), ("CZ", 2, 3), ("CZ", 4, 5), ("CZ", 1, 2)], 4, False),
        ([("CZ", 0, 1), ("CZ", 2, 3), ("CZ", 4, 5), ("CCZ", 1, 2, 4)], 6, False),
    ):
        layer = _layer(*gates)
        _, net = TG._diagonal_errors(_diag(layer), 0, 6)
        assert TG._diagonal_width(net) == _blocks_width(layer) == width
        # no checks at all: every layer preserves the (trivial) code space
        none = np.zeros((0, 6), dtype=np.int8)
        _, [comp] = _diagonal_report(none, none, 6, [_diag(layer, 3, width)])
        assert comp["width"] == width and comp["disjoint"] is disjoint


def test_same_diagonal_layer_claimed_twice_rejected():
    other = [*CUBE_T, *_layer(("Z", 0), ("Z", 1))]  # the same gate times a logical Pauli
    for second in (list(reversed(CUBE_T)), other):
        checks, computed = _diagonal_report(*_rows(CUBE832), 3, [_diag(CUBE_T), _diag(second)])
        assert computed[0]["verified"] and not computed[1]["verified"]
        assert "claimed once" in checks["gate_1_logical_action"][1]


def test_oversize_diagonal_claims_are_refused():
    import transversal_gates as TG

    m = TG.DIAGONAL_MAX_GENERATORS
    layer = _layer(("T", 0))
    for n, ok in ((m, True), (m + 1, False)):
        none = np.zeros((0, n), dtype=np.int8)
        checks, [comp] = _diagonal_report(none, none, n, [_diag(layer)])
        assert comp["verified"] is ok
        assert ok or f"the limit is {m}" in checks["gate_0_preserves_stabilizers"][1]
    HX, HZ = _rows(CUBE832)
    checks, _ = _diagonal_report(HX, HZ, 3, [_diag(layer * (TG.DIAGONAL_MAX_GATES + 1))])
    assert f"the limit is {TG.DIAGONAL_MAX_GATES}" in checks["gate_0_preserves_stabilizers"][1]
    checks, _ = _diagonal_report(HX, HZ, 3, [_diag(CUBE_T)] * (TG.DIAGONAL_MAX_CLAIMS + 1))
    assert not checks["diagonal_claims_within_limit"][0]


def test_malformed_diagonal_claims_rejected():
    """The schema refuses each, and the verifier on its own returns an error, never an exception."""
    HX, HZ = _rows(CUBE832)
    good = _diag(CUBE_T)
    assert qv.verify(basis_free(CUBE832, [good]))["ok"]

    def layer(item):
        return {**good, "layer": [item]}

    schema_bad = [
        *({k: v for k, v in good.items() if k != key} for key in ("layer", "level", "width")),
        *({**good, "layer": bad} for bad in ([], None, "T", {}, 3, [3], [["T", [0]]], [None])),
        *({**good, "level": bad} for bad in (0, 1, 4, "3", None, [3], 2.5)),
        *({**good, "width": bad} for bad in (0, -1, "1", None, [1], 1.5)),
        *(layer({"gate": bad, "qubits": [0]}) for bad in ("H", "t", "CCCZ", None, 3, ["T"], {})),
        *(layer({"gate": "T", "qubits": bad}) for bad in ([], [-1], ["0"], [0.5], [None], [[0]], None, 0, "0")),
        layer({"gate": "T"}),
        layer({"gate": "T", "qubits": [0], "power": 2}),
        layer({"gate": "CZ", "qubits": [1, 1]}),
        layer({"gate": "CCZ", "qubits": [0, 1, 2, 3]}),
        {**good, "permutation": list(range(8))},
        {**good, "logical_action": {"X0": ["X0"]}},
        {**good, "pauli_correction": {"X": [0], "Z": []}},
    ]
    verifier_bad = [
        layer({"gate": "T", "qubits": [8]}),
        layer({"gate": "T", "qubits": [True]}),
        layer({"gate": "T", "qubits": [0, 1]}),
        layer({"gate": "CZ", "qubits": [0]}),
        layer({"gate": "CCZ", "qubits": [0, 1]}),
        {**good, "level": True},
        {**good, "width": True},
        {**good, "layer": [*CUBE_T, CUBE_T[0]]},
        {**good, "layer": [*CUBE_T, *_layer(("CZ", 0, 1), ("CZ", 1, 0))]},
        {**good, "layer": [*CUBE_T, *_layer(("TDG", 0))]},
        {**good, "layer": _layer(("CS", 0, 1), ("CS", 2, 3), ("CSDG", 1, 0))},
    ]
    for g in schema_bad + verifier_bad:
        checks, computed = _diagonal_report(HX, HZ, 3, [g])
        assert any(not ok for ok, _ in checks.values()), g
        assert not any(comp["verified"] for comp in computed), g
        assert not qv.verify(basis_free(CUBE832, [g]))["ok"], g
    for g in schema_bad:
        assert qv.structure_errors(basis_free(CUBE832, [g])), g
    # the fields are refused on every other kind
    for key in ("layer", "level", "width"):
        assert qv.structure_errors(basis_free(CUBE832, [{"gate": "S", key: good[key]}]))


def test_diagonal_basis_that_does_not_generate_the_kernel_is_refused():
    """A wrong k with a matching declared basis would leave part of ker(H_Z) untested."""
    logicals = {"X": [[0, 1, 2, 3]], "Z": [[0, 4]]}
    checks, [comp] = _diagonal_report(*_rows(CUBE832), 1, [_diag(CUBE_T)], logicals)
    assert checks["transversal_logicals_valid"][0] and not comp["verified"]
    assert "do not generate ker(H_Z)" in checks["gate_0_preserves_stabilizers"][1]


def test_site_shows_a_verified_diagonal_layer(tmp_path):
    spec = importlib.util.spec_from_file_location("site_build_diagonal", os.path.join(ROOT, "site", "build.py"))
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    codes = tmp_path / "codes"
    codes.mkdir()
    (codes / "8-3-2.json").write_text(json.dumps(basis_free(CUBE832, [_diag(CUBE_T, name="<b>CCZ</b>")])))
    build.ROOT = str(tmp_path)
    [e] = build.load_entries()
    page = "".join(build.detail_page(e))
    assert "phase layer of 8 gates on 8 qubits, width 1, gates on disjoint qubits" in page
    assert "non-Clifford logical gate (level 3)" in page and "1 CCZ" in page and "TDG[1]" in page
    assert "<b>CCZ</b>" not in page
    assert build.verified_gate_kinds(e) == ["diagonal"]
    terms = build.verified_gate_search_terms(e).split()
    assert {"with-gates", "gate-diagonal", "non-clifford"} <= set(terms)
    # a Clifford layer gets the same chip and no non-clifford term
    e["gates"][0]["level"] = 2
    assert "non-clifford" not in build.verified_gate_search_terms(e)
