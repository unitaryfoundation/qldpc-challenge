"""Tests for the search-reach record (verify/search_reach.py).

FOLD    A sweep report's lightest finds fold into one row per entry: the
        lightest weight over every search and run, the runs counted once per
        report, and a new row when the entry's d or checks change.
SEED    The first record is read off the recapture table at each entry's
        current d: a weight class at d is "reached", none at or below d is
        "unreached", and a stratum at another d is ignored.
STATUS  reached, unreached and refuted follow the lightest find against d; a
        row for another d or other checks says nothing.
SWEEP   refute_board.py's report carries the lightest find of every checked
        entry, refuted or not.
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import refute_board as RB
import search_reach as SR

DOC = {"n": 300, "k": 2, "checks": {"X": [[0, 1]], "Z": [[1, 2]]}, "distance": {"d": 40}}


def _report(seed, block, shard="0/12"):
    return {"seed": seed, "shard": shard, "lightest": block}


def test_fold_takes_the_lightest_find_and_counts_runs():
    rec = SR.new_file()
    dg = SR.code_digest(DOC)
    r1 = _report(1, {"codes/300-2-40.json": {"d": 40, "digest": dg, "ris": 52, "words": None, "sisyphus": 44}})
    r2 = _report(2, {"codes/300-2-40.json": {"d": 40, "digest": dg, "ris": None, "words": None, "sisyphus": 41}})
    assert SR.fold_reports(rec, [r1, r2]) == 2
    assert rec["entries"]["300-2-40"] == [40, 41, 2, dg]
    assert SR.status(rec["entries"]["300-2-40"], 40, dg) == "unreached"
    # the same report folded again counts nothing
    assert SR.fold_reports(rec, [r2]) == 0 and rec["entries"]["300-2-40"][2] == 2
    r3 = _report(3, {"codes/300-2-40.json": {"d": 40, "digest": dg, "ris": 40, "words": None, "sisyphus": None}})
    SR.fold_reports(rec, [r3])
    assert rec["entries"]["300-2-40"] == [40, 40, 3, dg]
    assert SR.status(rec["entries"]["300-2-40"], 40, dg) == "reached"


def test_a_changed_claim_or_code_starts_a_new_row():
    dg = SR.code_digest(DOC)
    row = [40, 40, 5, dg]
    assert SR.fold_row(row, 38, 45, dg) == [38, 45, 1, dg]
    assert SR.fold_row(row, 40, 45, "other") == [40, 45, 1, "other"]
    # a seeded row has no digest, and takes the first one it sees
    assert SR.fold_row([40, None, 3, None], 40, 44, dg) == [40, 44, 4, dg]


def test_status():
    dg = SR.code_digest(DOC)
    assert SR.status(None, 40) is None
    assert SR.status([40, None, 2, dg], 40, dg) == "unreached"
    assert SR.status([40, 70, 2, dg], 40, dg) == "unreached"
    assert SR.status([40, 40, 2, dg], 40, dg) == "reached"
    assert SR.status([40, 36, 2, dg], 40, dg) == "refuted"
    assert SR.status([40, 40, 2, dg], 38, dg) is None, "made at another d"
    assert SR.status([40, 40, 2, dg], 40, "other") is None, "made on other checks"
    assert SR.status([40, 40, 2, None], 40, dg) == "reached", "a seeded row is read on d alone"


def test_seed_from_the_recapture_table(tmp_path):
    def stratum(d, runs, classes):
        return {"claimed_d": d, "runs": runs, "trials": 1, "refuted_runs": 0, "classes": classes}

    hit = {"runs_with": 2, "censored": False, "op": {}, "cls": {}}
    table = {
        "a": {
            "X": {"ris/py/10s": stratum(12, ["1:1", "2:2"], {"12": hit})},
            "Z": {"ris/py/10s": stratum(12, ["1:1"], {})},
        },
        "b": {"X": {"ris/py/10s": stratum(50, ["1:1"], {})}},
        "c": {"X": {"ris/py/10s": stratum(30, ["1:1"], {"30": hit})}},  # made at the old d
        "gone": {"X": {"ris/py/10s": stratum(9, ["1:1"], {})}},
    }
    for slug, sides in table.items():
        (tmp_path / f"{slug}.json").write_text(json.dumps(sides))
    (tmp_path / "_table.json").write_text("{}")
    rows = SR.seed_from_table(str(tmp_path), {"a": 12, "b": 50, "c": 28})
    assert rows == {"a": [12, 12, 2, None], "b": [50, None, 1, None]}
    assert SR.status(rows["a"], 12) == "reached" and SR.status(rows["b"], 50) == "unreached"


def test_the_file_round_trips(tmp_path):
    rec = SR.new_file()
    rec["entries"] = {"b": [9, 9, 1, "x"], "a": [50, None, 2, None]}
    path = SR.save(rec, str(tmp_path / "r" / "search_reach.json"))
    text = open(path).read()
    assert '  "a": [50,null,2,null],\n  "b": [9,9,1,"x"]\n' in text, "one line per entry, sorted"
    assert SR.load(path) == rec
    assert SR.load(str(tmp_path / "missing.json")) == SR.new_file()


def test_census_by_type_and_band():
    rec = SR.new_file()
    docs = [("x", dict(DOC)), ("y", {**DOC, "distance": {"d": 12}}), ("z", {**DOC, "distance": {"d": 25}})]
    rec["entries"] = {"x": [40, None, 1, SR.code_digest(DOC)], "y": [12, 12, 1, None]}
    got = SR.census(rec, docs, proved={"z": 25})
    assert got == {
        ("CSS", "d>=40"): {"unreached": 1},
        ("CSS", "d<20"): {"reached": 1},
        ("CSS", "20<=d<40"): {"certified": 1},
    }


def test_the_sweep_report_keeps_every_lightest_find(tmp_path):
    os.makedirs(tmp_path / "codes")
    for slug, d in (("300-2-40", 40), ("280-2-30", 30)):
        (tmp_path / "codes" / f"{slug}.json").write_text(json.dumps({**DOC, "n": int(slug[:3]), "distance": {"d": d}}))
    paths = RB.board_paths(str(tmp_path))

    def stub(doc, seed=0):
        return (False, 46, None, 10) if doc["distance"]["d"] == 40 else (True, 28, [1], 10)

    rep = RB.refute_paths(
        paths,
        5,
        root=str(tmp_path),
        refute=stub,
        out=lambda s: None,
        sisyphus=lambda doc, path, seed: (False, 43, None, 1),
    )
    assert rep["lightest"]["codes/300-2-40.json"] == {
        "d": 40,
        "digest": SR.code_digest({**DOC, "distance": {"d": 40}}),
        "ris": 46,
        "words": None,
        "sisyphus": 43,
    }
    # a refuted entry is recorded too; Sisyphus does not run on it
    assert rep["lightest"]["codes/280-2-30.json"]["ris"] == 28
    assert rep["lightest"]["codes/280-2-30.json"]["sisyphus"] is None
    rec = SR.new_file()
    SR.fold_reports(rec, [rep])
    assert SR.status(rec["entries"]["300-2-40"], 40) == "unreached"
    assert SR.status(rec["entries"]["280-2-30"], 30) == "refuted"
