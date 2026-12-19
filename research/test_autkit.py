"""Tests for the optional AutKit adapter (research/kit/autkit_adapter.py)."""

import copy
import json
import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_HERE, os.path.join(_ROOT, "verify")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from kit import autkit_adapter as ak  # noqa: E402

CUBE = {
    "name": "cube",
    "code_type": "CSS",
    "n": 8,
    "k": 3,
    "checks": {
        "X": [[0, 1, 2, 3, 4, 5, 6, 7]],
        "Z": [[0, 1, 2, 3], [4, 5, 6, 7], [0, 1, 4, 5], [0, 2, 4, 6]],
    },
}

# A tiny CSS code where the S layer below has the right GF(2) action but a -1
# phase on one X check: a Pauli sign correction can repair it.
SIGN_CODE = {
    "name": "sign",
    "code_type": "CSS",
    "n": 5,
    "k": 1,
    "checks": {"X": [[0, 1], [2, 3]], "Z": [[0, 1], [2, 3]]},
}

# A real fold layer from AutKit on CUBE, with its Pauli correction stripped.
ACCEPTED_FOLD_OPS = [["z", 0], ["z", 2], ["cz", 1, 5], ["cz", 3, 7]]


class _FakeTool:
    def __init__(self, automorphisms=None, gates=None):
        self._automorphisms = automorphisms
        self._gates = gates

    def find_code_automorphisms(self, code, **kwargs):
        return self._automorphisms

    def find_code_gates(self, code, **kwargs):
        return self._gates


def test_challenge_to_autkit_converts_css_and_refuses_other_inputs():
    out = ak.challenge_to_autkit(CUBE)
    assert out["hx"] == [[1] * 8]
    assert out["hz"][0] == [1, 1, 1, 1, 0, 0, 0, 0]
    assert len(out["hz"]) == 4
    with pytest.raises(ValueError, match="CSS"):
        ak.challenge_to_autkit({"code_type": "stabilizer", "n": 2, "checks": {"X": [[0]], "Z": [[1]]}})
    with pytest.raises(ValueError, match="checks.X"):
        ak.challenge_to_autkit({"code_type": "CSS", "n": 2, "checks": {"X": [[0]]}})
    with pytest.raises(ValueError, match="missing checks"):
        ak.challenge_to_autkit({"code_type": "CSS", "n": 2})


def test_missing_or_mismatched_autkit_names_the_pinned_install(monkeypatch):
    orig_import = __import__

    def fake_import(name, *args, **kwargs):
        if name == "autkit":
            raise ImportError("no autkit here")
        return orig_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", fake_import)
    with pytest.raises(RuntimeError, match="autkit==0.1.0"):
        ak._import_autkit()

    class WrongVersion:
        __version__ = "9.9.9"

    monkeypatch.setitem(sys.modules, "autkit", WrongVersion())
    monkeypatch.setattr("builtins.__import__", orig_import)
    with pytest.raises(RuntimeError, match="pinned to autkit==0.1.0"):
        ak._import_autkit()


