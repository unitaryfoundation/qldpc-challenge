"""Tests for research/gate_backfill.py (issue #11082)."""

import copy
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_HERE, os.path.join(_ROOT, "verify")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import check_codes_format  # noqa: E402
import gate_backfill as gb  # noqa: E402


def _load(slug):
    with open(os.path.join(_ROOT, "codes", f"{slug}.json"), encoding="utf-8") as f:
        return json.load(f)


def _strip_gates(doc):
    doc = copy.deepcopy(doc)
    doc["circuit"].pop("logicals", None)
    doc["circuit"].pop("gates", None)
    return doc


def test_steane_claims_verify_and_preserve_an_existing_gate():
    doc = _strip_gates(_load("7-1-3"))
    logicals, gates, added, skipped = gb.compute_claims(doc)
    assert added == ["H", "S", "CX"] and skipped == []
    assert not gb._verify_gate_block(doc, logicals, gates)

    # Preserve the existing logicals and H claim while appending S and CX.
    doc2 = copy.deepcopy(doc)
    doc2["circuit"]["logicals"] = logicals
    existing_h = next(g for g in gates if g["gate"] == "H")
    doc2["circuit"]["gates"] = [existing_h]
    logicals2, gates2, added2, skipped2 = gb.compute_claims(doc2)
    assert logicals2 == logicals
    assert added2 == ["S", "CX"]
    assert skipped2 == [["H", "already claimed"]]
    assert gates2[0] is not None and gates2[0] == existing_h
    assert [g["gate"] for g in gates2] == ["H", "S", "CX"]
    assert not gb._verify_gate_block(doc2, logicals2, gates2)


def test_weight_six_self_dual_code_skips_s():
    doc = _strip_gates(_load("18-4-4"))
    _, gates, added, skipped = gb.compute_claims(doc, ("H", "S", "CX"))
    assert "H" in added and "CX" in added
    assert any(gate == "S" and "0 mod 4" in reason for gate, reason in skipped)
    assert [g["gate"] for g in gates] == ["H", "CX"]


def test_backfill_one_writes_canonical_and_appends_notes_credit(tmp_path):
    root = tmp_path
    (root / "codes").mkdir()
    doc = _strip_gates(_load("4-2-2"))
    cb = copy.deepcopy(doc["circuit"]["contributed_by"])
    old_notes = doc["provenance"]["notes"]
    with open(root / "codes" / "4-2-2.json", "w", encoding="utf-8") as f:
        json.dump(doc, f)
    rec = gb.backfill_one("4-2-2", by=["@newcontrib"], write=True, root=str(root))
    assert rec["status"] == "verified" and rec["added"] == ["H", "S", "CX"]
    written = (root / "codes" / "4-2-2.json").read_text(encoding="utf-8")
    out = json.loads(written)
    assert written == check_codes_format.canonical(out)
    assert out["circuit"]["contributed_by"] == cb
    assert "transversal_gates" not in out
    assert out["provenance"]["notes"].startswith(old_notes)
    appended = out["provenance"]["notes"][len(old_notes) :]
    assert "@newcontrib" in appended
    assert "H, S, CX" in appended

    # Dry run leaves the file untouched.
    before = written
    rec2 = gb.backfill_one("4-2-2", by=["@newcontrib"], write=False, root=str(root))
    assert rec2["status"] == "has_gates"
    assert (root / "codes" / "4-2-2.json").read_text(encoding="utf-8") == before


def test_backfill_one_uses_top_level_block_without_a_circuit(tmp_path):
    root = tmp_path
    (root / "codes").mkdir()
    doc = _load("4-2-2")
    doc.pop("circuit")
    doc["schema_version"] = "0.7"
    old_notes = doc["provenance"]["notes"]
    with open(root / "codes" / "4-2-2.json", "w", encoding="utf-8") as f:
        json.dump(doc, f)
    rec = gb.backfill_one("4-2-2", by=["@newcontrib"], write=True, root=str(root))
    assert rec["status"] == "verified" and rec["added"] == ["H", "S", "CX"]
    written = (root / "codes" / "4-2-2.json").read_text(encoding="utf-8")
    out = json.loads(written)
    assert written == check_codes_format.canonical(out)
    assert out["schema_version"] == "0.8"
    assert "circuit" not in out
    assert [g["gate"] for g in out["transversal_gates"]["gates"]] == ["H", "S", "CX"]
    assert "X" in out["transversal_gates"]["logicals"] and "Z" in out["transversal_gates"]["logicals"]
    assert out["provenance"]["notes"].startswith(old_notes)
    appended = out["provenance"]["notes"][len(old_notes) :]
    assert "@newcontrib" in appended and "H, S, CX" in appended
    assert not gb._verify_gate_block(out, out["transversal_gates"]["logicals"], out["transversal_gates"]["gates"])

    # Re-running on the top-level entry is idempotent.
    rec2 = gb.backfill_one("4-2-2", by=["@newcontrib"], write=False, root=str(root))
    assert rec2["status"] == "has_gates"

    # An existing top-level claim is preserved while the missing gates are added.
    out_h = copy.deepcopy(out)
    out_h["transversal_gates"]["gates"] = [g for g in out_h["transversal_gates"]["gates"] if g["gate"] == "H"]
    with open(root / "codes" / "4-2-2.json", "w", encoding="utf-8") as f:
        json.dump(out_h, f)
    rec3 = gb.backfill_one("4-2-2", by=["@newcontrib"], write=True, root=str(root))
    assert rec3["status"] == "verified" and rec3["added"] == ["S", "CX"]
    assert [
        g["gate"]
        for g in json.loads((root / "codes" / "4-2-2.json").read_text(encoding="utf-8"))["transversal_gates"]["gates"]
    ] == ["H", "S", "CX"]
