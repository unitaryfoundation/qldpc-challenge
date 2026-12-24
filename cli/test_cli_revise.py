"""`qldpc revise` refiles an entry from a witness, and writes nothing when the witness does not hold up."""

import json
import os
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in ("cli", "verify", "research", os.path.join("research", "kit"), "site"):
    sys.path.insert(0, os.path.join(_ROOT, _p))

import check_authorship  # noqa: E402
import qldpc  # noqa: E402

# Shor's [[9,1,3]]: X checks on blocks of six, Z checks on pairs. Z logicals reach weight 3 (one qubit per
# block), X logicals weight 3 (one block). The entry below over-claims its Z side with a weight-5 product.
HX = [[0, 1, 2, 3, 4, 5], [3, 4, 5, 6, 7, 8]]
HZ = [[0, 1], [1, 2], [3, 4], [4, 5], [6, 7], [7, 8]]


def _side(value, witness):
    return {"value": value, "confidence": "upper_bound", "witness": witness}


def _entry():
    return {
        "schema_version": "0.1",
        "name": "[[9,1,5]] test code",
        "code_type": "CSS",
        "n": 9,
        "k": 1,
        "checks": {"X": HX, "Z": HZ},
        "distance": {"d": 5, "X": _side(9, list(range(9))), "Z": _side(5, [0, 1, 2, 3, 6])},
        "provenance": {"authors": ["@author"], "construction": "a [[9,1,5]] test", "origin": "submission"},
        "family": "other",
    }


def _cert(proved):
    side = {"exact": False, "proved_min": proved, "ladder": [{"W": proved - 1, "status": "UNSAT"}]}
    return {
        "d": 5,
        "d_exact": False,
        "d_lower": proved,
        "name": "[[9,1,5]]",
        "sides": {"X": {**side, "value": 9}, "Z": {**side, "value": 5}},
    }


@pytest.fixture
def checkout(tmp_path):
    def put(rel, text):
        path = tmp_path / rel
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(text)

    put("codes/9-1-5.json", json.dumps(_entry()))
    put("notes/9-1-5.md", "# [[9,1,5]] a test code\n\nSee `codes/9-1-5.json`. The construction is described here.\n")
    put("certs/9-1-5.json", json.dumps(_cert(2), indent=1) + "\n")
    put("circuits/9-1-5/memory_x.stim", "H 0\n")
    put("repro/9-1-5.json", json.dumps({"slug": "9-1-5", "artifact_sha256": "0" * 64}, indent=2) + "\n")
    return tmp_path


def _revise(root, witness, *extra):
    return qldpc.main(["revise", "9-1-5", "--witness", witness, "--handle", "finder", "--root", str(root), *extra])


def _files(root):
    return {str(p.relative_to(root)): p.read_text() for p in root.rglob("*") if p.is_file()}


def test_every_file_of_the_entry_moves_and_only_the_claim_changes(checkout, capsys):
    note = (checkout / "notes/9-1-5.md").read_text()
    assert _revise(checkout, "0,3,6", "--samples", "100", "--tool", "a search", "--date", "2026-12-24") == 0
    assert set(_files(checkout)) == {
        "codes/9-1-3.json",
        "notes/9-1-3.md",
        "certs/9-1-3.json",
        "circuits/9-1-3/memory_x.stim",
        "repro/9-1-3.json",
    }
    new = json.loads((checkout / "codes/9-1-3.json").read_text())
    assert (new["name"], new["distance"]["d"], new["distance"]["Z"]["witness"]) == ("[[9,1,3]] test code", 3, [0, 3, 6])
    assert new["distance"]["X"] == _entry()["distance"]["X"]
    assert check_authorship.refutation_binding("finder", _entry(), new)[0], "a non-author may file it"
    cert = json.loads((checkout / "certs/9-1-3.json").read_text())
    assert (cert["d"], cert["d_lower"], cert["sides"]["Z"]["value"], cert["sides"]["X"]["value"]) == (3, 2, 3, 9)
    assert json.loads((checkout / "repro/9-1-3.json").read_text())["slug"] == "9-1-3"
    text = (checkout / "notes/9-1-3.md").read_text()
    assert text.startswith("# [[9,1,3]]") and "The construction is described here." in text
    assert "codes/9-1-5.json" not in text and "codes/9-1-5.json" in note
    out = capsys.readouterr().out
    assert "still advances the board" in out and "only a listed author" in out