def test_census_generators_extracts_and_validates_qubit_permutations(monkeypatch):
    n = CUBE["n"]
    identity = list(range(n))
    result = {
        "status": "ok",
        "resolved": {"action_degree": 2 * n},
        "automorphisms": {
            "order": "1",
            "certified": True,
            "group_scope": "complete-qubit-permutation-group",
            "generators": [identity + [n + q for q in identity]],
        },
    }
    monkeypatch.setattr(ak, "_import_autkit", lambda: _FakeTool(automorphisms=result))
    rec = ak.census_generators(CUBE, timeout_sec=1)
    assert rec["status"] == "ok" and rec["order"] == "1" and rec["certified"]
    assert rec["generators"] == [identity]
    assert rec["tool"] == "autkit" and rec["commit"] == ak.AUTKIT_COMMIT

    # A bad hint is refused, never returned.
    bad = copy.deepcopy(result)
    bad["automorphisms"]["generators"] = [[1, 0, 2, 3, 4, 5, 6, 7] + [n + 1, n + 0] + list(range(n + 2, 2 * n))]
    monkeypatch.setattr(ak, "_import_autkit", lambda: _FakeTool(automorphisms=bad))
    with pytest.raises(ValueError, match="not preserving checks"):
        ak.census_generators(CUBE)

    # Non-pure-permutation [X|Z] images and bad lengths are refused too.
    not_pure = copy.deepcopy(result)
    not_pure["automorphisms"]["generators"] = [identity + [n + q for q in reversed(identity)]]
    monkeypatch.setattr(ak, "_import_autkit", lambda: _FakeTool(automorphisms=not_pure))
    with pytest.raises(ValueError, match="not a pure qubit permutation"):
        ak.census_generators(CUBE)
    bad_len = copy.deepcopy(result)
    bad_len["automorphisms"]["generators"] = [[0, 1]]
    monkeypatch.setattr(ak, "_import_autkit", lambda: _FakeTool(automorphisms=bad_len))
    with pytest.raises(ValueError, match="unexpected length"):
        ak.census_generators(CUBE)

    # The qpcm [X|Z|X+Z] basis uses the same shift-by-block convention.
    tripled = {
        "status": "ok",
        "resolved": {"action_degree": 3 * n},
        "automorphisms": {
            "order": "1",
            "certified": True,
            "generators": [identity + [n + q for q in identity] + [2 * n + q for q in identity]],
        },
    }
    monkeypatch.setattr(ak, "_import_autkit", lambda: _FakeTool(automorphisms=tripled))
    assert ak.census_generators(CUBE)["generators"] == [identity]
    tripled_bad = copy.deepcopy(tripled)
    tripled_bad["automorphisms"]["generators"] = [identity + [n + q for q in identity] + [n + q for q in identity]]
    monkeypatch.setattr(ak, "_import_autkit", lambda: _FakeTool(automorphisms=tripled_bad))
    with pytest.raises(ValueError, match="not a pure qubit permutation"):
        ak.census_generators(CUBE)


def test_fold_ops_to_match_maps_s_and_shs_and_refuses_bad_layers():
    s = ak._fold_ops_to_match([["z", 0], ["s", 1], ["s", 4], ["cz", 2, 3]])
    assert s["claim"] == {"gate": "match", "clifford": "S", "support": [1, 4], "pairs": [[2, 3]]}
    assert s["correction"] == [["z", 0]]
    shs = ak._fold_ops_to_match([["x", 1], ["sqrt_x", 2], ["xcx", 0, 5]])
    assert shs["claim"]["clifford"] == "SHS"
    assert shs["claim"]["support"] == [2] and shs["claim"]["pairs"] == [[0, 5]]
    pure_x = ak._fold_ops_to_match([["x", 0], ["xcx", 1, 3]])
    assert pure_x["claim"] == {"gate": "match", "clifford": "SHS", "support": [], "pairs": [[1, 3]]}
    assert "Y-basis" in ak._fold_ops_to_match([["sqrt_y", 0], ["ycx", 1, 2]])["error"]
    assert "mixed" in ak._fold_ops_to_match([["s", 0], ["xcx", 1, 2]])["error"]
    assert "not a matching" in ak._fold_ops_to_match([["cz", 1, 2], ["cz", 2, 3]])["error"]
    single = ak._fold_ops_to_match([["s", 0]])
    assert single["claim"] == {"gate": "match", "clifford": "S", "support": [0], "pairs": []}
    assert "empty" in ak._fold_ops_to_match([])["error"]


