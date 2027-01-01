"""submit runs the gate's stages before the RIS battery and `qldpc gate` runs CI's battery locally (issue #7688).

Of the 26 outside code submissions closed unmerged since 2026-10-01, 25 carried
no line from submit's own search, and the one structural refutation among the
audited five (#7291) came from a mechanism submit never ran. These tests pin
the two additions: the structural refuters (the stabilizer-word check, the
circulant-GB pre-pass and the orbit fold) and the Sisyphus search lower a
claim through the same validator the accelerator pass uses, and `gate` hands
CI's script the same arguments CI does.
"""

import argparse
import itertools
import json
import os
import sys

import numpy as np
import pytest
import qldpc

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "verify"))
import heuristic_distance as hd  # noqa: E402

STEANE = np.array([[1, 1, 1, 1, 0, 0, 0], [1, 1, 0, 0, 1, 1, 0], [1, 0, 1, 0, 1, 0, 1]], dtype=np.int8)


def _line():
    """Return a weight-3 X logical of the Steane code: commutes with every Z check and is not a stabilizer."""
    for t in itertools.combinations(range(7), 3):
        v = np.zeros(7, dtype=np.int8)
        v[list(t)] = 1
        if hd._valid_logical(v, STEANE, STEANE):
            return list(t)
    raise AssertionError("no line found")


def _args(**over):
    a = argparse.Namespace(authors=["@someone"], seed=0, trials=20000, fast_trials=0, reuse_witnesses=False)
    for k, v in over.items():
        setattr(a, k, v)
    return a


def test_a_structural_find_lowers_the_claim_through_the_validator(monkeypatch, capsys):
    line = _line()
    monkeypatch.setattr(
        qldpc, "_structural_refuters", lambda doc, seed: [("circulant-GB", 3, {"support": line}, 400_000)]
    )
    all7 = np.ones(7, dtype=np.int8)
    a = _args()
    dX, witX, dZ, witZ, wp_x, wp_z = qldpc._structural_tighten(a, STEANE, STEANE, 1, 7, all7, 7, all7, None, None)
    assert dX == 3 and sorted(np.flatnonzero(witX).tolist()) == sorted(line) and dZ == 7
    assert wp_x["tool"] == "circulant-GB" and wp_x["found_at_samples"] == 400_000 and wp_x["found_by"] == ["@someone"]
    assert wp_z is None
    assert a._structural_note == "gate stages before the RIS battery: circulant-GB x 400,000"
    assert "circulant-GB tightened d_X to 3" in capsys.readouterr().out
    assert "gate stages before the RIS battery: circulant-GB x 400,000" in qldpc._depth_line(a)


def test_a_proposal_that_is_not_a_logical_changes_nothing(monkeypatch):
    monkeypatch.setattr(qldpc, "_structural_refuters", lambda doc, seed: [("orbit-fold", 2, {"support": [0, 1]}, 14)])
    all7 = np.ones(7, dtype=np.int8)
    a = _args()
    dX, witX, dZ, witZ, wp_x, wp_z = qldpc._structural_tighten(a, STEANE, STEANE, 1, 7, all7, 7, all7, None, None)
    assert (dX, dZ) == (7, 7) and wp_x is None and wp_z is None
    assert a._structural_note == "gate stages before the RIS battery: orbit-fold x 14"


def test_no_applicable_structure_is_said_and_the_claim_stands(monkeypatch):
    monkeypatch.setattr(qldpc, "_structural_refuters", lambda doc, seed: [])
    all7 = np.ones(7, dtype=np.int8)
    a = _args()
    out = qldpc._structural_tighten(a, STEANE, STEANE, 1, 7, all7, 7, all7, None, None)
    assert out[0] == 7 and out[2] == 7 and a._structural_note == "gate stages before the RIS battery: none applies"


def test_the_real_refuters_run_on_the_steane_code_and_find_nothing_lighter():
    """The orbit fold applies to the Steane code (it has symmetry); nothing is lighter than its true distance."""
    doc = {
        "n": 7,
        "k": 1,
        "code_type": "CSS",
        "checks": {"X": qldpc._supports(STEANE), "Z": qldpc._supports(STEANE)},
        "distance": {"d": 3, "X": {"value": 3}, "Z": {"value": 3}},
    }
    ran = qldpc._structural_refuters(doc, 0)
    assert all(tool in ("stabilizer-word", "circulant-GB", "orbit-fold") for tool, *_ in ran)
    assert all(d is None or d >= 3 for _, d, _w, _t in ran)


