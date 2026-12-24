"""`qldpc submit` refuses a code its track cell already dominates (issue #5700).

The board's [[12,4,2]] goes in as an .npz and is searched for real; the board is
a stub holding a [[12,4,3]] at the same check weight, which dominates it, a twin
that ties, and a heavier entry in a looser cell, so the test is about the
refusal, the opt-in, and the record rather than about today's board.
"""

import argparse
import json
import os

import numpy as np
import pytest
import qldpc
from commands import submit
from qldpc_verify import _matrix

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAST = ["--trials", "300", "--fast-trials", "0", "--no-circuit", "--family", "other"]


def _row(slug, n, k, d, w, wc, lc="unrestricted"):
    return {
        "slug": slug,
        "n": n,
        "k": k,
        "d": d,
        "w": w,
        "code_type": "CSS",
        "eff": round(k * d * d / n, 3),
        "weight_class": wc,
        "locality_class": lc,
    }


DOMINATOR = _row("12-4-3", 12, 4, 3, 6, "weight-6")
TWIN = _row("12-4-2-b", 12, 4, 2, 6, "weight-6")
HEAVY = _row("10-4-3", 10, 4, 3, 10, "weight-9plus")
DOM = "[[12,4,3]] w=6 12-4-3.json"


@pytest.fixture(scope="module")
def npz(tmp_path_factory):
    doc = json.load(open(os.path.join(ROOT, "codes", "12-4-2.json")))
    n = doc["n"]
    path = tmp_path_factory.mktemp("in") / "bb12.npz"
    np.savez(path, hx=_matrix(doc["checks"]["X"], n), hz=_matrix(doc["checks"]["Z"], n))
    return str(path)


@pytest.fixture(autouse=True)
def _board(monkeypatch, tmp_path):
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda quiet=False: [dict(DOMINATOR), dict(TWIN), dict(HEAVY)])
    monkeypatch.setattr(qldpc, "_board_identities", lambda: ([], lambda rep: (set(), set())))
    monkeypatch.setattr(qldpc.coordination, "CANDIDATES", str(tmp_path / "staging"))


def _record(capsys):
    captured = capsys.readouterr()
    return json.loads(captured.out), captured.err


def test_a_dominated_code_is_refused_before_anything_is_written(npz, capsys, tmp_path):
    out = str(tmp_path / "codes")
    rc = qldpc.main(["submit", npz, "--authors", "@me", "--json", "--out", out, *FAST])
    record, err = _record(capsys)
    assert rc == 1 and not record["ok"]
    assert record["error"]["stage"] == "frontier" and record["error"]["class"] == "frontier"
    msg = record["error"]["message"]
    assert msg.startswith(f"not board-advancing: dominated in its track cell by {DOM}.")
    assert "AGENTS.md" in msg and "there is no opt-in" in msg
    assert record["novelty"] == {
        "board_advancing": False,
        "dominated_by": [DOM],
        "ties": ["[[12,4,2]] w=6 12-4-2-b.json"],
        "side_by_side": [],
    }
    assert "submission refused; nothing written to the board" in err
    assert not os.path.exists(out)


def test_a_dry_run_reports_what_the_real_run_would_refuse(npz, capsys, tmp_path):
    out = str(tmp_path / "codes")
    rc = qldpc.main(["submit", npz, "--authors", "@me", "--dry-run", "--json", "--out", out, *FAST])
    record, err = _record(capsys)
    assert rc == 0 and record["ok"] and record["stage"] == "dry-run"
    assert record["novelty"]["dominated_by"] == [DOM]
    assert any(p.startswith("not board-advancing") for p in record["would_refuse"])
    assert "the real run would be refused as not board-advancing" in err
    assert not os.path.exists(out)


def test_a_dry_run_summary_shows_the_frontier_verdict(npz, capsys, tmp_path):
    out = str(tmp_path / "codes")
    rc = qldpc.main(["submit", npz, "--authors", "@me", "--dry-run", "--out", out, *FAST])
    text = capsys.readouterr().out
    assert rc == 0
    assert f"frontier     NOT board-advancing: dominated by {DOM}" in text
    assert "NOT board-advancing" in text and "the real run refuses this" in text


def test_there_is_no_flag_to_file_a_dominated_code(npz, capsys, tmp_path):
    out = str(tmp_path / "codes")
    with pytest.raises(SystemExit):
        qldpc.main(["submit", npz, "--authors", "@me", "--json", "--out", out, "--allow-non-frontier", *FAST])
    assert not os.path.exists(out)


