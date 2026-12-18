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


def _as_legacy(doc):
    """Return ``doc`` with its gate claims in the legacy in-circuit form.

    The #11597 migration moves every board entry's claims to the top-level
    ``transversal_gates`` block, so a test of the legacy path builds its own
    legacy entry instead of finding one on the board.
    """
    doc = copy.deepcopy(doc)
    block = doc.pop("transversal_gates", None)
    if block is not None:
        for key in ("logicals", "gates"):
            if key in block:
                doc["circuit"][key] = block[key]
    return doc


def _strip_gates(doc):
    doc = copy.deepcopy(doc)
    doc.pop("transversal_gates", None)
    if doc.get("schema_version") == "0.8":
        doc["schema_version"] = "0.7"
    doc["circuit"].pop("logicals", None)
    doc["circuit"].pop("gates", None)
    return doc


def test_steane_claims_verify_and_preserve_an_existing_gate():
    doc = _strip_gates(_load("7-1-3"))
    logicals, gates, added, skipped = gb.compute_claims(doc)
    assert added == ["H", "S"] and skipped == []
    assert not gb._verify_gate_block(doc, logicals, gates)

    # Preserve the existing logicals and H claim while appending S.
    doc2 = copy.deepcopy(doc)
    doc2["circuit"]["logicals"] = logicals
    existing_h = next(g for g in gates if g["gate"] == "H")
    doc2["circuit"]["gates"] = [existing_h]
    logicals2, gates2, added2, skipped2 = gb.compute_claims(doc2)
    assert logicals2 == logicals
    assert added2 == ["S"]
    assert skipped2 == [["H", "already claimed"]]
    assert gates2[0] is not None and gates2[0] == existing_h
    assert [g["gate"] for g in gates2] == ["H", "S"]
    assert not gb._verify_gate_block(doc2, logicals2, gates2)


def test_cx_is_derived_by_default_but_still_writable_on_request():
    """CX is a universal CSS claim with a k-determined action, so it is not stored by default."""
    doc = _strip_gates(_load("7-1-3"))
    assert "CX" not in gb.DEFAULT_GATE_TYPES
    _, _, added, _ = gb.compute_claims(doc)
    assert "CX" not in added
    # asking for it explicitly still writes and verifies it
    logicals, gates, added2, _ = gb.compute_claims(doc, ("H", "S", "CX"))
    assert added2 == ["H", "S", "CX"]
    cx = next(g for g in gates if g["gate"] == "CX")
    assert gb._cx_action(doc["k"]) == cx["logical_action"]
    assert not gb._verify_gate_block(doc, logicals, gates)


def test_weight_six_self_dual_code_skips_s():
    doc = _strip_gates(_load("18-4-4"))
    _, gates, added, skipped = gb.compute_claims(doc, ("H", "CX"))
    assert "H" in added and "CX" in added
    assert [g["gate"] for g in gates] == ["H", "CX"]
    _, _, added2, skipped2 = gb.compute_claims(doc, ("H", "S", "CX"))
    assert added2 == ["H", "CX"]
    assert any(gate == "S" and "0 mod 4" in reason for gate, reason in skipped2)


def test_backfill_one_writes_a_valid_board_form_and_appends_notes_credit(tmp_path):
    root = tmp_path
    (root / "codes").mkdir()
    doc = _strip_gates(_load("4-2-2"))
    cb = copy.deepcopy(doc["circuit"]["contributed_by"])
    old_notes = doc["provenance"]["notes"]
    with open(root / "codes" / "4-2-2.json", "w", encoding="utf-8") as f:
        json.dump(doc, f)
    rec = gb.backfill_one("4-2-2", by=["@newcontrib"], write=True, root=str(root))
    assert rec["status"] == "verified" and rec["added"] == ["H", "S"]
    written = (root / "codes" / "4-2-2.json").read_text(encoding="utf-8")
    out = json.loads(written)
    assert check_codes_format.check_text(written) is None
    assert out["circuit"]["contributed_by"] == cb
    # a circuitful entry with no in-circuit gate block takes the top-level
    # block (the schema-0.8 forward location, and what the #11752 migration
    # moves every entry to); the circuit block itself is left untouched
    assert "gates" not in out["circuit"] and "logicals" not in out["circuit"]
    assert out["transversal_gates"]["gates"][0]["gate"] == "H"
    assert out["provenance"]["notes"].startswith(old_notes)
    appended = out["provenance"]["notes"][len(old_notes) :]
    assert "@newcontrib" in appended
    assert "H, S" in appended

    # Dry run leaves the file untouched.
    before = written
    rec2 = gb.backfill_one("4-2-2", by=["@newcontrib"], write=False, root=str(root))
    assert rec2["status"] == "has_gates"
    assert (root / "codes" / "4-2-2.json").read_text(encoding="utf-8") == before