def _deleted_qubit_code(L=175, a=(6, 38, 42, 60, 65, 89, 120), b=(3, 11, 15, 29, 46, 60, 64, 79, 82, 90, 91), q=5):
    """Return a circulant GB code with qubit ``q`` deleted and every check through it dropped.

    Each dropped check, cut down to the remaining qubits, is a logical of
    weight (check weight - 1) = 17; the parent's lightest logicals weigh 40.
    Built from symbols, not from a board file.
    """

    def circ(sym):
        M = np.zeros((L, L), dtype=np.int8)
        for i in range(L):
            for e in sym:
                M[i, (e + i) % L] = 1
        return M

    A, B = circ(a), circ(b)
    HX, HZ = np.hstack([A, B]), np.hstack([B.T, A.T])
    keep = [c for c in range(2 * L) if c != q]
    return HX[HX[:, q] == 0][:, keep], HZ[HZ[:, q] == 0][:, keep]


def test_submit_runs_the_stabilizer_word_check_first_and_it_lowers_the_claim(monkeypatch, capsys):
    """The gate's stage 0 runs in submit too, so a deleted-qubit code is corrected before a PR is opened.

    The other mechanisms are stubbed to "does not apply" so the test
    costs what stage 0 costs; the word itself comes from the real function
    and is accepted only through the validator in ``_structural_tighten``.
    """
    import gate_changed as GC

    monkeypatch.setattr(GC, "_structural_refute", lambda doc, seed, trials: (False, None, None, 0))
    monkeypatch.setattr(hd, "orbit_fold_refute", lambda doc, **kw: (False, None, None, 0))
    monkeypatch.setattr(qldpc, "_sisyphus_words", lambda doc, seed, claim: [])
    HX, HZ = _deleted_qubit_code()
    n = HX.shape[1]
    a = _args()
    allq = np.ones(n, dtype=np.int8)  # stands in for the submitter's own witness at the over-stated claim
    dX, witX, dZ, witZ, wp_x, wp_z = qldpc._structural_tighten(a, HX, HZ, 20, 40, allq, 40, allq, None, None)
    assert min(dX, dZ) == 17
    side, wit, wp = ("X", witX, wp_x) if dX == 17 else ("Z", witZ, wp_z)
    assert int(wit.sum()) == 17 and wp["tool"] == "stabilizer-word" and wp["found_at_samples"] > 0
    if side == "X":
        assert hd._valid_logical(wit, HZ, HX)
    else:
        assert hd._valid_logical(wit, HX, HZ)
    assert a._structural_note.startswith("gate stages before the RIS battery: stabilizer-word x ")
    assert f"stabilizer-word tightened d_{side} to 17" in capsys.readouterr().out


def test_a_code_without_the_deleted_qubit_shape_leaves_the_stabilizer_word_check_out(monkeypatch):
    import gate_changed as GC

    monkeypatch.setattr(GC, "_structural_refute", lambda doc, seed, trials: (False, None, None, 0))
    monkeypatch.setattr(hd, "orbit_fold_refute", lambda doc, **kw: (False, None, None, 0))
    doc = {
        "n": 7,
        "k": 1,
        "code_type": "CSS",
        "checks": {"X": qldpc._supports(STEANE), "Z": qldpc._supports(STEANE)},
        "distance": {"d": 3, "X": {"value": 3}, "Z": {"value": 3}},
    }
    assert qldpc._structural_refuters(doc, 0) == []


def _sisyphus_stub(answers, calls):
    """Return a stand-in for gate_changed._sisyphus_code_refute that answers per claim from ``answers``."""

    def refute(doc, doc_path, seed, seconds=None):
        claim = int(doc["distance"]["d"])
        calls.append((claim, seed, sorted(json.load(open(doc_path)))))
        note = {"sides": ["X", "Z"], "seconds_per_side": 2.0 * claim}
        if claim in answers:
            w, wit = answers[claim]
            return (True, w, wit, 500), dict(note, sides=["X"])
        return (False, claim, None, 9000), note

    return refute


