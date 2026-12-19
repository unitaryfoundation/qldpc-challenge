"""The gate-coverage report lists verifiable H and S claims an entry lacks, and counts CX apart."""

import importlib.util
import json
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(_HERE))


def _script():
    spec = importlib.util.spec_from_file_location("gate_coverage_script", os.path.join(_HERE, "gate_coverage.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write(root, slug, doc):
    os.makedirs(os.path.join(root, "codes"), exist_ok=True)
    with open(os.path.join(root, "codes", f"{slug}.json"), "w", encoding="utf-8") as f:
        json.dump(doc, f)


def _steane(keep_circuit=True, **extra):
    """Return the board's Steane entry with its gate claims removed, and its circuit tier unless asked."""
    with open(os.path.join(ROOT, "codes", "7-1-3.json"), encoding="utf-8") as f:
        doc = json.load(f)
    doc.pop("transversal_gates", None)
    if keep_circuit:
        doc["circuit"] = {k: v for k, v in doc["circuit"].items() if k not in ("gates", "logicals")}
    else:
        doc.pop("circuit", None)
    doc.update(extra)
    return doc


def test_screen_finds_h_and_s_on_the_steane_code_and_nothing_on_an_asymmetric_code():
    mod = _script()
    assert mod.screen(_steane()) == ["H", "S"]
    asym = {"n": 4, "k": 2, "checks": {"X": [[0, 1]], "Z": [[0, 1, 2, 3]]}}
    assert mod.screen(asym) == []


def test_present_types_prefers_the_top_level_block():
    mod = _script()
    doc = _steane(transversal_gates={"gates": [{"gate": "H"}]}, circuit={"gates": [{"gate": "S"}]})
    assert mod.present_types(doc) == ["H"]
    assert mod.present_types(_steane(circuit={"gates": [{"gate": "S"}, {"gate": "CX"}]})) == ["CX", "S"]
    assert mod.present_types(_steane(keep_circuit=False)) == []


def test_audit_reports_the_missing_types_and_skips_circuitless_entries_by_default(tmp_path):
    mod = _script()
    root = str(tmp_path)
    _write(root, "7-1-3", _steane())
    _write(root, "7-1-3-b", _steane(keep_circuit=False))
    rows = mod.audit(root=root, slugs=["7-1-3", "7-1-3-b"])
    assert [r["slug"] for r in rows] == ["7-1-3"]
    (row,) = rows
    assert row["missing"] == ["H", "S"]
    assert row["cx_missing"] is True
    both = mod.audit(root=root, slugs=["7-1-3", "7-1-3-b"], include_circuitless=True)
    assert [r["slug"] for r in both] == ["7-1-3", "7-1-3-b"]


def test_a_present_claim_is_not_reported_missing(tmp_path):
    mod = _script()
    root = str(tmp_path)
    _write(root, "7-1-3", _steane(circuit={"gates": [{"gate": "H"}, {"gate": "S"}]}))
    (row,) = mod.audit(root=root, slugs=["7-1-3"])
    assert row["missing"] == [] and row["present"] == ["H", "S"]


def test_check_exits_nonzero_only_when_a_gap_exists(tmp_path, monkeypatch):
    mod = _script()
    root = str(tmp_path)
    _write(root, "7-1-3", _steane())
    monkeypatch.setattr(mod, "ROOT", root)
    orig = mod.audit
    monkeypatch.setattr(mod, "audit", lambda **kw: orig(root=root, **kw))
    assert mod.main(["--slugs", "7-1-3", "--check"]) == 1
    assert mod.main(["--slugs", "7-1-3"]) == 0


def test_searched_missing_lists_a_findable_claim_but_is_not_a_gap(tmp_path, monkeypatch):
    """A permutation the search finds is reported, and never makes --check fail."""
    mod = _script()
    root = str(tmp_path)
    # 12-8-2 carries a nontrivial permutation automorphism the search finds.
    with open(os.path.join(ROOT, "codes", "12-8-2.json"), encoding="utf-8") as f:
        doc = json.load(f)
    doc.pop("transversal_gates", None)
    if isinstance(doc.get("circuit"), dict):
        doc["circuit"] = {k: v for k, v in doc["circuit"].items() if k not in ("gates", "logicals")}
    _write(root, "12-8-2", doc)
    (row,) = mod.audit(root=root, slugs=["12-8-2"], search_seconds=40.0)
    assert "permutation" in row["searched_missing"]
    assert "permutation" not in row["missing"]
    monkeypatch.setattr(mod, "ROOT", root)
    orig = mod.audit
    monkeypatch.setattr(mod, "audit", lambda **kw: orig(root=root, **kw))
    # reported, but the exit status is driven by H/S gaps only
    assert mod.main(["--slugs", "12-8-2", "--check"]) == 0


def test_searched_missing_omits_a_type_the_entry_already_claims(tmp_path):
    mod = _script()
    root = str(tmp_path)
    with open(os.path.join(ROOT, "codes", "12-8-2.json"), encoding="utf-8") as f:
        doc = json.load(f)
    perm = next(
        g
        for b in (doc.get("transversal_gates"), doc.get("circuit"))
        if isinstance(b, dict)
        for g in (b.get("gates") or [])
        if g.get("gate") == "permutation"
    )
    doc.pop("transversal_gates", None)
    doc["circuit"] = {k: v for k, v in doc["circuit"].items() if k not in ("gates", "logicals")}
    doc["circuit"]["gates"] = [perm]
    _write(root, "12-8-2", doc)
    (row,) = mod.audit(root=root, slugs=["12-8-2"], search_seconds=40.0)
    assert "permutation" in row["present"]
    assert "permutation" not in row["searched_missing"]


def test_no_search_skips_the_searched_kinds_entirely(tmp_path):
    mod = _script()
    root = str(tmp_path)
    _write(root, "7-1-3", _steane())
    rows = mod.audit(root=root, slugs=["7-1-3"], search=False)
    (row,) = rows
    assert row["searched_missing"] == []
    assert mod.summarize(rows)["searched_missing_by_type"] == {"permutation": 0, "match": 0, "signed_s": 0}
    assert mod.summarize(rows)["not_searched"] == []


def test_search_targets_skip_signed_s_where_uniform_s_is_claimed():
    """signed_s is searched only where uniform S is absent (it is redundant with S)."""
    mod = _script()
    assert mod._search_targets([]) == ["permutation", "match", "signed_s"]
    assert mod._search_targets(["S"]) == ["permutation", "match"]
    assert mod._search_targets(["H"]) == ["permutation", "match", "signed_s"]
    assert mod._search_targets(["permutation"]) == ["match", "signed_s"]


def test_searched_missing_finds_signed_s_where_uniform_s_fails(tmp_path):
    """A signed_s the search finds is reported, and never makes --check fail.

    [[6,4,2]] has a weight-6 X check, so uniform S is inapplicable and a signed
    split is the only S-type gate the search can file.
    """
    mod = _script()
    root = str(tmp_path)
    with open(os.path.join(ROOT, "codes", "6-4-2.json"), encoding="utf-8") as f:
        doc = json.load(f)
    doc.pop("transversal_gates", None)
    doc["circuit"] = {k: v for k, v in doc["circuit"].items() if k not in ("gates", "logicals")}
    _write(root, "6-4-2", doc)
    (row,) = mod.audit(root=root, slugs=["6-4-2"], search_seconds=40.0)
    assert "signed_s" in row["searched_missing"]
    assert "signed_s" not in row["missing"]
