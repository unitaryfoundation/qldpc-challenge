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