def test_backfill_one_keeps_in_circuit_gate_claims_in_circuit(tmp_path):
    """An entry already carrying circuit.gates keeps new claims there (legacy path)."""
    root = tmp_path
    (root / "codes").mkdir()
    doc = _as_legacy(_load("4-2-2"))  # its gate claims, in circuit.gates
    assert {g["gate"] for g in doc["circuit"]["gates"]} >= {"H", "S"}
    doc["circuit"]["gates"] = [g for g in doc["circuit"]["gates"] if g["gate"] != "S"]
    with open(root / "codes" / "4-2-2.json", "w", encoding="utf-8") as f:
        json.dump(doc, f)
    assert gb._gate_location(doc) == "circuit"
    rec = gb.backfill_one("4-2-2", by=["@newcontrib"], write=True, root=str(root))
    assert rec["status"] == "verified" and "S" in rec["added"]
    out = json.loads((root / "codes" / "4-2-2.json").read_text(encoding="utf-8"))
    assert "transversal_gates" not in out
    assert "S" in {g["gate"] for g in out["circuit"]["gates"]}


def test_backfill_one_uses_top_level_block_without_a_circuit(tmp_path):
    root = tmp_path
    (root / "codes").mkdir()
    doc = _load("4-2-2")
    doc.pop("circuit")
    doc.pop("transversal_gates", None)
    doc["schema_version"] = "0.7"
    old_notes = doc["provenance"]["notes"]
    with open(root / "codes" / "4-2-2.json", "w", encoding="utf-8") as f:
        json.dump(doc, f)
    rec = gb.backfill_one("4-2-2", by=["@newcontrib"], write=True, root=str(root))
    assert rec["status"] == "verified" and rec["added"] == ["H", "S"]
    written = (root / "codes" / "4-2-2.json").read_text(encoding="utf-8")
    out = json.loads(written)
    # the writer emits a valid board form (it follows the entry's own whitespace style)
    assert check_codes_format.check_text(written) is None
    assert out["schema_version"] == "0.8"
    assert "circuit" not in out
    assert [g["gate"] for g in out["transversal_gates"]["gates"]] == ["H", "S"]
    assert "X" in out["transversal_gates"]["logicals"] and "Z" in out["transversal_gates"]["logicals"]

    assert out["provenance"]["notes"].startswith(old_notes)
    appended = out["provenance"]["notes"][len(old_notes) :]
    assert "@newcontrib" in appended and "H, S" in appended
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
    assert rec3["status"] == "verified" and rec3["added"] == ["S"]
    assert [
        g["gate"]
        for g in json.loads((root / "codes" / "4-2-2.json").read_text(encoding="utf-8"))["transversal_gates"]["gates"]
    ] == ["H", "S"]


def _circuitless(slug, tmp_path):
    """Copy a board entry, minus any gate claims, into a scratch codes/ dir."""
    doc = _load(slug)
    doc.pop("transversal_gates", None)
    if isinstance(doc.get("circuit"), dict):
        doc["circuit"].pop("logicals", None)
        doc["circuit"].pop("gates", None)
    (tmp_path / "codes").mkdir(exist_ok=True)
    path = tmp_path / "codes" / f"{slug}.json"
    path.write_text(check_codes_format.canonical(doc), encoding="utf-8")
    return doc, path


def test_gram_canonical_basis_makes_h_and_s_actions_linear_in_k():
    """#11696: an arbitrary basis gave a dense k x k action table (2.1 MB at k=438)."""
    doc = _load("512-438-4")
    doc.pop("transversal_gates", None)
    logicals, gates, added, _ = gb.compute_claims(doc, ("H", "S"))
    assert added == ["H", "S"]
    assert not gb._verify_gate_block(doc, logicals, gates)
    h, s = (g["logical_action"] for g in gates)
    assert max(len(v) for v in h.values()) == 1
    assert max(len(v) for v in s.values()) == 2
    assert len(json.dumps(h)) + len(json.dumps(s)) < 40_000