def test_convert_fold_result_keeps_only_verified_claims_and_classifies_the_rest():
    result = {
        "status": "ok",
        "gates": {
            "fold": {
                "gates": [
                    {"id": "fold:0", "physical_ops": ACCEPTED_FOLD_OPS, "logical_ops_summary": "cz q[1],q[2]"},
                    {"id": "fold:1", "physical_ops": [["sqrt_y", 0], ["ycx", 1, 2]]},
                    {"id": "fold:2", "physical_ops": [["z", 0], ["cz", 0, 9]]},
                ]
            }
        },
    }
    out = ak.convert_fold_result(CUBE, result)
    assert out["status"] == "ok"
    assert [c["clifford"] for c in out["claims"]] == ["S"]
    assert out["claims"][0]["support"] == [] and out["claims"][0]["pairs"] == [[1, 5], [3, 7]]
    assert len(out["rejected"]) == 2
    # Existing identical claim is not duplicated.
    existing = copy.deepcopy(out["claims"])
    out2 = ak.convert_fold_result(CUBE, result, existing=existing)
    assert out2["claims"] == []
    assert any(item["reason"] == "already claimed" for item in out2["unsupported"])

    # A sign-only failure with a Pauli correction is reported as needs_correction.
    sign_result = {
        "status": "ok",
        "gates": {
            "fold": {
                "gates": [
                    {"id": "fold:0", "physical_ops": [["z", 0], ["s", 0], ["s", 1], ["s", 4]]},
                ]
            }
        },
    }
    sign_out = ak.convert_fold_result(SIGN_CODE, sign_result)
    assert sign_out["claims"] == [] and len(sign_out["needs_correction"]) == 1
    assert sign_out["needs_correction"][0]["correction"] == [["z", 0]]

    # An odd (imaginary) phase is not fixable by a Pauli sign: rejected.
    imaginary_result = {
        "status": "ok",
        "gates": {"fold": {"gates": [{"id": "fold:0", "physical_ops": [["z", 0], ["s", 0]]}]}},
    }
    imag_out = ak.convert_fold_result(SIGN_CODE, imaginary_result)
    assert imag_out["claims"] == [] and imag_out["needs_correction"] == []
    assert len(imag_out["rejected"]) == 1


def test_fold_gate_claims_wraps_the_tool_result(monkeypatch):
    result = {
        "status": "ok",
        "gates": {
            "fold": {
                "gates": [
                    {"id": "fold:0", "physical_ops": ACCEPTED_FOLD_OPS},
                ]
            }
        },
    }
    monkeypatch.setattr(ak, "_import_autkit", lambda: _FakeTool(gates=result))
    out = ak.fold_gate_claims(CUBE, timeout_sec=1)
    assert out["status"] == "ok" and len(out["claims"]) == 1
    assert out["raw_fold_count"] == 1


def test_verified_fold_claim_writes_through_gate_backfill(tmp_path, monkeypatch):
    import gate_backfill as gb

    with open(os.path.join(_ROOT, "codes", "7-1-3.json"), encoding="utf-8") as f:
        doc = json.load(f)
    doc = copy.deepcopy(doc)
    doc.pop("transversal_gates", None)
    if isinstance(doc.get("circuit"), dict):
        doc["circuit"].pop("logicals", None)
        doc["circuit"].pop("gates", None)
    (tmp_path / "codes").mkdir()
    (tmp_path / "codes" / "7-1-3.json").write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    old_notes = doc.get("provenance", {}).get("notes", "")
    fake_result = {
        "status": "ok",
        "gates": {
            "fold": {
                "gates": [
                    {"id": "fold:0", "physical_ops": [["s", q] for q in range(doc["n"])]},
                ]
            }
        },
    }

    def fake_fold(doc_arg, *, timeout_sec=60.0, existing=None, **kwargs):
        return ak.convert_fold_result(doc_arg, fake_result, existing=existing)

    monkeypatch.setattr(ak, "fold_gate_claims", fake_fold)
    rec = gb.backfill_one("7-1-3", by=["@tester"], gates=(), fold=True, write=True, root=str(tmp_path))
    assert rec["status"] == "verified" and rec["added"] == ["match"], rec
    assert rec["form"] == "basis-free"
    out = json.loads((tmp_path / "codes" / "7-1-3.json").read_text(encoding="utf-8"))
    assert out["schema_version"] == "0.8"
    assert [g["gate"] for g in out["transversal_gates"]["gates"]] == ["match"]
    assert out["provenance"]["notes"].startswith(old_notes)
    assert "AutKit 0.1.0" in out["provenance"]["notes"]
    assert "@tester" in out["provenance"]["notes"]
    assert not gb._verify_gate_block(out, None, out["transversal_gates"]["gates"])

    # Idempotent: the existing match claim is preserved and reported as claimed.
    rec2 = gb.backfill_one("7-1-3", by=["@tester"], gates=(), fold=True, write=False, root=str(tmp_path))
    assert rec2["status"] == "has_gates", rec2


