"""The code-calculus bridge (issue #7444): the contract half runs everywhere, the smoke half needs the checkout.

The contract half pins where the bridge looks and how it refuses, with no
code-calculus present. The smoke half loads board entries into the consumer
and checks the four things the two repositories must agree on: the state's
parameters, its row spaces, the binding hash, and the witness ledger. It is
skipped when no checkout is found (set ``CODE_CALCULUS_PATH`` to run it).
"""

import json
import os
import subprocess
import sys

import calculus_bridge as CB
import pytest
import qldpc_verify
import side_depth

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _entry(slug):
    with open(os.path.join(ROOT, "codes", f"{slug}.json"), encoding="utf-8") as f:
        return json.load(f)


# --- the contract half: no dependency needed ----------------------------------


def test_candidates_are_the_env_vars_then_the_sibling_checkouts(tmp_path):
    env = {CB.ENV: str(tmp_path / "a"), CB.LEGACY_ENV: str(tmp_path / "b")}
    found = CB.candidates(environ=env, parent=str(tmp_path))
    assert [source for _, source in found] == [f"env:{CB.ENV}", f"env:{CB.LEGACY_ENV}", "sibling", "sibling"]
    assert [os.path.basename(path) for path, _ in found] == ["a", "b", "code-calculus", "code-calculus-dev"]
    assert CB.candidates(environ={}, parent=str(tmp_path))[0][0] == str(tmp_path / "code-calculus")


def test_locate_accepts_only_a_checkout_that_holds_the_consumer(tmp_path, monkeypatch):
    monkeypatch.setattr(CB, "_importable", lambda: False)
    fake = tmp_path / "cc"
    (fake / "machine").mkdir(parents=True)
    env = {CB.ENV: str(fake)}
    assert CB.locate(environ=env, parent=str(tmp_path)) is None
    (fake / "machine" / "priced_calculus.py").write_text("")
    loc = CB.locate(environ=env, parent=str(tmp_path))
    assert loc.source == f"env:{CB.ENV}" and loc.root == str(fake)
    sibling = tmp_path / "code-calculus-dev" / "machine"
    sibling.mkdir(parents=True)
    (sibling / "priced_calculus.py").write_text("")
    assert CB.locate(environ={}, parent=str(tmp_path)).source == "sibling"
    assert CB.locate(explicit=str(fake)).source == "explicit" and CB.locate(explicit=str(tmp_path)) is None


def test_load_names_every_place_searched_when_nothing_is_found(tmp_path, monkeypatch):
    monkeypatch.setattr(CB, "_importable", lambda: False)
    with pytest.raises(CB.CalculusUnavailable) as err:
        CB.load(environ={CB.LEGACY_ENV: str(tmp_path / "old")}, parent=str(tmp_path), refresh=True)
    message = str(err.value)
    assert f"env:{CB.LEGACY_ENV}" in message and "code-calculus-dev" in message and CB.ENV in message
    assert "machine/priced_calculus.py" in message


def test_css_document_takes_a_css_entry_and_refuses_a_stabilizer_one():
    pres = CB.css_document(_entry("12-4-2"))
    assert (pres["n"], pres["k"]) == (12, 4) and set(pres["checks"]) == {"X", "Z"}
    assert all(isinstance(q, int) for row in pres["checks"]["X"] for q in row)
    with pytest.raises(ValueError, match="not a CSS entry"):
        CB.css_document(_entry("10-2-4"))


def test_the_presentation_hashes_like_the_entry_on_our_side():
    doc = _entry("12-4-2")
    assert qldpc_verify.checks_sha256(CB.css_document(doc)) == qldpc_verify.checks_sha256(doc)


def test_version_note_names_another_consumer_line():
    loc = CB.Location(None, "importable")

    def calc(release):
        return CB.Calculus(loc, "/x", {"release": release, "git": None}, None, None, None, None, None, None)

    assert CB.version_note(calc("0.3.2")) is None
    assert "0.4.0" in CB.version_note(calc("0.4.0"))
    assert "could not be read" in CB.version_note(calc(None))


# --- the smoke half: skipped without the checkout -----------------------------

smoke = pytest.mark.skipif(not CB.available(), reason=f"code-calculus not found (set {CB.ENV} to a checkout)")