@pytest.mark.parametrize(
    "witness, why",
    [
        ("0,3", "not a nontrivial logical"),  # nonzero syndrome
        ("0,1", "not a nontrivial logical"),  # a stabilizer
        ("0,1,2,3,6", "nothing to revise"),  # a logical, no lighter than the claim
        ("0,3,9", "qubits 0 to 8"),
        ("0,0,3", "distinct"),
        ("0,3,six", "neither"),
        ("{'X': [0], 'Z': [3]}", "CSS code"),
    ],
)
def test_a_witness_that_does_not_hold_up_writes_nothing(checkout, witness, why):
    before = _files(checkout)
    with pytest.raises(SystemExit, match=why):
        _revise(checkout, witness)
    assert _files(checkout) == before


def test_a_witness_below_a_proved_bound_is_reported_and_writes_nothing(checkout):
    (checkout / "certs/9-1-5.json").write_text(json.dumps(_cert(4), indent=1) + "\n")
    before = _files(checkout)
    with pytest.raises(SystemExit, match="contradicts this witness"):
        _revise(checkout, "0,3,6")
    assert _files(checkout) == before


def test_an_occupied_target_writes_nothing(checkout):
    (checkout / "circuits/9-1-3").mkdir()
    before = _files(checkout)
    with pytest.raises(SystemExit, match="already present: circuits/9-1-3"):
        _revise(checkout, "0,3,6")
    assert _files(checkout) == before


def test_the_standing_is_reported_and_a_dry_run_writes_nothing(checkout, capsys):
    better = {**_entry(), "n": 8, "name": "[[8,1,3]]", "distance": {"d": 3}}
    better["checks"] = {"X": [[0, 1, 2, 3]], "Z": [[0, 1]]}
    (checkout / "codes/8-1-3.json").write_text(json.dumps(better))
    before = _files(checkout)
    assert _revise(checkout, "0,3,6", "--dry-run", "--json") == 0
    res = json.loads(capsys.readouterr().out)
    assert res["d"] == 3 and res["slug"] == "9-1-3" and not res["written"]
    assert len(res["held_by"]) == 1 and "8-1-3.json" in res["held_by"][0]
    assert _files(checkout) == before


def test_a_looser_side_is_corrected_in_place(checkout):
    assert _revise(checkout, "[0, 1, 2]", "--side", "X") == 0  # 3 on X, below its 9 and below d
    assert json.loads((checkout / "codes/9-1-3.json").read_text())["distance"]["X"]["value"] == 3


def test_a_stabilizer_entry_takes_the_pair_the_gate_prints(tmp_path):
    five = [("XZZXI"), ("IXZZX"), ("XIXZZ"), ("ZXIXZ")]
    rows = [{s: [q for q, p in enumerate(g) if p == s] for s in "XZ"} for g in five]
    doc = {**_entry(), "name": "[[5,1,5]]", "code_type": "stabilizer", "n": 5, "checks": {"S": rows}}
    doc["schema_version"] = "0.4"
    doc["distance"] = {"d": 5, "P": _side(5, {"X": [0, 1, 2, 3, 4], "Z": []})}
    (tmp_path / "codes").mkdir()
    (tmp_path / "codes/5-1-5.json").write_text(json.dumps(doc))
    argv = ["revise", "codes/5-1-5.json", "--handle", "finder", "--root", str(tmp_path), "--witness"]
    with pytest.raises(SystemExit, match="Pauli witness"):
        qldpc.main([*argv, "0,1,2"])
    import itertools

    import qldpc_verify as Q
    from commands import revise

    A, B = Q.stabilizer_matrices(doc)
    assert A.shape == B.shape == (4, 5)
    light = next(
        w
        for w in (
            {"X": [q for q, p in zip(qs, ps) if p != "Z"], "Z": [q for q, p in zip(qs, ps) if p != "X"]}
            for qs in itertools.combinations(range(5), 3)
            for ps in itertools.product("XYZ", repeat=3)
        )
        if revise.logical_sides(doc, w)
    )
    assert qldpc.main([*argv, str(light)]) == 0
    assert json.loads((tmp_path / "codes/5-1-3.json").read_text())["distance"]["P"]["value"] == 3
