"""Tests for research/family/reclassify.py (issue #7959)."""

import json
import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "family"))
sys.path.insert(0, os.path.join(os.path.dirname(_HERE), "verify"))

import check_authorship  # noqa: E402
import check_codes_format  # noqa: E402
import reclassify as R  # noqa: E402


def _doc(construction, family=None, notes=None, **extra):
    d = {
        "schema_version": "0.2",
        "name": "x",
        "code_type": "CSS",
        "n": 4,
        "k": 2,
        "checks": {"X": [[0, 1, 2, 3]], "Z": [[0, 1, 2, 3]]},
        "distance": {"d": 2},
        "provenance": {"authors": ["@a"], "construction": construction, "notes": notes},
    }
    if family is not None:
        d["family"] = family
    d.update(extra)
    return d


def test_an_existing_canonical_tag_is_kept():
    board = {"a": _doc("Two-block group-algebra code over C13 x S3", family="generalized-bicycle")}
    assert R.classify("a", board["a"], board) == ("generalized-bicycle", "keep")
    assert R.propose(board) == {}


@pytest.mark.parametrize(
    "construction, family",
    [
        ("Generalized bicycle", "generalized-bicycle"),
        ("Periodic bivariate-bicycle code on Z_31 x Z_9", "bivariate-bicycle"),
        ("Open-boundary planar bivariate-bicycle code of arXiv:2504.08887", "tile"),
        ("One-block cyclic stabilizer code: generator X^a Z^b and its 53 cyclic shifts", "cyclic-stabilizer"),
        ("multi-band dense-packed surface code, rows=2 m=9 pitch=2", "topological"),
        ("Two-block group-algebra code (Lin and Pryadko) on G = C35:C6(r=4) of order 210", "2bga-nonabelian"),
        ("2BGA (two-block group algebra) code on group ab(25,2) (|G|=50)", "generalized-bicycle"),
        ("2BGA coset code (kit coset.build_coset) on group mc(3,18,2)", "2bga-coset"),
        ("Coset lifted product (CLP) code of arXiv:2610.12782", "lifted-product"),
        ("arXiv:2406.19151 SM Table 2: Z_8xZ_9, A=[('x', 3), ('y', 7)]", "multivariate-bicycle"),
        ("Plain fold of a pair-partition CPM CSS code of arXiv:2609.30069 with J = 3", "pair-partition-cpm"),
        ("SAT search over 2D-local CSS codes on a 8x8 grid", "other"),
        ("contributed via qldpc submit", "other"),
        ("CSS quantum Hamming code (Steane construction) from the classical [15,11,3] Hamming code", "other"),
    ],
)
def test_untagged_entries_are_tagged_from_their_construction(construction, family):
    board = {"a": _doc(construction)}
    assert R.classify("a", board["a"], board)[0] == family


def test_an_untagged_entry_may_be_named_in_its_notes_but_a_tagged_one_is_not():
    notes = "Halved CPM pair-partition code of arXiv:2609.30069 (Definition 1) at (J,L)=(3,8)"
    board = {"a": _doc("search", notes=notes), "b": _doc("search", family="other", notes=notes)}
    assert R.classify("a", board["a"], board) == ("pair-partition-cpm", "pp-variant")
    assert R.classify("b", board["b"], board) == ("other", "no-signal")


def test_a_derived_code_inherits_along_the_chain_and_a_new_construction_does_not():
    board = {
        "72-12-6": _doc("Bivariate bicycle code, orders (6, 6)", family="bivariate-bicycle"),
        "71-12-5": _doc("priced calculus E-PEEL transform of codes/72-12-6.json"),
        "70-12-4": _doc("C-DELETE-CHECK a1 from 71-12-5.json", family="check-deletion"),
        "288-24-8": _doc("One amplification of [[72,12,6]] bivariate-bicycle base by flagged [[4,2,2]] amplifier"),
        "36-6-3": _doc("Genon code: quotient of the [[72,12,6]] bivariate-bicycle code by the ZX-duality D_{(0,1)}"),
        "60-10-3": _doc(
            "Check deletion from the board entry [[61,10,4]] (codes/61-10-4.json): row 1 removed",
            family="check-deletion",
        ),
    }
    assert R.classify("71-12-5", board["71-12-5"], board) == ("bivariate-bicycle", "inherit:72-12-6")
    assert R.classify("70-12-4", board["70-12-4"], board) == ("bivariate-bicycle", "inherit:71-12-5")
    assert R.classify("288-24-8", board["288-24-8"], board) == ("other", "new-construction")
    assert R.classify("36-6-3", board["36-6-3"], board) == ("other", "new-construction")
    assert R.classify("60-10-3", board["60-10-3"], board) == ("other", "lineage-unrecoverable")


