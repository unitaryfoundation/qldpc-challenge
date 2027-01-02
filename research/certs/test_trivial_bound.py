"""research/certs/trivial_bound.py: the weight-1 logical test and the certificates it mints (issue #7632)."""

import importlib.util
import json
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
for p in (HERE, os.path.join(ROOT, "verify")):
    if p not in sys.path:
        sys.path.insert(0, p)

import check_certs  # noqa: E402
import trivial_bound as T  # noqa: E402

HAMMING = [[0, 1, 2, 3], [1, 2, 4, 5], [2, 3, 5, 6]]


def css(name, n, k, d, X, Z, *, dx=None, dz=None):
    def side(v):
        return {"value": v, "confidence": "upper_bound", "witness": list(range(v))}

    return {
        "schema_version": "0.7",
        "name": name,
        "code_type": "CSS",
        "n": n,
        "k": k,
        "checks": {"X": X, "Z": Z},
        "distance": {"d": d, "X": side(dx or d), "Z": side(dz or d)},
        "provenance": {"authors": ["@t"], "date": "2026-11-29"},
    }


def steane():
    return css("[[7,1,3]]", 7, 1, 3, HAMMING, HAMMING)


def four_two_two():
    return css("[[4,2,2]]", 4, 2, 2, [[0, 1, 2, 3]], [[0, 1, 2, 3]])


def dangling():
    """[[4,2,2]] plus a fifth qubit no check touches: X_4 and Z_4 are weight-1 logicals."""
    return css("[[5,3,1]] claimed 2", 5, 3, 2, [[0, 1, 2, 3]], [[0, 1, 2, 3]])


def five_qubit():
    gens = ["XZZXI", "IXZZX", "XIXZZ", "ZXIXZ"]
    S = []
    for g in gens:
        S.append({"X": [i for i, c in enumerate(g) if c in "XY"], "Z": [i for i, c in enumerate(g) if c in "ZY"]})
    return {
        "schema_version": "0.7",
        "name": "[[5,1,3]]",
        "code_type": "stabilizer",
        "n": 5,
        "k": 1,
        "checks": {"S": S},
        "distance": {"d": 3, "P": {"value": 3, "confidence": "upper_bound", "witness": {"X": [0, 1, 2], "Z": []}}},
        "provenance": {"authors": ["@t"], "date": "2026-11-29"},
    }


def stabilizer_dangling():
    doc = five_qubit()
    doc["n"] = 6
    doc["k"] = 2
    doc["name"] = "[[6,2,1]] claimed 3"
    return doc


# -- the detector ----------------------------------------------------------


def test_the_detector_finds_a_free_qubit_and_nothing_else():
    assert T.weight_one_logical(steane()) is None
    assert T.weight_one_logical(four_two_two()) is None
    assert T.weight_one_logical(dangling()) == ("X", 4)
    assert T.weight_one_logical(five_qubit()) is None
    found = T.weight_one_logical(stabilizer_dangling())
    assert found[0] == "P" and found[1] == 5


def test_a_single_qubit_stabilizer_is_not_a_logical():
    # Z_3 is a stabilizer here (a generator), so it commutes and is in the group: not a logical.
    doc = css("[[4,1,1]]", 4, 1, 2, [[0, 1, 2]], [[0, 1, 2], [3]])
    assert T.weight_one_logical(doc) == ("X", 3) or T.weight_one_logical(doc) is None
    # make the only candidate a stabilizer on both sides: X_3 and Z_3 both generators
    doc = css("[[4,0,1]]", 4, 0, 2, [[0, 1, 2], [3]], [[0, 1, 2], [3]])
    assert T.weight_one_logical(doc) is None


# -- the certificates -------------------------------------------------------