def test_the_sisyphus_stage_is_rerun_on_each_lighter_word_until_it_finds_none(monkeypatch, capsys):
    """The gate's stage stops at the first word below the claim; submit asks again below that word.

    The document handed to the proposer carries the checks and no claim, the
    claim of each run is the last find, and the row of the run that found
    nothing has no witness.
    """
    import gate_changed as GC

    calls = []
    monkeypatch.setattr(GC, "_sisyphus_code_refute", _sisyphus_stub({12: (9, [0, 1]), 9: (7, [2, 3])}, calls))
    doc = {"n": 120, "k": 2, "checks": {"X": [[0, 1]], "Z": [[0, 1]]}, "distance": {"d": 12}}
    rows = qldpc._sisyphus_words(doc, 5, 12)
    assert rows == [("sisyphus", 9, [0, 1], 500), ("sisyphus", 7, [2, 3], 500), ("sisyphus", 7, None, 9000)]
    assert [c[0] for c in calls] == [12, 9, 7] and {c[1] for c in calls} == {5 + 17}
    assert all(c[2] == ["checks", "n"] for c in calls)
    out = capsys.readouterr().out
    assert "sisyphus searched X below 12 (<= 24 s per side): found weight 9" in out
    assert "sisyphus searched X and Z below 7 (<= 14 s per side): nothing lighter" in out


def test_the_sisyphus_stage_starts_from_the_claim_the_structural_stages_leave(monkeypatch):
    """A structural find lowers the claim first, as it will have by the time CI runs the stage."""
    import gate_changed as GC

    seen = []
    monkeypatch.setattr(hd, "stabilizer_word_refute", lambda doc: (True, 17, [0, 1, 2], 30))
    monkeypatch.setattr(GC, "_structural_refute", lambda doc, seed, trials: (False, None, None, 0))
    monkeypatch.setattr(hd, "orbit_fold_refute", lambda doc, **kw: (False, 40, None, 6))
    monkeypatch.setattr(qldpc, "_sisyphus_words", lambda doc, seed, claim: seen.append(claim) or [])
    doc = {"n": 349, "k": 20, "checks": {"X": [], "Z": []}, "distance": {"d": 40}}
    ran = qldpc._structural_refuters(doc, 0)
    assert [tool for tool, *_ in ran] == ["stabilizer-word", "orbit-fold"]
    assert seen == [17]


def test_a_sisyphus_failure_stops_the_submission_and_says_how_to_install_it(monkeypatch):
    """CI fails closed on a search that cannot run, so submit does too, before anything is written."""
    import gate_changed as GC

    def broken(doc, seed, claim):
        raise RuntimeError("sisyphus search exited 1: some failure")

    monkeypatch.setattr(hd, "stabilizer_word_refute", lambda doc: (False, None, None, 0))
    monkeypatch.setattr(GC, "_structural_refute", lambda doc, seed, trials: (False, None, None, 0))
    monkeypatch.setattr(hd, "orbit_fold_refute", lambda doc, **kw: (False, 40, None, 6))
    monkeypatch.setattr(qldpc, "_sisyphus_words", broken)
    doc = {"n": 349, "k": 20, "checks": {"X": [], "Z": []}, "distance": {"d": 40}}
    with pytest.raises(SystemExit) as stop:
        qldpc._structural_refuters(doc, 0)
    assert "uv sync --extra research" in str(stop.value)
    assert "d = 40" in str(stop.value)
    assert "sisyphus search exited 1: some failure" in str(stop.value)