def test_an_occupied_point_is_refused_too(npz, capsys, tmp_path, monkeypatch):
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda quiet=False: [dict(TWIN), dict(HEAVY)])
    out = str(tmp_path / "codes")
    rc = qldpc.main(["submit", npz, "--authors", "@me", "--json", "--out", out, *FAST])
    record, _ = _record(capsys)
    assert rc == 1 and record["error"]["stage"] == "frontier"
    assert "12-4-2-b.json" in record["error"]["message"] and "one code per point" in record["error"]["message"]
    assert record["novelty"] == {
        "board_advancing": True,
        "dominated_by": [],
        "ties": ["[[12,4,2]] w=6 12-4-2-b.json"],
        "side_by_side": [],
    }
    assert not os.path.exists(out)


def test_a_board_that_neither_dominates_nor_ties_lets_it_through(npz, capsys, tmp_path, monkeypatch):
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda quiet=False: [dict(HEAVY)])
    out = str(tmp_path / "codes")
    rc = qldpc.main(["submit", npz, "--authors", "@me", "--json", "--out", out, *FAST])
    record, _ = _record(capsys)
    assert rc == 0
    assert record["novelty"] == {"board_advancing": True, "dominated_by": [], "ties": [], "side_by_side": []}
    body = open(record["body_file"], encoding="utf-8").read()
    assert "Non-frontier result" not in body


def _check(monkeypatch, board, d_circ, *, dry_run=False, no_circuit=False, revision=None):
    """Run the two frontier steps of submit around a circuit tier of distance ``d_circ``."""
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda quiet=False: board)
    monkeypatch.setattr(qldpc, "_board_codes_dir", lambda: "/board/codes")
    args = argparse.Namespace(dry_run=dry_run, no_circuit=no_circuit, out="/board/codes")
    doc = {"n": 12, "k": 4, "distance": {"d": 2}}
    report = {
        "computed": {"max_check_weight": 6, "weight_class": "weight-6", "locality_class": "unrestricted"},
    }
    res = {"revision": revision}
    rc = submit._frontier_check(doc, report, args, res)
    if rc == 0:
        doc["circuit"] = {"d_circ": {"X": {"value": d_circ}, "Z": {"value": 2}}}
        rc = submit._circuit_exemption_check(doc, args, res)
    return rc, res


def test_circuits_that_beat_the_holder_file_a_tied_code(monkeypatch):
    rc, res = _check(monkeypatch, [dict(TWIN, d_circ=1)], 2)
    assert rc == 0 and res["novelty"]["circuit_exemption"]["exempt"]
    rc, res = _check(monkeypatch, [dict(TWIN, d_circ=1)], 1)  # generated, but no better than the holder's
    assert rc == 1 and "no circuit-frontier exception" in res["error"]["message"]
    rc, res = _check(monkeypatch, [dict(TWIN, d_circ=1)], 2, no_circuit=True)
    assert rc == 1
    rc, res = _check(monkeypatch, [dict(TWIN, d_circ=None)], 2)  # refused before any circuit is generated
    assert rc == 1 and "circuit_exemption" not in res["novelty"]


def test_the_same_code_over_its_own_entry_is_a_revision_not_a_tie(monkeypatch):
    revision = {"existing": "/board/codes/12-4-2-b.json", "same_code": True, "strictly_better": True}
    rc, res = _check(monkeypatch, [dict(TWIN)], 2, no_circuit=True, revision=revision)
    assert rc == 0 and res["novelty"]["revises_own_entry"]
    elsewhere = dict(revision, existing="/scratch/12-4-2-b.json")
    assert _check(monkeypatch, [dict(TWIN)], 2, no_circuit=True, revision=dict(elsewhere, same_code=False))[0] == 1


def test_a_code_smaller_entries_match_side_by_side_is_refused(monkeypatch):
    """Two of the board's [[6,4,2]], certified at 2, hold a [[12,8,2]]."""
    piece = _row("6-4-2", 6, 4, 2, 6, "weight-6")
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda quiet=False: [piece])
    doc = {"n": 12, "k": 8, "distance": {"d": 2}}
    report = {"computed": {"max_check_weight": 6, "weight_class": "weight-6", "locality_class": "unrestricted"}}
    args = argparse.Namespace(dry_run=False, no_circuit=True, out="/board/codes")
    res = {}
    assert submit._frontier_check(doc, report, args, res) == 1
    assert "2 x 6-4-2.json, side by side" in res["error"]["message"]
    assert res["novelty"]["side_by_side"] == ["6-4-2", "6-4-2"] and res["novelty"]["board_advancing"]
    assert submit._frontier_check(dict(doc, k=9), report, args, {}) == 0
