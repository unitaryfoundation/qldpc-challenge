"""submit declares a derived code's parent and refuses what verify/check_derived.py would (issue #19522)."""

import argparse
import os

import numpy as np
import pytest
import qldpc
from commands import assemble, submit

# Steane [[7,1,3]], the code under test; codes/12-4-2.json, a [[12,4]] board entry, the parent named
_STEANE = np.array([[1, 1, 1, 1, 0, 0, 0], [1, 1, 0, 0, 1, 1, 0], [1, 0, 1, 0, 1, 0, 1]], dtype=np.int8)
PARENT = "codes/12-4-2.json"


def _args(**over):
    base = {"derived_from": "", "construction": "", "reuse_witnesses": False, "no_deep": False}
    return argparse.Namespace(**{**base, **over})


def test_the_flag_is_read_as_a_path_and_an_operation():
    for given in ("codes/12-4-2.json:halve", "12-4-2:halve", "codes/12-4-2:halve"):
        assert assemble.derived_from_from_args(_args(derived_from=given)) == {"entry": PARENT, "operation": "halve"}
    for bad in ("12-4-2", ":halve", "12-4-2:"):
        with pytest.raises(SystemExit, match="--derived-from"):
            assemble.derived_from_from_args(_args(derived_from=bad))


def test_a_drafts_declaration_is_kept_where_its_construction_is():
    draft = {"provenance": {"derived_from": {"entry": PARENT, "operation": "halve"}}}
    assert assemble.derived_from_from_args(_args(no_deep=True), draft)["entry"] == PARENT
    assert assemble.derived_from_from_args(_args(construction=f"halving of {PARENT}"), draft)["entry"] == PARENT
    assert assemble.derived_from_from_args(_args(construction="a new code"), draft) is None
    flag = _args(derived_from=f"{PARENT}:other", no_deep=True)
    assert assemble.derived_from_from_args(flag, draft)["operation"] == "other"  # the flag wins


def _doc(**prov):
    return {"n": 7, "k": 1, "provenance": {"construction": f"made from {PARENT}", **prov}}


def test_the_check_is_the_verify_jobs():
    res = {}
    assert submit._derived_check(_doc(), "7-1-3", res) == 1
    assert res["error"]["stage"] == "derived-from" and "--derived-from" in res["error"]["hint"]
    wrong = _doc(derived_from={"entry": PARENT, "operation": "halve"})  # [[12,4]] halves to [[6,2]]
    assert submit._derived_check(wrong, "7-1-3", {}) == 1
    assert submit._derived_check(_doc(derived_from={"entry": PARENT, "operation": "other"}), "7-1-3", {}) == 0
    assert submit._derived_check(_doc(), "7-1-3", {"is_revision": True}) == 0  # a revision is not judged


def test_submit_refuses_an_undeclared_parent_before_the_search(tmp_path, monkeypatch, capsys):
    code = tmp_path / "steane.npz"
    np.savez(code, HX=_STEANE, HZ=_STEANE)
    searched = []
    monkeypatch.setattr(qldpc, "build_submission", lambda *a, **kw: searched.append(1))
    argv = ["submit", str(code), "--authors", "@me", "--model", "human", "--fast-trials", "0", "--dry-run"]
    argv += ["--construction", f"Puncture of {PARENT}", "--out", str(tmp_path / "codes")]
    args = qldpc.build_parser().parse_args(argv)
    assert args.func(args) == 1
    assert not searched
    assert args._result["error"]["stage"] == "derived-from"
    assert "codes/12-4-2.json" in capsys.readouterr().out
    assert os.listdir(tmp_path) == ["steane.npz"]