def test_fold_without_autkit_fails_closed(tmp_path, monkeypatch):
    import gate_backfill as gb

    (tmp_path / "codes").mkdir()
    doc = copy.deepcopy(CUBE)
    doc["provenance"] = {"authors": [], "notes": "original"}
    path = tmp_path / "codes" / "cube.json"
    path.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")

    def missing():
        raise RuntimeError(ak.AUTKIT_INSTALL)

    monkeypatch.setattr(ak, "_import_autkit", missing)
    rec = gb.backfill_one("cube", by=["@tester"], gates=(), fold=True, write=True, root=str(tmp_path))
    assert rec["status"] == "failed" and "autkit==0.1.0" in rec["detail"]
    assert "transversal_gates" not in json.loads(path.read_text(encoding="utf-8"))

    # A timeout status is also fail-closed, not a partial write.
    monkeypatch.setattr(ak, "fold_gate_claims", lambda *a, **k: {"status": "timeout", "claims": []})
    rec2 = gb.backfill_one("cube", by=["@tester"], gates=(), fold=True, write=True, root=str(tmp_path))
    assert rec2["status"] == "failed" and "timeout" in rec2["detail"]
    assert "transversal_gates" not in json.loads(path.read_text(encoding="utf-8"))


def test_census_cli_runs_without_and_with_supplied_automorphisms(monkeypatch):
    import importlib.util

    path = os.path.join(_ROOT, "research", "css_structural_census", "run_census.py")
    spec = importlib.util.spec_from_file_location("run_census_script", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    plain = mod.run_one("4-2-2", root=_ROOT, limit=2)
    assert plain["automorphisms"]["source"] == "none"
    assert plain["census"]["status"].startswith("complete")
    monkeypatch.setattr(
        ak,
        "census_generators",
        lambda doc, timeout_sec=60: {
            "status": "ok",
            "tool": "autkit",
            "version": "0.1.0",
            "commit": "test",
            "order": "1",
            "certified": True,
            "group_scope": "complete-qubit-permutation-group",
            "generators": [list(range(doc["n"]))],
        },
    )
    supplied = mod.run_one("4-2-2", root=_ROOT, limit=2, automorphisms="autkit")
    assert supplied["automorphisms"]["source"] == "autkit"
    assert supplied["automorphisms"]["generator_count"] == 1
    assert supplied["census"]["status"].startswith("complete")


def test_real_autkit_end_to_end():
    """Optional real run; skipped when the pinned package is not installed."""
    try:
        ak._import_autkit()
    except RuntimeError as e:
        pytest.skip(str(e))
    out = ak.fold_gate_claims(CUBE, timeout_sec=20)
    assert out["status"] == "ok"
    assert len(out["claims"]) >= 1
    assert all(c["gate"] == "match" and c["clifford"] in ("S", "SHS") for c in out["claims"])
    census = ak.census_generators(CUBE, timeout_sec=20)
    assert census["status"] == "ok" and census["certified"]
    assert census["order"] and census["generators"]
    assert all(ak._verify_permutation(CUBE, g) for g in census["generators"])
