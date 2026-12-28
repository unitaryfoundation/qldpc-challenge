"""`qldpc revise` refiles an entry from a witness, and writes nothing when the witness does not hold up."""

import json
import os
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in ("cli", "verify", "research", os.path.join("research", "kit"), "site"):
    sys.path.insert(0, os.path.join(_ROOT, _p))

import check_authorship  # noqa: E402
import check_certs  # noqa: E402
import check_prose  # noqa: E402
import qldpc  # noqa: E402
import qldpc_verify  # noqa: E402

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


def _cert(x, z=None, level="solver"):
    """Return a partial certificate that proves ``x`` on the X side and ``z`` (default the same) on the Z side."""
    proved = {"X": x, "Z": z or x}

    def side(name, value):
        rungs = [{"W": w, "status": "UNSAT", "cnf_sha256": f"{name}{w}"} for w in range(1, proved[name])]
        return {"exact": False, "proved_min": proved[name], "ladder": rungs, "status": "TIMEOUT", "value": value}

    verification = {"level": level, "checks_sha256": qldpc_verify.checks_sha256(_entry())}
    if level == "proof_log":
        verification["checker"] = "drat-trim"
        verification["replay"] = {"emit": "python verify/replay_proofs.py 9-1-5", "check": "drat-trim"}
        verification["cnf_sha256"] = ";".join(f"{s}={s}{proved[s] - 1}" for s in "XZ")
    return {
        "d": 5,
        "d_exact": False,
        "d_lower": min(proved.values()),
        "name": "[[9,1,5]]",
        "sides": {"X": side("X", 9), "Z": side("Z", 5)},
        "solver": "a solver",
        "verification": verification,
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


def test_a_side_an_exact_certificate_leaves_open_is_bounded_by_d():
    """The shape of certs/988-246-2.json: d proved exactly, the other side only above d."""
    from commands import revise

    cert = {"d": 2, "d_exact": True, "sides": {"X": {"exact": True, "value": 2}, "Z": {"exact": False, "value": 4}}}
    assert revise.certificate_conflict(cert, "Z", 3) is None
    assert "Z >= 2" in revise.certificate_conflict(cert, "Z", 1)
    cert["sides"]["Z"]["proved_min"] = 3
    assert revise.certificate_conflict(cert, "Z", 3) is None
    assert "Z >= 3" in revise.certificate_conflict(cert, "Z", 2)
    cert["sides"]["Z"]["exact"] = True
    assert "Z >= 4" in revise.certificate_conflict(cert, "Z", 3)


@pytest.mark.parametrize(
    "cert, exact, proved",
    [
        (_cert(2), False, [2, 2]),
        (_cert(3), True, [3, 3]),
        (_cert(5, 3), True, [3, 3]),  # check_certs.py wants every side of an exact certificate at d
        (_cert(3, level="proof_log"), True, [3, 3]),
        (_cert(5, 3, level="proof_log"), True, [3, 3]),
    ],
)
def test_the_rewritten_certificate_is_one_ci_accepts(checkout, monkeypatch, cert, exact, proved):
    (checkout / "certs/9-1-5.json").write_text(json.dumps(cert, indent=1) + "\n")
    monkeypatch.setattr(check_certs, "ROOT", str(checkout))  # main() sets it; this puts it back
    assert check_certs.main(["--root", str(checkout)]) == 0, "the certificate is valid to begin with"
    assert _revise(checkout, "0,3,6") == 0
    assert check_certs.main(["--root", str(checkout)]) == 0
    new = json.loads((checkout / "certs/9-1-3.json").read_text())
    assert new["d_exact"] is exact and [new["sides"][s]["proved_min"] for s in "XZ"] == proved
    if exact:
        assert new["sides"]["Z"]["exact"] and not new["sides"]["X"]["exact"]
    if new["verification"]["level"] == "proof_log":  # the replay regenerates the formula at proved_min - 1
        assert new["verification"]["cnf_sha256"] == "X=X2;Z=Z2"
        assert new["verification"]["replay"]["emit"].endswith(" 9-1-3")


def test_a_proof_with_no_rung_at_the_new_distance_falls_back_to_the_solver_level():
    from commands import revise

    cert, new = _cert(5, 3, level="proof_log"), _entry()
    cert["sides"]["X"]["ladder"] = cert["sides"]["X"]["ladder"][-1:]
    new["distance"].update(d=3, Z=_side(3, [0, 3, 6]))
    out = revise.revised_certificate(cert, _entry(), new, "Z", "9-1-5", "9-1-3")
    assert set(out["verification"]) == {"level", "checks_sha256"} and out["verification"]["level"] == "solver"


def test_the_note_cites_the_files_where_they_are_now(checkout):
    with open(checkout / "notes/9-1-5.md", "a") as fh:
        fh.write("Proof: `certs/9-1-5.json`, recipe repro/9-1-5.json, circuits/9-1-5/memory_x.stim and\n")
        fh.write("[the bound](../certs/9-1-5.json). Not this entry's: certs/9-1-5-b.json.\n")
        fh.write("Pinned: https://example.org/blob/abc/certs/9-1-5.json\n")
    assert _revise(checkout, "0,3,6") == 0
    text = (checkout / "notes/9-1-3.md").read_text()
    for path in ("`certs/9-1-3.json`", "repro/9-1-3.json,", "circuits/9-1-3/memory_x.stim", "(../certs/9-1-3.json)"):
        assert path in text
    assert "certs/9-1-5-b.json" in text and "blob/abc/certs/9-1-5.json" in text, "other files keep their names"
    problems = []
    kept = "\n".join(line for line in text.splitlines() if "9-1-5-b" not in line and "Pinned" not in line)
    check_prose.check_text(kept, "notes/9-1-3.md", str(checkout), problems, near="notes")
    assert problems == []


@pytest.fixture
def with_circuits(checkout):
    """Give the entry real memory circuits, each claiming the d_circ its cap allows before the revision."""
    import circuit_tools as ct
    import numpy as np

    H = {s: np.zeros((len(rows), 9), dtype=np.int8) for s, rows in (("X", HX), ("Z", HZ))}
    for s, rows in (("X", HX), ("Z", HZ)):
        for i, row in enumerate(rows):
            H[s][i, row] = 1
    for basis in "XZ":
        skeleton = ct.build_css_memory(H["X"], H["Z"], rounds=5, basis=basis)
        path = checkout / f"circuits/9-1-5/memory_{basis.lower()}.stim"
        path.write_text(str(ct.apply_noise(skeleton, 9)) + "\n")
    import stim

    claims = {"X": _side(5, list(range(5))), "Z": _side(9, list(range(9)))}
    entry = {**_entry(), "schema_version": "0.3"}
    entry["circuit"] = {"d_circ": claims, "rounds": 5, "stim_version": stim.__version__}
    (checkout / "codes/9-1-5.json").write_text(json.dumps(entry))
    return checkout


def test_an_author_gets_circuit_claims_the_circuit_verifier_accepts(with_circuits, capsys):
    import circuit_verify

    argv = ["revise", "9-1-5", "--handle", "author", "--root", str(with_circuits), "--witness", "0,3,6"]
    assert qldpc.main(argv) == 0
    assert "d_circ.X 5 -> 3" in capsys.readouterr().out
    new = json.loads((with_circuits / "codes/9-1-3.json").read_text())
    assert new["circuit"]["d_circ"]["X"]["value"] == 3 and new["circuit"]["d_circ"]["Z"]["value"] == 9
    report = circuit_verify.verify_circuit(new, str(with_circuits / "circuits/9-1-3"))
    checks = {c["check"]: c for c in report["checks"]}
    assert checks["X_witness_valid"]["ok"], checks["X_witness_valid"]


def test_anyone_else_is_told_to_lower_the_circuit_claim_first(with_circuits):
    before = _files(with_circuits)
    with pytest.raises(SystemExit, match=r"d_circ.X is 5 and may be at most 3.*Only a listed author") as e:
        _revise(with_circuits, "0,3,6", "--samples", "100")
    assert "this fault set shows 3" in str(e.value)
    assert _files(with_circuits) == before


def test_a_circuit_claim_no_fault_set_backs_is_refused(with_circuits):
    (with_circuits / "circuits/9-1-5/memory_x.stim").unlink()
    before = _files(with_circuits)
    argv = ["revise", "9-1-5", "--handle", "author", "--root", str(with_circuits), "--witness", "0,3,6"]
    with pytest.raises(SystemExit, match="No fault set of that weight"):
        qldpc.main(argv)
    assert _files(with_circuits) == before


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


def test_a_held_entry_whose_circuits_keep_it_names_its_holders(checkout, capsys, monkeypatch):
    from commands import revise

    monkeypatch.setattr(revise, "standing", lambda *a: (["[[8,1,3]] w=4 8-1-3.json"], True))
    assert _revise(checkout, "0,3,6", "--dry-run") == 0
    out = capsys.readouterr().out
    assert "no entry of its track cell" not in out
    assert "advance the circuit frontier" in out and "8-1-3.json" in out


def test_the_entries_that_name_it_as_their_parent_follow_it(checkout, capsys):
    """Left behind, they fail clifford_relabel_parent_on_board and turn every open pull request red."""
    child = _entry()
    child["provenance"]["clifford_relabel_of"] = "9-1-5"
    text = json.dumps(child, indent=3)
    (checkout / "codes/9-1-4.json").write_text(text)
    before = _files(checkout)
    assert _revise(checkout, "0,3,6", "--dry-run") == 0
    assert "would be pointed at 9-1-3 in codes/9-1-4.json" in capsys.readouterr().out
    assert _files(checkout) == before
    assert _revise(checkout, "0,3,6", "--json") == 0
    res = json.loads(capsys.readouterr().out)
    assert res["repointed"] == ["codes/9-1-4.json"] and "codes/9-1-4.json" in res["files"]
    after = (checkout / "codes/9-1-4.json").read_text()
    assert after == text.replace('"clifford_relabel_of": "9-1-5"', '"clifford_relabel_of": "9-1-3"')
    ok, why = check_authorship.relabel_parent_binding("finder", child, json.loads(after), {"9-1-5": "9-1-3"})
    assert ok, why


# [[8,4,2]], no direct sum, over-claimed at 4 on both sides. Two [[4,2,2]] codes side by side give as much.
SUM_CHECKS = {"X": [list(range(8))], "Z": [list(range(8)), [0, 1, 2, 3], [0, 1, 4, 5]]}


@pytest.fixture
def matched_side_by_side(tmp_path):
    def put(rel, value):
        (tmp_path / rel).parent.mkdir(exist_ok=True)
        (tmp_path / rel).write_text(json.dumps(value))

    big = {**_entry(), "name": "[[8,4,4]]", "n": 8, "k": 4, "checks": SUM_CHECKS}
    big["distance"] = {"d": 4, "X": _side(4, [2, 3, 6, 7]), "Z": _side(4, [0, 1, 2, 4])}
    four = [[0, 1, 2, 3]]
    small = {**_entry(), "name": "[[4,2,2]]", "n": 4, "k": 2, "checks": {"X": four, "Z": four}}
    small["distance"] = {"d": 2, "X": _side(2, [0, 1]), "Z": _side(2, [0, 1])}
    side = {"value": 2, "exact": True, "proved_min": 2, "status": "UNSAT"}
    cert = {"d": 2, "d_exact": True, "d_lower": 2, "name": "[[4,2,2]]", "sides": {"X": side, "Z": side}}
    cert["verification"] = {"level": "solver", "checks_sha256": qldpc_verify.checks_sha256(small)}
    put("codes/8-4-4.json", big)
    put("codes/4-2-2.json", small)
    put("certs/4-2-2.json", cert)
    return tmp_path


def _revise_sum(root):
    argv = ["revise", "8-4-4", "--witness", "0,1", "--handle", "finder", "--root", str(root), "--dry-run"]
    assert qldpc.main(argv) == 0


def test_a_code_smaller_entries_match_side_by_side_does_not_advance(matched_side_by_side, capsys):
    _revise_sum(matched_side_by_side)
    out = capsys.readouterr().out
    assert "still advances the board" not in out
    assert "CI would refuse it as a new entry, on this checkout" in out and "2 x 4-2-2.json, side by side" in out
    (matched_side_by_side / "certs/4-2-2.json").unlink()  # a claimed distance holds nobody
    _revise_sum(matched_side_by_side)
    assert "still advances the board" in capsys.readouterr().out


def test_the_standing_is_read_on_main_when_it_can_be(matched_side_by_side, capsys, monkeypatch):
    import subprocess

    import check_frontier
    from commands import submit

    root = matched_side_by_side
    who = ["-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false"]
    for argv in (["init", "-q", "-b", "main"], ["add", "."], [*who, "commit", "-q", "-m", "board"]):
        subprocess.run(["git", *argv], cwd=root, check=True)
    (root / "codes/4-2-2.json").unlink()  # this checkout is behind; main has it, and has the entry being revised
    monkeypatch.setattr(submit, "live_board", lambda root: check_frontier.BaseBoard(root, "main"))
    _revise_sum(root)
    out = capsys.readouterr().out
    assert "as a new entry, on main" in out and "2 x 4-2-2.json, side by side" in out and "8-4-4.json" not in out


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
