"""`./qldpc submit --pr-title` (issue #8375)."""

import json
import os
import sys

import numpy as np
import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

import qldpc  # noqa: E402


def test_a_title_must_name_the_code_by_its_parameters():
    assert qldpc.pr_title_problem("Add [[50,34,3]]: C-DELETE-CHECK of 51-34-4 and 52-34-4") is None
    assert qldpc.pr_title_problem("Add [[ 50, 34, 3 ]] by a rule") is None
    assert "does not name the code" in qldpc.pr_title_problem("Add a code from the deletion rule")
    assert "empty" in qldpc.pr_title_problem("   ")


def test_the_bracket_follows_the_distance_the_run_files():
    """The search can lower d after the title was written; the rest of the title is kept."""
    title = "Add [[50,34,4]]: C-DELETE-CHECK of codes/51-34-4.json"
    assert qldpc.custom_pr_title(title, 50, 34, 3) == "Add [[50,34,3]]: C-DELETE-CHECK of codes/51-34-4.json"
    assert qldpc.custom_pr_title("  " + title + "  ", 50, 34, 4) == title


def test_submit_refuses_a_title_without_parameters_before_any_work(tmp_path, capsys):
    with pytest.raises(SystemExit) as e:
        qldpc.main(["submit", str(tmp_path / "missing.npz"), "--authors", "@me", "--pr-title", "a code"])
    assert e.value.code not in (0, None)


def test_the_flag_reaches_a_batch_candidate_through_its_manifest():
    assert "pr_title" in qldpc.MANIFEST_KEYS
    args = qldpc.build_parser().parse_args(["submit", "x.npz", "--authors", "@me", "--pr-title", "Add [[7,1,3]] x"])
    assert args.pr_title == "Add [[7,1,3]] x"


# The descriptor is not only the command-line flags (issue #8375). A staged
# candidate carries its construction and family in the document, and the body
# and entry already print them; the title must read them too, or a candidate
# filed without repeating --family/--construction lands as a bare
# ``Add [[n,k,d]]`` while everything else names what it is.


def test_the_descriptor_falls_back_to_the_documents_own_construction_and_family():
    import argparse

    blank = argparse.Namespace(construction="", family=None)
    staged = {"provenance": {"construction": "C-DELETE-CHECK a12 from codes/170-48-14.json (generalized-bicycle base)"}}
    assert qldpc._descriptor(blank, staged) == "C-DELETE-CHECK a12 from codes/170-48-14.json"
    placeholder = {"family": "tile", "provenance": {"construction": "contributed via qldpc submit"}}
    assert qldpc._descriptor(blank, placeholder) == "tile code"
    # the command-line flag still wins over the document
    assert qldpc._descriptor(argparse.Namespace(construction="", family="other"), {"family": "tile"}) == "other code"
    # nothing to name: the placeholder construction is not a descriptor, and no family
    assert qldpc._descriptor(blank, {"provenance": {"construction": "contributed via qldpc submit"}}) == ""
    assert qldpc._descriptor(blank) == ""


def test_a_bare_title_is_flagged_when_the_document_can_name_the_code():
    doc = {"family": "tile", "provenance": {"construction": "contributed via qldpc submit"}}
    problem = qldpc.title_descriptor_problem("Add [[200,8,13]]", doc)
    assert problem and "names the code only by its parameters" in problem and "tile" in problem
    assert qldpc.title_descriptor_problem("Add [[200,8,13]] tile code", doc) is None
    # no family and only the placeholder construction: nothing to append
    nothing = {"provenance": {"construction": "contributed via qldpc submit"}}
    assert qldpc.title_descriptor_problem("Add [[200,8,13]]", nothing) is None


_STEANE = np.array(
    [
        [1, 1, 1, 1, 0, 0, 0],
        [1, 1, 0, 0, 1, 1, 0],
        [1, 0, 1, 0, 1, 0, 1],
    ],
    dtype=np.int8,
)


def _steane_draft(tmp_path, construction, family=None, name="steane.json"):
    """Build a [[7,1,3]] draft that carries its own construction and family, as a staged candidate does."""
    sup = [[int(q) for q in np.where(r)[0]] for r in _STEANE]
    side = {"value": 3, "confidence": "upper_bound", "witness": [0, 1, 2]}
    doc = {
        "schema_version": "0.1",
        "name": "[[7,1,3]]",
        "code_type": "CSS",
        "n": 7,
        "k": 1,
        "checks": {"X": sup, "Z": sup},
        "distance": {"d": 3, "X": dict(side), "Z": dict(side)},
        "provenance": {
            "authors": ["@me"],
            "construction": construction,
            "origin": "submission",
            "date": "2026-12-08",
            "model": "human",
        },
    }
    if family is not None:
        doc["family"] = family
    path = tmp_path / name
    path.write_text(json.dumps(doc), encoding="utf-8")
    return str(path)


def _run_cli(argv):
    args = qldpc.build_parser().parse_args(argv)
    rc = args.func(args)
    return rc, getattr(args, "_result", {})


def _stub_board(monkeypatch):
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda *a, **kw: [])
    monkeypatch.setattr(qldpc, "board_dedup", lambda *a, **kw: {"checked": True, "match": None, "kind": None})


def test_a_draft_filed_without_flags_gets_a_title_naming_the_code(tmp_path, monkeypatch):
    """No --family/--construction/--pr-title: the title reads the draft's own."""
    draft = _steane_draft(tmp_path, "One-term neighbour of codes/72-12-6.json", family="bivariate-bicycle")
    _stub_board(monkeypatch)
    rc, res = _run_cli(
        [
            "submit",
            draft,
            "--authors",
            "@me",
            "--trials",
            "50",
            "--fast-trials",
            "0",
            "--no-structural",
            "--dry-run",
            "--json",
            "--out",
            str(tmp_path / "codes"),
        ]
    )
    assert rc == 0
    # the draft's construction is replaced by the CLI placeholder on a fresh
    # search, so the family is what names the code here
    assert res["title"] == "Add [[7,1,3]] bivariate-bicycle code"
    assert res["title"] != "Add [[7,1,3]]"


def test_a_bare_explicit_title_is_refused_when_the_document_names_the_code(tmp_path, monkeypatch, capsys):
    draft = _steane_draft(tmp_path, "One-term neighbour of codes/72-12-6.json", family="bivariate-bicycle")
    _stub_board(monkeypatch)
    rc, res = _run_cli(
        [
            "submit",
            draft,
            "--authors",
            "@me",
            "--trials",
            "50",
            "--fast-trials",
            "0",
            "--no-structural",
            "--dry-run",
            "--json",
            "--out",
            str(tmp_path / "codes"),
            "--pr-title",
            "Add [[7,1,3]]",
        ]
    )
    assert rc == 1
    assert res["error"]["stage"] == "pr-title"
    assert "bivariate-bicycle" in res["error"]["message"]
