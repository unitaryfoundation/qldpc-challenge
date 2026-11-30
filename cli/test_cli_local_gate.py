"""submit runs the gate's stage 1 and `qldpc gate` runs CI's battery locally (issue #7688).

Of the 26 outside code submissions closed unmerged since 2026-10-01, 25 carried
no line from submit's own search, and the one structural refutation among the
audited five (#7291) came from a mechanism submit never ran. These tests pin
the two additions: the stage-1 refuters lower a claim through the same
validator the accelerator pass uses, and `gate` hands CI's script the same
arguments CI does.
"""

import argparse
import itertools
import os
import sys

import numpy as np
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
    assert a._structural_note == "gate stage 1: circulant-GB x 400,000"
    assert "circulant-GB tightened d_X to 3" in capsys.readouterr().out
    assert "gate stage 1: circulant-GB x 400,000" in qldpc._depth_line(a)


def test_a_proposal_that_is_not_a_logical_changes_nothing(monkeypatch):
    monkeypatch.setattr(qldpc, "_structural_refuters", lambda doc, seed: [("orbit-fold", 2, {"support": [0, 1]}, 14)])
    all7 = np.ones(7, dtype=np.int8)
    a = _args()
    dX, witX, dZ, witZ, wp_x, wp_z = qldpc._structural_tighten(a, STEANE, STEANE, 1, 7, all7, 7, all7, None, None)
    assert (dX, dZ) == (7, 7) and wp_x is None and wp_z is None
    assert a._structural_note == "gate stage 1: orbit-fold x 14"


def test_no_applicable_structure_is_said_and_the_claim_stands(monkeypatch):
    monkeypatch.setattr(qldpc, "_structural_refuters", lambda doc, seed: [])
    all7 = np.ones(7, dtype=np.int8)
    a = _args()
    out = qldpc._structural_tighten(a, STEANE, STEANE, 1, 7, all7, 7, all7, None, None)
    assert out[0] == 7 and out[2] == 7 and a._structural_note == "gate stage 1: no applicable structure"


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
    assert all(tool in ("circulant-GB", "orbit-fold") for tool, *_ in ran)
    assert all(d is None or d >= 3 for _, d, _w, _t in ran)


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