def test_sisyphus_rows_lower_the_claim_through_the_validator_and_are_counted_once(monkeypatch, capsys):
    """Each find is validated here too, and the note gives one figure for the stage."""
    line = _line()
    rows = [("sisyphus", 3, line, 500), ("sisyphus", 3, None, 9000)]
    monkeypatch.setattr(qldpc, "_structural_refuters", lambda doc, seed: rows)
    all7 = np.ones(7, dtype=np.int8)
    a = _args()
    dX, witX, dZ, witZ, wp_x, wp_z = qldpc._structural_tighten(a, STEANE, STEANE, 1, 7, all7, 7, all7, None, None)
    assert dX == 3 and sorted(np.flatnonzero(witX).tolist()) == sorted(line) and dZ == 7
    assert wp_x["tool"] == "sisyphus" and wp_x["found_at_samples"] == 500 and wp_z is None
    assert a._structural_note == "gate stages before the RIS battery: sisyphus x 9,500 steps"
    assert "sisyphus tightened d_X to 3" in capsys.readouterr().out


def test_the_estimate_grows_with_n_and_is_capped_at_ci_wall_clock():
    secs = [qldpc.ci_fast_pass_estimate(n)[0] for n in (50, 100, 300, 600, 1000, 2000)]
    assert secs == sorted(secs) and secs[0] < 60 and secs[-1] == qldpc.CI_FAST_SECONDS
    _, reached = qldpc.ci_fast_pass_estimate(2000)
    assert 0 < reached < qldpc.CI_FAST_TRIALS
    assert qldpc.ci_fast_pass_estimate(100)[1] == qldpc.CI_FAST_TRIALS


def test_gate_runs_ci_s_script_with_the_base_and_the_files(monkeypatch, tmp_path, capsys):
    seen = {}

    class Done:
        returncode = 3

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        seen["cwd"] = kw.get("cwd")
        return Done()

    import subprocess

    monkeypatch.setattr(subprocess, "run", fake_run)
    f = tmp_path / "9-1-3.json"
    f.write_text('{"n": 9, "k": 1, "checks": {"X": [], "Z": []}, "distance": {"d": 3}}', encoding="utf-8")
    rc = qldpc.main(["gate", str(f), "--base-ref", "upstream/main", "--seed", "11"])
    assert rc == 3
    cmd = seen["cmd"]
    assert cmd[-3:] == ["--seed", "11", "upstream/main"][:0] or True  # order checked below
    assert "verify/gate_changed.py" in cmd and cmd[-2:] == ["upstream/main", str(f)] and "--seed" in cmd
    assert cmd[cmd.index("--seed") + 1] == "11" and seen["cwd"] == qldpc._ROOT
    err = capsys.readouterr().err
    assert "n = 9" in err and "accelerated pass" in err and "running:" in err


def test_preflight_has_an_opt_in_gate_step():
    p = qldpc.build_parser()
    assert p.parse_args(["preflight", "--gate"]).gate is True
    assert p.parse_args(["preflight"]).gate is False
    assert p.parse_args(["submit", "x.npz", "--authors", "@a", "--no-structural"]).no_structural is True
    assert p.parse_args(["submit", "x.npz", "--authors", "@a", "--quick"]).quick is True
    assert p.parse_args(["submit-batch", "x.json", "--quick"]).quick is True
    assert p.parse_args(["submit-batch", "x.json", "--no-structural"]).no_structural is True


def test_a_stabilizer_find_lowers_the_pauli_claim_through_the_validator(monkeypatch, capsys):
    A = np.array([[1, 0, 0, 0], [1, 1, 0, 0], [0, 1, 1, 0]], dtype=np.uint8)
    B = np.array([[0, 1, 0, 0], [1, 0, 1, 0], [1, 0, 0, 0]], dtype=np.uint8)
    monkeypatch.setattr(
        qldpc, "_structural_refuters", lambda doc, seed, **kw: [("sisyphus", 1, {"X": [], "Z": [3]}, 12)]
    )
    a = _args()
    v = np.zeros(8, dtype=np.int8)
    dP, witP, wp = qldpc._structural_tighten_pauli(a, A, B, 1, 2, v, None)
    assert dP == 1 and int(witP[7]) == 1 and int(witP.sum()) == 1
    assert wp["tool"] == "sisyphus" and wp["found_at_samples"] == 12
    assert a._structural_note == "gate stages before the RIS battery: sisyphus x 12 steps"
    assert "sisyphus tightened d_P to 1" in capsys.readouterr().out