def test_the_verifier_rule_wins_over_a_keyword():
    """Write the tag that passes CI.

    A coset lifted product named in the opening as a generalized-bicycle code
    matches the lifted-product keyword first, and the verifier's rule does not
    excuse `lifted-product` for a construction that names generalized bicycle,
    so the rule's family is written. A quadricycle names "generalized bicycle"
    too, and the vocabulary excuses `multivariate-bicycle` for it (issue
    #7959), so the keyword stands there.
    """
    board = {
        "a": _doc("Coset lifted product (CLP) code of arXiv:2610.12782, a generalized-bicycle code lifted 2x2"),
        "b": _doc("Quadricycle code (rank-4 generalized bicycle on the abelian torus G = Z_2 x Z_5)"),
    }
    assert R.classify("a", board["a"], board) == ("generalized-bicycle", "consistency:generalized-bicycle")
    assert R.classify("b", board["b"], board) == ("multivariate-bicycle", "keyword")


def test_a_lineage_loop_resolves_to_other():
    board = {"a": _doc("E-PEEL q=0 from b.json"), "b": _doc("E-PEEL q=1 from a.json")}
    assert R.classify("a", board["a"], board)[0] == "other"


def test_a_proposal_never_contradicts_the_verifier_rule():
    # "quotient of" makes the named family the operand, so `other` stands;
    # a plain mention in the opening would be a contradiction and is overridden.
    board = {"a": _doc("Genon code: quotient of a 6x6 bivariate-bicycle code by ZX-duality")}
    fam, _ = R.classify("a", board["a"], board)
    assert fam == "other"
    assert R.consistency._contradictions("a", dict(board["a"], family=fam)) == []


def _write(tmp_path, slug, text):
    p = tmp_path / "codes"
    p.mkdir(exist_ok=True)
    (p / f"{slug}.json").write_text(text, encoding="utf-8")
    return str(p)


def test_apply_changes_the_tag_and_nothing_else_in_each_file_form(tmp_path):
    canonical = _doc("Generalized bicycle")
    no_newline = _doc("One-block cyclic stabilizer code", family="other")
    indent2 = _doc("multi-band dense-packed surface code", family="local-2d-single")
    codes = _write(tmp_path, "4-2-2", json.dumps(canonical, indent=1) + "\n")
    _write(tmp_path, "4-2-2-b", json.dumps(no_newline, indent=1))
    _write(tmp_path, "4-2-2-c", json.dumps(indent2, indent=2) + "\n")
    board, bodies = R.load_board(codes)
    proposed = R.propose(board)
    assert {s: r["new"] for s, r in proposed.items()} == {
        "4-2-2": "generalized-bicycle",
        "4-2-2-b": "cyclic-stabilizer",
        "4-2-2-c": "topological",
    }
    written = R.apply(codes, board, bodies, proposed)
    assert sorted(written) == ["4-2-2", "4-2-2-b", "4-2-2-c"]
    for slug, old in (("4-2-2", canonical), ("4-2-2-b", no_newline), ("4-2-2-c", indent2)):
        text = (tmp_path / "codes" / f"{slug}.json").read_text(encoding="utf-8")
        new = json.loads(text)
        assert check_codes_format.check_text(text) is None
        ok, why = check_authorship.family_binding("@anyone", old, new)
        assert ok, why
        assert {k: v for k, v in new.items() if k != "family"} == {k: v for k, v in old.items() if k != "family"}
    # the file's own form is kept: trailing newline present or absent as before
    assert (tmp_path / "codes" / "4-2-2.json").read_text().endswith("\n")
    assert not (tmp_path / "codes" / "4-2-2-b.json").read_text().endswith("\n")
    # a new key lands right after provenance
    assert list(json.loads((tmp_path / "codes" / "4-2-2.json").read_text()))[-1] == "family"


def test_the_report_counts_transitions(tmp_path):
    codes = _write(tmp_path, "4-2-2", json.dumps(_doc("Generalized bicycle"), indent=1) + "\n")
    board, _ = R.load_board(codes)
    text = R.summary(board, R.propose(board))
    assert "1 of 1 entries change tag" in text and "| `None` | `generalized-bicycle` | 1 |" in text


def test_kit_family_inference_treats_a_quotient_operand_as_not_the_family():
    """The kit's infer_family once wrote the word boundary as a literal backslash-b."""
    sys.path.insert(0, os.path.join(_HERE, "kit"))
    import submit

    assert submit.infer_family("Bivariate bicycle code, orders (6, 6)") == "bivariate-bicycle"
    assert submit.infer_family("Genon code: quotient of the [[288,12,18]] bivariate-bicycle code by D") is None