def test_gram_canonical_handles_odd_hyperbolic_and_radical_parts():
    def gram(vs):
        return [[(u & v).bit_count() & 1 for v in vs] for u in vs]

    # 0b1 is odd; 0b0110 and 0b0011 are even with an odd overlap; 0b11000 is even
    vs = [0b0110, 0b0011, 0b1, 0b11000, 0b0111]
    out = gb._gram_canonical(vs)
    G = gram(out)
    # each row has at most one off-diagonal 1, and a 1 on the diagonal only with no partner
    for i, row in enumerate(G):
        off = [j for j, x in enumerate(row) if x and j != i]
        assert len(off) <= 1 and not (off and row[i])
        assert all(G[j][i] == row[j] for j in range(len(row)))
    # same span over GF(2)
    assert len(gb._span_basis(out)) == len(gb._span_basis(vs)) == len(gb._span_basis(out + vs))


def test_an_explicit_claim_over_the_budget_is_refused_or_made_basis_free(tmp_path):
    _, path = _circuitless("512-438-4", tmp_path)
    before = path.read_text(encoding="utf-8")
    rec = gb.backfill_one("512-438-4", by=["@newcontrib"], write=True, root=str(tmp_path))
    if gb.basis_free_supported():
        assert rec["status"] == "verified" and rec["form"] == "basis-free", rec
        assert rec["growth"] < 2_000
        out = json.loads(path.read_text(encoding="utf-8"))
        assert "logicals" not in out["transversal_gates"]
        assert all("logical_action" not in g and "name" not in g for g in out["transversal_gates"]["gates"])
    else:
        assert rec["status"] == "too_large", rec
        assert "budget" in rec["detail"]
        assert path.read_text(encoding="utf-8") == before


def test_a_small_code_keeps_the_explicit_form_under_the_budget(tmp_path):
    _circuitless("4-2-2", tmp_path)
    rec = gb.backfill_one("4-2-2", by=["@newcontrib"], write=False, root=str(tmp_path))
    assert rec["status"] == "verified" and rec["form"] == "explicit"
    assert 0 < rec["growth"] < gb.GROWTH_BUDGET_BYTES


def test_basis_free_flag_is_refused_without_schema_support(tmp_path, monkeypatch):
    _circuitless("4-2-2", tmp_path)
    monkeypatch.setattr(gb, "basis_free_supported", lambda: False)
    rec = gb.backfill_one("4-2-2", by=["@newcontrib"], write=False, root=str(tmp_path), basis_free=True)
    assert rec["status"] == "failed" and "basis-free" in rec["detail"]


def test_serialize_preserves_the_entry_whitespace_form():
    """A plain indent-1 entry stays indent-1; a compact-row entry stays compact."""
    doc = _load("4-2-2")
    plain = json.dumps(doc, indent=1) + "\n"
    compact = check_codes_format.canonical(doc)
    assert gb._looks_compact(plain) is False
    assert gb._looks_compact(compact) is True
    assert gb._serialize(doc, plain) == plain
    assert gb._serialize(doc, compact) == compact


def test_backfill_one_does_not_reformat_an_expanded_entry(tmp_path):
    """Only the new claim shows: an indent-1 entry is not rewritten into compact rows."""
    root = tmp_path
    (root / "codes").mkdir()
    doc = _strip_gates(_load("100-50-2"))
    before = json.dumps(doc, indent=1) + "\n"
    (root / "codes" / "100-50-2.json").write_text(before, encoding="utf-8")
    rec = gb.backfill_one("100-50-2", by=["@newcontrib"], gates=("permutation",), write=True, root=str(root))
    assert rec["status"] == "verified"
    after = (root / "codes" / "100-50-2.json").read_text(encoding="utf-8")
    # the check rows are untouched: only the new top-level block (and the credit
    # line) is added, not a full reformat of every row
    assert after.count("\n") - before.count("\n") < 220
    assert after.startswith('{\n "schema_version"')
    assert check_codes_format.check_text(after) is None