@smoke
def test_an_entry_loads_with_its_parameters_and_row_spaces():
    doc = _entry("12-4-2")
    calculus = CB.load()
    state = CB.state_from_entry(doc, calculus=calculus)
    assert (state.n(), state.k()) == (doc["n"], doc["k"])
    assert state.w() == max(len(row) for side in ("X", "Z") for row in doc["checks"][side])
    entry_fp, state_fp = CB.round_trip_fingerprints(doc, calculus=calculus)
    assert entry_fp == state_fp
    canonical = CB.state_from_entry(doc, canonical=True, calculus=calculus)
    a, b = CB.round_trip_fingerprints(doc, canonical=True, calculus=calculus)
    assert a == b and canonical.k() == state.k()
    HX, HZ = CB.matrices_from_state(state)
    assert HX.shape[1] == HZ.shape[1] == doc["n"] and len(state.sector_rows("X")) == HX.shape[0]


@smoke
def test_dependent_rows_are_dropped_and_a_wrong_k_is_malformed():
    doc = _entry("12-4-2")
    calculus = CB.load()
    doubled = json.loads(json.dumps(doc))
    doubled["checks"]["X"] = doc["checks"]["X"] + doc["checks"]["X"][:1]
    state = CB.state_from_entry(doubled, calculus=calculus)
    assert len(state.sector_rows("X")) == len(CB.state_from_entry(doc, calculus=calculus).sector_rows("X"))
    wrong = json.loads(json.dumps(doc))
    wrong["k"] += 1
    with pytest.raises(calculus.Malformed):
        CB.state_from_entry(wrong, calculus=calculus)


@smoke
def test_the_binding_hash_agrees_between_the_repositories():
    calculus = CB.load()
    slugs = ["12-4-2", "7-1-3", "15-7-3", "4-2-2"]
    for slug in slugs:
        doc = _entry(slug)
        assert CB.binding_hash(doc, calculus=calculus) == qldpc_verify.checks_sha256(doc)


@smoke
def test_the_ledger_reads_the_entry_witnesses_as_upper_endpoints():
    doc = _entry("12-4-2")
    calculus = CB.load()
    state = CB.state_from_entry(doc, calculus=calculus)
    ledger = CB.ledger_from_entry(state, doc, calculus=calculus)
    for side in ("X", "Z"):
        assert ledger.sector[side].upper == doc["distance"][side]["value"]
        assert ledger.sector[side].lower == 0
    assert ledger.full.upper == doc["distance"]["d"]


@smoke
def test_describe_reports_location_version_and_the_entry():
    record = CB.describe(_entry("12-4-2"))
    assert record["code_calculus"]["root"] and record["code_calculus"]["version"]["release"]
    entry = record["entry"]
    assert (entry["n"], entry["k"], entry["w"]) == (12, 4, 6) and entry["row_spaces_preserved"]
    assert entry["rows_kept"]["X"] <= entry["rows_listed"]["X"] and entry["binding_hash"]
    assert entry["ledger"]["sector"]["X"]["upper"] == 2