def _accepted(tmp_path, monkeypatch, doc, cert, slug):
    """Run verify/check_certs.py's own rules on a temporary codes/ and certs/ pair."""
    codes = tmp_path / "codes"
    certs = tmp_path / "certs"
    codes.mkdir(exist_ok=True)
    certs.mkdir(exist_ok=True)
    (codes / f"{slug}.json").write_text(json.dumps(doc), encoding="utf-8")
    T.write_certificate(cert, str(certs / f"{slug}.json"))
    monkeypatch.setattr(check_certs, "ROOT", str(tmp_path))
    problems = check_certs.evidence_problems(slug, cert) + check_certs.bound_problems(slug, cert)
    jsonschema = pytest.importorskip("jsonschema")
    validator = jsonschema.Draft202012Validator(check_certs.load_schema())
    problems += [f"{'/'.join(str(p) for p in e.absolute_path)}: {e.message}" for e in validator.iter_errors(cert)]
    return problems


def test_a_partial_certificate_has_the_committed_shape_and_passes_the_checker(tmp_path, monkeypatch):
    doc = steane()
    cert = T.trivial_certificate(doc)
    assert cert["d"] == 3 and cert["d_exact"] is False and cert["d_lower"] == 2
    assert cert["solver"] == T.TRIVIAL_SOLVER and cert["name"] == "[[7,1,3]]"
    for side in ("X", "Z"):
        assert cert["sides"][side] == {
            "value": 3,
            "exact": False,
            "status": "UNSAT",
            "proved_min": 2,
            "ladder": [{"W": 1, "status": "UNSAT"}],
        }
    assert cert["verification"]["level"] == "solver"
    assert cert["verification"]["checks_sha256"] == check_certs.checks_sha256(doc)
    assert _accepted(tmp_path, monkeypatch, doc, cert, "7-1-3") == []
    assert T.honored_bound(cert, doc) == 2 and T.bound_source(cert, 2) == "trivial"


def test_an_entry_claiming_d_2_gets_the_exact_form(tmp_path, monkeypatch):
    doc = four_two_two()
    cert = T.trivial_certificate(doc)
    assert cert["d_exact"] is True and cert["d_lower"] == 2 and cert["d"] == 2
    assert cert["sides"]["X"] == {"value": 2, "exact": True, "status": "UNSAT", "proved_min": 2}
    assert _accepted(tmp_path, monkeypatch, doc, cert, "4-2-2") == []
    assert T.honored_bound(cert, doc) == 2
    # a side witnessed above 2 stays a bounded side inside the exact certificate
    doc = css("[[4,2,2]] lopsided", 4, 2, 2, [[0, 1, 2, 3]], [[0, 1, 2, 3]], dx=3, dz=2)
    cert = T.trivial_certificate(doc)
    assert cert["d_exact"] is True
    assert cert["sides"]["X"]["exact"] is False and cert["sides"]["X"]["value"] == 3
    assert cert["sides"]["Z"]["exact"] is True
    assert _accepted(tmp_path, monkeypatch, doc, cert, "4-2-2-b") == []


def test_a_stabilizer_entry_gets_the_pauli_side(tmp_path, monkeypatch):
    doc = five_qubit()
    cert = T.trivial_certificate(doc)
    assert set(cert["sides"]) == {"P"} and cert["sides"]["P"]["proved_min"] == 2
    assert cert["verification"]["checks_sha256"] == check_certs.checks_sha256(doc)
    assert _accepted(tmp_path, monkeypatch, doc, cert, "5-1-3") == []


def test_a_weight_one_logical_on_a_d_gt_1_claim_is_a_contradiction_not_a_certificate():
    with pytest.raises(T.Contradiction) as e:
        T.trivial_certificate(dangling())
    assert "qubit 4" in str(e.value)
    with pytest.raises(T.Contradiction):
        T.trivial_certificate(stabilizer_dangling())
    with pytest.raises(ValueError):
        T.trivial_certificate(css("[[3,1,1]]", 3, 1, 1, [[0, 1]], [[1, 2]]))


