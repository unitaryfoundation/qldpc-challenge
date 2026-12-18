"""The gate-discovery tool finds and verifies `permutation` and `match` claims an entry admits."""

import importlib.util
import json
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(_HERE))


def _script():
    spec = importlib.util.spec_from_file_location("gate_discovery_script", os.path.join(_HERE, "gate_discovery.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _entry(slug):
    with open(os.path.join(ROOT, "codes", f"{slug}.json"), encoding="utf-8") as f:
        return json.load(f)


def test_refine_pools_qubits_a_permutation_could_swap():
    mod = _script()
    doc = _entry("4-2-2")
    HX, HZ, n = mod._incidence(doc)
    # the rotated toric code is vertex-transitive: one class of all four qubits
    colours = mod._refine_colour(HX, HZ, n, {})
    assert len(set(colours.values())) == 1


def test_check_image_ok_accepts_a_known_automorphism_and_the_identity():
    mod = _script()
    doc = _entry("4-2-2")
    HX, HZ, n = mod._incidence(doc)
    assert mod._check_image_ok(HX, HZ, list(range(n)))
    assert mod._check_image_ok(HX, HZ, [1, 2, 3, 0])


def test_check_image_ok_rejects_a_non_automorphism():
    mod = _script()
    # the Steane code's checks are not invariant under every relabeling
    doc = _entry("7-1-3")
    HX, HZ, n = mod._incidence(doc)
    assert mod._check_image_ok(HX, HZ, list(range(n)))
    assert not mod._check_image_ok(HX, HZ, [1, 0, 2, 3, 4, 5, 6])


def test_permutation_search_finds_a_verified_claim_on_a_transitive_code():
    mod = _script()
    doc = _entry("4-2-2")
    found = None
    for cand in mod.permutation_candidates(doc, max_seconds=10, max_candidates=20):
        if mod._verify_claim(doc, {"gate": "permutation", "permutation": cand}):
            found = cand
            break
    assert found is not None
    assert found != list(range(doc["n"]))


def test_match_search_finds_a_verified_claim_on_a_self_dual_code():
    mod = _script()
    doc = _entry("4-2-2")
    claim = mod.find_match(doc, max_seconds=15)
    assert claim is not None and claim["gate"] == "match"
    assert mod._verify_claim(doc, claim)


def test_the_steane_code_admits_no_permutation_gate_beyond_its_logical_group():
    # Steane's permutation automorphisms act trivially on its single logical
    # qubit, so the verifier refuses them as gates; the search may still find
    # check automorphisms, none of which verify.
    mod = _script()
    doc = _entry("7-1-3")
    verifiable = [
        cand
        for cand in mod.permutation_candidates(doc, max_seconds=10, max_candidates=20)
        if mod._verify_claim(doc, {"gate": "permutation", "permutation": cand})
    ]
    assert verifiable == []


def test_discover_skips_a_stabilizer_entry():
    mod = _script()
    out = mod.discover("7-1-3", kinds=("permutation",))
    assert out["slug"] == "7-1-3"
    assert "found" in out


def test_signed_s_search_finds_a_verified_claim_where_uniform_s_fails():
    # [[6,4,2]]: the weight-6 X check fails uniform S (6 != 0 mod 4) but a
    # signed split verifies (module docstring of the verifier, #12003)
    mod = _script()
    doc = _entry("6-4-2")
    claim = mod.find_signed_s(doc, max_seconds=15)
    assert claim is not None and claim["gate"] == "signed_s"
    assert claim["support_a"] and claim["support_b"]
    assert mod._verify_claim(doc, claim)


def test_signed_s_search_never_reports_the_degenerate_uniform_split():
    # A = every qubit, B empty is uniform S, a separate claim type; the finder
    # must return a genuine split or nothing
    mod = _script()
    for slug in ("4-2-2", "6-4-2"):
        doc = _entry(slug)
        claim = mod.find_signed_s(doc, max_seconds=15)
        assert claim is not None
        assert claim["support_a"] and claim["support_b"]
        assert mod._verify_claim(doc, claim)