def test_search_claim_finds_a_verified_permutation_and_is_basis_free():
    """A found permutation claim is verifier-accepted (issue #11597)."""
    doc = _strip_gates(_load("100-50-2"))
    claim = gb.search_claim(doc, "permutation", max_seconds=8)
    assert claim is not None and claim["gate"] == "permutation"
    assert len(claim["permutation"]) == doc["n"]
    assert claim["permutation"] != list(range(doc["n"]))
    assert not gb._verify_gate_block(doc, None, [claim])


def test_compute_claims_writes_permutation_and_match_without_a_basis():
    """Check that permutation / match are basis-free: compute_claims returns no logicals."""
    doc = _strip_gates(_load("12-5-2-d"))
    logicals, gates, added, _ = gb.compute_claims(doc, ("permutation", "match"))
    assert logicals is None
    assert sorted(added) == ["match", "permutation"]
    assert {g["gate"] for g in gates} == {"permutation", "match"}
    for g in gates:
        assert "logical_action" not in g  # a searched claim is basis-free by nature
    assert not gb._verify_gate_block(doc, logicals, gates)


def test_search_claim_finds_a_verified_signed_s_where_uniform_s_fails():
    """A found signed_s claim is verifier-accepted (issue #11597).

    [[6,4,2]] has a weight-6 X check, so uniform S fails its phase condition
    (6 != 0 mod 4); a signed split is the only S-type gate available.
    """
    doc = _strip_gates(_load("6-4-2"))
    assert any(len(row) % 4 for row in doc["checks"]["X"])  # uniform S inapplicable
    claim = gb.search_claim(doc, "signed_s", max_seconds=15)
    assert claim is not None and claim["gate"] == "signed_s"
    assert claim["support_a"] and claim["support_b"]  # a genuine split, not uniform S
    assert not gb._verify_gate_block(doc, None, [claim])


def test_compute_claims_writes_signed_s_without_a_basis():
    """Check that signed_s is basis-free: compute_claims returns no logicals for it."""
    doc = _strip_gates(_load("6-4-2"))
    logicals, gates, added, _ = gb.compute_claims(doc, ("signed_s",))
    assert logicals is None
    assert added == ["signed_s"]
    assert [g["gate"] for g in gates] == ["signed_s"]
    assert "logical_action" not in gates[0]
    assert not gb._verify_gate_block(doc, logicals, gates)


def test_gate_location_prefers_the_top_level_block_and_respects_the_legacy_one():
    """New claims go top-level unless the entry already carries in-circuit claims."""
    no_gates = _strip_gates(_load("4-2-2"))  # circuitful, no in-circuit gate block
    assert gb._gate_location(no_gates) == "transversal_gates"
    legacy = _as_legacy(_load("4-2-2"))  # its claims, in circuit.gates
    assert "gates" in legacy["circuit"] and gb._gate_location(legacy) == "circuit"
    top = gb._build(no_gates, True, ["@x"], None, ("H", "S"), False)[0]
    assert gb._gate_location(top) == "transversal_gates"


def test_backfill_one_writes_a_top_level_permutation_claim(tmp_path):
    root = tmp_path
    (root / "codes").mkdir()
    doc = _strip_gates(_load("100-50-2"))
    old_notes = doc["provenance"]["notes"]
    with open(root / "codes" / "100-50-2.json", "w", encoding="utf-8") as f:
        json.dump(doc, f)
    rec = gb.backfill_one("100-50-2", by=["@newcontrib"], gates=("permutation",), write=True, root=str(root))
    assert rec["status"] == "verified" and rec["added"] == ["permutation"]
    out = json.loads((root / "codes" / "100-50-2.json").read_text(encoding="utf-8"))
    assert "logicals" not in out["transversal_gates"]
    assert [g["gate"] for g in out["transversal_gates"]["gates"]] == ["permutation"]
    assert "circuit" in out and "gates" not in out["circuit"]  # circuit block untouched
    assert out["provenance"]["notes"].startswith(old_notes)
    assert "@newcontrib" in out["provenance"]["notes"][len(old_notes) :]
    # idempotent: a re-run finds the claim already present and writes nothing
    rec2 = gb.backfill_one("100-50-2", by=["@newcontrib"], gates=("permutation",), write=False, root=str(root))
    assert rec2["status"] == "has_gates"
