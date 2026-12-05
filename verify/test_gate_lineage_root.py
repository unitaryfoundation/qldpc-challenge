"""Tests for the lineage rule's parent lookup in gate_changed.

The rule looks parents up under ``<code_root>/codes/``: a derived entry that named its parent
as ``codes/<slug>.json`` was told the parent was not on the board.
"""

import family_rules as FR
import gate_changed as G


def _doc(construction):
    return {"provenance": {"construction": construction}}


def test_parent_under_codes_directory_is_found(tmp_path):
    codes = tmp_path / "codes"
    codes.mkdir()
    (codes / "10-8-2.json").write_text("{}")
    root = str(tmp_path)
    assert G.board_has_entry(root, "10-8-2")
    assert not G.board_has_entry(root, "10-7-2")
    # A file at the checkout root is not a board entry.
    (tmp_path / "10-7-2.json").write_text("{}")
    assert not G.board_has_entry(root, "10-7-2")


def test_derived_entry_naming_a_board_parent_passes(tmp_path):
    codes = tmp_path / "codes"
    codes.mkdir()
    (codes / "10-8-2.json").write_text("{}")
    has = lambda s: G.board_has_entry(str(tmp_path), s)  # noqa: E731
    ok = _doc("code-calculus A-PUSHOUT of codes/10-8-2.json with itself")
    assert FR.lineage_problem(ok, has) is None
    missing = _doc("code-calculus A-PUSHOUT of codes/99-9-9.json with itself")
    assert FR.lineage_problem(missing, has)