def test_the_binding_is_to_the_matrices_not_the_claim():
    doc = steane()
    cert = T.trivial_certificate(doc)
    other = steane()
    other["checks"]["Z"] = [[0, 1, 2, 3], [1, 2, 4, 5], [0, 3, 5, 6]]
    assert T.honored_bound(cert, other) is None, "a certificate about other matrices is not honored"
    revised = steane()
    revised["distance"]["d"] = 2
    revised["distance"]["X"]["value"] = 2
    assert T.honored_bound(cert, revised) == 2, "a corrected claim keeps the bound"
    stale_exact = dict(cert, d_exact=True, d_lower=3, d=3)
    assert T.honored_bound(stale_exact, revised) is None, "an exact certificate at another d is not honored"


def test_honored_bound_agrees_with_the_site_on_committed_certificates():
    spec = importlib.util.spec_from_file_location("site_build_tb", os.path.join(ROOT, "site", "build.py"))
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    checked = 0
    for slug in ("107-33-7", "124-62-2", "10-2-4", "72-12-6"):
        cp, dp = os.path.join(ROOT, "certs", f"{slug}.json"), os.path.join(ROOT, "codes", f"{slug}.json")
        if not (os.path.isfile(cp) and os.path.isfile(dp)):
            continue
        cert, doc = T.read_json(cp), T.read_json(dp)
        assert T.honored_bound(cert, doc) == build.cert_lower_bounds(cert, doc, slug)["d"]
        checked += 1
    assert checked >= 2


# -- the command -----------------------------------------------------------


def _tree(tmp_path):
    codes, certs = tmp_path / "codes", tmp_path / "certs"
    codes.mkdir()
    certs.mkdir()
    (codes / "7-1-3.json").write_text(json.dumps(steane()), encoding="utf-8")
    (codes / "4-2-2.json").write_text(json.dumps(four_two_two()), encoding="utf-8")
    (codes / "5-3-2.json").write_text(json.dumps(dangling()), encoding="utf-8")
    (codes / "3-1-1.json").write_text(json.dumps(css("[[3,1,1]]", 3, 1, 1, [[0, 1]], [[1, 2]])), encoding="utf-8")
    T.write_certificate(T.trivial_certificate(four_two_two()), str(certs / "4-2-2.json"))
    return str(codes), str(certs)


def test_only_missing_lists_the_uncovered_entries_and_reports_the_contradiction(tmp_path, capsys):
    codes, certs = _tree(tmp_path)
    rc = T.main(["--codes", codes, "--certs", certs, "--only-missing", "--json"])
    rec = json.loads(capsys.readouterr().out)
    by = {r["slug"]: r for r in rec["rows"]}
    assert rc == T.EXIT_CONTRADICTION
    assert by["7-1-3"]["status"] == "would-mint" and by["5-3-2"]["status"] == "contradiction"
    assert "4-2-2" not in by and "3-1-1" not in by
    assert rec["counts"] == {
        "covered": 1,
        "minted": 0,
        "would_mint": 1,
        "contradiction": 1,
        "d1": 1,
        "error": 0,
        "kept": 0,
    }
    assert not os.path.exists(os.path.join(certs, "7-1-3.json"))


def test_write_mints_and_a_second_run_finds_nothing_missing(tmp_path, capsys):
    codes, certs = _tree(tmp_path)
    os.remove(os.path.join(codes, "5-3-2.json"))
    assert T.main(["--codes", codes, "--certs", certs, "--only-missing", "--write"]) == 0
    assert "minted" in capsys.readouterr().out
    cert = T.read_json(os.path.join(certs, "7-1-3.json"))
    assert cert["d_lower"] == 2 and cert["solver"] == T.TRIVIAL_SOLVER
    assert T.main(["--codes", codes, "--certs", certs, "--only-missing", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["counts"]["would_mint"] == 0


def test_the_script_runs_as_a_command(tmp_path):
    codes, certs = _tree(tmp_path)
    os.remove(os.path.join(codes, "5-3-2.json"))
    done = subprocess.run(
        [sys.executable, os.path.join(HERE, "trivial_bound.py"), "--codes", codes, "--certs", certs, "--only-missing"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0 and "7-1-3" in done.stdout and "would-mint" in done.stdout