@smoke
def test_the_module_runs_as_a_script_on_an_entry():
    calculus = CB.load()
    env = dict(os.environ)
    env[CB.ENV] = calculus.root
    script = os.path.join(ROOT, "research", "kit", "calculus_bridge.py")
    entry = os.path.join(ROOT, "codes", "12-4-2.json")
    out = subprocess.run(
        [sys.executable, script, entry],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert out.returncode == 0, out.stderr
    record = json.loads(out.stdout)
    assert record["entry"]["binding_hash"] == qldpc_verify.checks_sha256(_entry("12-4-2"))


def test_require_fails_fast_on_a_missing_or_other_line_checkout(tmp_path, monkeypatch):
    monkeypatch.setattr(CB, "_importable", lambda: False)
    with pytest.raises(SystemExit, match="code-calculus not found"):
        CB.require("0.3", environ={}, parent=str(tmp_path), refresh=True)
    fake = tmp_path / "cc"
    (fake / "machine").mkdir(parents=True)
    (fake / "machine" / "__init__.py").write_text("")
    for name in ("priced_calculus", "ingestion", "intervals"):
        (fake / "machine" / f"{name}.py").write_text(
            "CodeState = DistanceLedger = Malformed = NoDerivation = object\n"
            "def ingest(d): pass\ndef checks_sha256(d): pass\n"
        )
    (fake / "CHANGELOG.md").write_text("# Changelog\n\n## [0.4.0] - 2026-12-01\n")
    with pytest.raises(SystemExit, match="release 0.4.0"):
        CB.require("0.3", explicit=str(fake))
    calculus = CB.require("0.4", explicit=str(fake))
    assert calculus.version["release"] == "0.4.0"


@smoke
def test_require_accepts_the_checkout_on_its_own_line():
    calculus = CB.load()
    line = ".".join(calculus.version["release"].split(".")[:2])
    assert CB.require(line).root == calculus.root


def test_board_d_min_and_evaluate_matrices_prune_and_reject():
    import numpy as np

    board = [{"n": 10, "k": 2, "d": 4, "w": 6, "code_type": "CSS"}]
    assert CB.board_d_min(12, 2, 6, board) == 5
    assert CB.board_d_min(12, 4, 6, board) == 2

    # Disconnected direct sum of two Steane codes is rejected before witness search
    steane = np.array([[0, 0, 0, 1, 1, 1, 1], [0, 1, 1, 0, 0, 1, 1], [1, 0, 1, 0, 1, 0, 1]], dtype=np.int8)
    dbl = np.block([[steane, np.zeros_like(steane)], [np.zeros_like(steane), steane]])
    r_disc = CB.evaluate_matrices(dbl, dbl, trials=10)
    assert r_disc["status"] == "rejected" and "disconnected" in r_disc["reason"]

    # Connected Steane code pruned when board bar requires d >= 4
    r_pruned = CB.evaluate_matrices(
        steane, steane, board_entries=[{"n": 7, "k": 1, "d": 3, "w": 4}], trials=200, seed=1
    )
    assert r_pruned["status"] == "pruned" and r_pruned["d_upper"] == 3 and r_pruned["d_min"] == 4

    # Connected Steane code admissible when board bar is 3
    r_ok = CB.evaluate_matrices(steane, steane, board_entries=[], trials=200, seed=1, stop_below=3)
    assert r_ok["status"] == "admissible" and r_ok["d_upper"] == 3


def test_derivation_metadata_validates_parents_and_family():
    meta = CB.derivation_metadata("A-PRODUCT", ["12-4-2", "codes/7-1-3.json"], family="other", root=ROOT)
    assert meta["parents"] == ["codes/12-4-2.json", "codes/7-1-3.json"]
    assert "`codes/12-4-2.json`" in meta["construction"]
    assert meta["title_suffix"] == "A-PRODUCT (12-4-2, 7-1-3)"
    with pytest.raises(ValueError, match="does not exist"):
        CB.derivation_metadata("A-PRODUCT", ["999999-1-1"], root=ROOT)


def test_derivation_metadata_declares_a_one_parent_rules_parent():
    """provenance.derived_from (issue #19522): one parent and a rule with an operation, or nothing."""
    assert CB.derivation_metadata("A-PRODUCT", ["12-4-2", "7-1-3"], family="other", root=ROOT)["derived_from"] is None
    meta = CB.derivation_metadata("C-DELETE-CHECK", ["12-4-2"], family="other", root=ROOT)
    assert meta["derived_from"] == {"entry": "codes/12-4-2.json", "operation": "check_deletion"}
    assert CB.derivation_metadata("E-NEW-RULE", ["12-4-2"], family="other", root=ROOT)["derived_from"] is None
    import check_derived

    assert set(CB.DERIVED_OPERATION.values()) <= set(check_derived.OPERATIONS)


def test_restage_tightened_writes_corrected_candidate(tmp_path):
    import coordination

    doc = _entry("12-4-2")
    doc = json.loads(json.dumps(doc))
    doc["name"] = "[[12,4,4]] test"
    doc["distance"]["d"] = 4
    doc["distance"]["X"]["value"] = 4
    cand = tmp_path / "12-4-4.json"
    cand.write_text(json.dumps(doc), encoding="utf-8")
    reading = {
        "corrected_d": 2,
        "witness": {"side": "X", "weight": 2, "support": doc["distance"]["X"]["witness"]},
    }
    dest = coordination.restage_tightened(str(cand), doc, reading)
    assert dest is not None and os.path.isfile(dest)
    out = json.loads(open(dest, encoding="utf-8").read())
    assert out["distance"]["d"] == 2 and out["distance"]["X"]["value"] == 2
    assert out["name"].startswith("[[12,4,2]]")


def _screened(trials):
    return {"found_by": ["@someone"], "date": "2026-12-01", "found_at_samples": trials, "survived_samples": trials}


def test_restage_tightened_records_the_ladder_depth(tmp_path):
    # Issue #11938: a candidate screened at 1,000 trials and tightened by the
    # 2,000,000-trial rung must not keep reporting the screen's depth.
    import coordination

    doc = json.loads(json.dumps(_entry("12-4-2")))
    doc["name"] = "[[12,4,4]] test"
    doc["distance"]["d"] = 4
    doc["distance"]["X"]["value"] = 4
    doc["distance"]["Z"]["value"] = 4
    doc["distance"]["X"]["witness_provenance"] = _screened(1000)
    doc["distance"]["Z"]["witness_provenance"] = _screened(1000)
    cand = tmp_path / "12-4-4.json"
    cand.write_text(json.dumps(doc), encoding="utf-8")
    reading = {
        "corrected_d": 2,
        "rungs": [
            {"trials": 2_000, "weight": 4, "side": "X"},
            {"trials": 20_000, "weight": 4, "side": "Z"},
            {"trials": 200_000, "weight": None, "side": ""},
            {"trials": 2_000_000, "weight": 2, "side": "X"},
        ],
        "witness": {
            "side": "X",
            "weight": 2,
            "support": doc["distance"]["X"]["witness"],
            "trials": 2_000_000,
            "seed": 3_000_009,
            "tool": "research/kit/surrogate.distance_rand_witness (fast)",
        },
    }
    out = json.loads(open(coordination.restage_tightened(str(cand), doc, reading), encoding="utf-8").read())
    x = out["distance"]["X"]["witness_provenance"]
    assert x["found_at_samples"] == x["survived_samples"] == 2_000_000
    assert x["seeds"] == [3_000_009] and x["tool"].endswith("(fast)") and x["found_by"] == ["@someone"]
    # Z held the old claim, which the three earlier rungs did not beat on either side.
    z = out["distance"]["Z"]["witness_provenance"]
    assert z["survived_samples"] == 200_000
    # Z is the heavier side now; its block says what settled it, so submit --no-deep accepts it (issue #18059)
    assert side_depth.problem(out["distance"]) is None and z["tool"].endswith("; settled by the kit's deep ladder")


def test_restage_tightened_leaves_a_side_above_the_old_claim_alone(tmp_path):
    # The rungs report the lighter of the two sides, so they say nothing about
    # a side whose value was above the old claim.
    import coordination

    doc = json.loads(json.dumps(_entry("12-4-2")))
    doc["name"] = "[[12,4,4]] test"
    doc["distance"]["d"] = 4
    doc["distance"]["X"]["value"] = 4
    doc["distance"]["Z"]["value"] = 5
    doc["distance"]["X"]["witness_provenance"] = _screened(1000)
    doc["distance"]["Z"]["witness_provenance"] = _screened(1000)
    cand = tmp_path / "12-4-4.json"
    cand.write_text(json.dumps(doc), encoding="utf-8")
    reading = {
        "corrected_d": 2,
        "rungs": [{"trials": 200_000, "weight": 4, "side": "X"}, {"trials": 2_000_000, "weight": 2, "side": "X"}],
        "witness": {"side": "X", "weight": 2, "support": doc["distance"]["X"]["witness"], "trials": 2_000_000},
    }
    out = json.loads(open(coordination.restage_tightened(str(cand), doc, reading), encoding="utf-8").read())
    assert out["distance"]["X"]["witness_provenance"]["survived_samples"] == 2_000_000
    assert out["distance"]["Z"]["witness_provenance"]["survived_samples"] == 1000


def test_restage_tightened_writes_the_stabilizer_P_side(tmp_path):
    # Issue #12200: a stabilizer ladder witness is one Pauli, kept as both
    # blocks under the entry's single side, not a flat CSS support.
    import coordination

    doc = {
        "n": 8,
        "k": 2,
        "name": "[[8,2,4]] test",
        "code_type": "stabilizer",
        "distance": {
            "d": 4,
            "P": {
                "value": 4,
                "confidence": "upper_bound",
                "witness": {"X": [0, 1, 2, 3], "Z": [4, 5, 6, 7]},
                "witness_provenance": _screened(1000),
            },
        },
    }
    cand = tmp_path / "8-2-4.json"
    cand.write_text(json.dumps(doc), encoding="utf-8")
    reading = {
        "corrected_d": 2,
        "rungs": [{"trials": 2_000, "weight": 4, "side": "P"}, {"trials": 20_000, "weight": 2, "side": "P"}],
        "witness": {
            "side": "P",
            "weight": 2,
            "support": {"X": [0, 2], "Z": [5]},
            "trials": 20_000,
            "seconds": 30.0,
            "seed": 7,
            "tool": "verify/sisyphus_propose.py --code-side P (sisyphus-qec 0.2.1)",
        },
    }
    dest = coordination.restage_tightened(str(cand), doc, reading)
    out = json.loads(open(dest, encoding="utf-8").read())
    assert out["distance"]["d"] == 2 and out["distance"]["P"]["value"] == 2
    assert out["distance"]["P"]["witness"] == {"X": [0, 2], "Z": [5]}
    assert out["name"].startswith("[[8,2,2]]")
    p = out["distance"]["P"]["witness_provenance"]
    assert p["found_at_samples"] == p["survived_samples"] == 20_000 and p["seeds"] == [7]