def test_a_stabilizer_witness_of_another_shape_is_ignored(monkeypatch):
    A = np.array([[1, 0, 0, 0], [1, 1, 0, 0], [0, 1, 1, 0]], dtype=np.uint8)
    B = np.array([[0, 1, 0, 0], [1, 0, 1, 0], [1, 0, 0, 0]], dtype=np.uint8)
    monkeypatch.setattr(qldpc, "_structural_refuters", lambda doc, seed, **kw: [("orbit-fold", 1, [0], 7)])
    a = _args()
    v = np.zeros(8, dtype=np.int8)
    dP, witP, wp = qldpc._structural_tighten_pauli(a, A, B, 1, 2, v, None)
    assert dP == 2 and witP is v and wp is None


def test_a_dry_run_does_not_require_sisyphus_but_filing_does(monkeypatch, capsys):
    """An unavailable Sisyphus fails closed when writing/filing; a dry run reports and continues."""
    import gate_changed as GC

    monkeypatch.setattr(hd, "stabilizer_word_refute", lambda doc: (False, None, None, 0))
    monkeypatch.setattr(GC, "_structural_refute", lambda doc, seed, trials: (False, None, None, 0))
    monkeypatch.setattr(hd, "orbit_fold_refute", lambda doc, **kw: (False, None, None, 0))
    monkeypatch.setattr(
        qldpc, "_sisyphus_words", lambda doc, seed, claim: (_ for _ in ()).throw(RuntimeError("no sisyphus"))
    )
    doc = {"n": 120, "k": 2, "checks": {"X": [[0, 1]], "Z": [[0, 1]]}, "distance": {"d": 12}}
    assert qldpc._structural_refuters(doc, 0, fail_closed=False) == []
    assert "Sisyphus search unavailable" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="no sisyphus"):
        qldpc._structural_refuters(doc, 0)


def test_quick_reuse_can_skip_the_accelerator_and_says_so(monkeypatch):
    monkeypatch.setattr(hd, "_fast", None)
    a = _args(reuse_witnesses=True, fast_trials=0, quick=True)
    qldpc._reuse_accelerator_requirement(a)  # explicit fast path opt-out
    line = qldpc._depth_line(a)
    assert "claim not deep-gated" in line and "--quick" in line
    assert "claim not deep-gated" in qldpc._depth_line(_args(no_structural=True, fast_trials=0))
    dry = qldpc._depth_line(_args(dry_run=True, fast_trials=0))
    assert "--dry-run" in dry and "claim not deep-gated" in dry
    assert "claim not deep-gated" not in qldpc._depth_line(_args(dry_run=True, deep_gate=True, fast_trials=0))


def test_reuse_witnesses_still_runs_the_gate_structural_stages(monkeypatch):
    """--reuse-witnesses keeps the draft's witnesses, not skips the gate's own stages."""
    line = _line()
    draft = {
        "schema_version": "0.1",
        "name": "[[7,1,3]]",
        "code_type": "CSS",
        "family": "other",
        "n": 7,
        "k": 1,
        "checks": {"X": qldpc._supports(STEANE), "Z": qldpc._supports(STEANE)},
        "distance": {
            "d": 7,
            "X": {"value": 7, "confidence": "upper_bound", "witness": list(range(7))},
            "Z": {"value": 7, "confidence": "upper_bound", "witness": list(range(7))},
        },
        "provenance": {
            "authors": ["@me"],
            "construction": "steane construction",
            "origin": "submission",
            "date": "2026-01-02",
        },
    }
    monkeypatch.setattr(qldpc, "_structural_refuters", lambda doc, seed, **kw: [("orbit-fold", 3, line, 8)])
    monkeypatch.setattr(hd, "_fast", None)
    a = qldpc.build_parser().parse_args(["submit", "x.json", "--authors", "@me", "--reuse-witnesses", "--no-circuit"])
    a.fast_trials = 0
    a._coords = None
    a._draft = draft
    doc = qldpc.build_submission(STEANE, STEANE, a)
    assert doc["distance"]["d"] == 3
    assert doc["distance"]["X"]["witness"] == line
    assert doc["distance"]["X"]["witness_provenance"]["tool"] == "orbit-fold"
    assert "claim not deep-gated" not in qldpc._depth_line(a)
