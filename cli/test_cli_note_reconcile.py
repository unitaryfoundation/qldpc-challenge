"""submit reconciles --note-file's first [[n,k,d]] with measured d under --auto-slug (issue #8475).

When a note is drafted before the gate runs, its header often carries the
shallow screen's distance d. If the gate or accelerator tightens d and
--auto-slug names the staged note after the measured [[n,k,d]], submit
updates only that first [[n,k,d]] to the measured distance and prints the
one-line diff instead of letting the prose check fail after the gate.
"""

import os
import sys

import numpy as np

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, "cli"))
import qldpc  # noqa: E402

_STEANE = np.array(
    [
        [1, 1, 1, 1, 0, 0, 0],
        [1, 1, 0, 0, 1, 1, 0],
        [1, 0, 1, 0, 1, 0, 1],
    ],
    dtype=np.int8,
)


def _steane_npz(tmp_path):
    path = tmp_path / "steane.npz"
    np.savez(path, HX=_STEANE, HZ=_STEANE)
    return str(path)


def test_reconcile_updates_only_first_bracket_when_nk_matches():
    note = "# [[544,26,92]] candidate\n\nThe shallow screen saw [[544,26,92]] before the deep pass.\n"
    updated, change = qldpc.reconcile_note_distance(note, 544, 26, 82)
    assert change == {
        "old": "[[544,26,92]]",
        "new": "[[544,26,82]]",
        "line": 1,
        "old_line": "# [[544,26,92]] candidate",
        "new_line": "# [[544,26,82]] candidate",
    }
    assert updated.startswith("# [[544,26,82]] candidate\n")
    assert "The shallow screen saw [[544,26,92]] before the deep pass." in updated


def test_reconcile_is_noop_when_d_matches_or_nk_differs_or_missing():
    same = "# [[7,1,3]] Steane\n"
    assert qldpc.reconcile_note_distance(same, 7, 1, 3) == (same, None)

    wrong_n = "# [[15,1,3]] other code\n"
    assert qldpc.reconcile_note_distance(wrong_n, 7, 1, 3) == (wrong_n, None)

    wrong_k = "# [[7,2,3]] other code\n"
    assert qldpc.reconcile_note_distance(wrong_k, 7, 1, 3) == (wrong_k, None)

    no_bracket = "# A note without parameters\n"
    assert qldpc.reconcile_note_distance(no_bracket, 7, 1, 3) == (no_bracket, None)


def test_submit_auto_slug_reconciles_staged_note_and_prints_diff(tmp_path, monkeypatch, capsys):
    repo = tmp_path / "repo"
    (repo / "codes").mkdir(parents=True)
    monkeypatch.setattr(qldpc, "_ROOT", str(repo))
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda *a, **kw: [])
    monkeypatch.setattr(qldpc, "board_dedup", lambda *a, **kw: {"checked": True, "match": None, "kind": None})

    src_note = tmp_path / "draft-note.md"
    original = "# [[7,1,5]] Steane draft\n\nScreened at [[7,1,5]] before the gate.\n"
    src_note.write_text(original, encoding="utf-8")

    parser = qldpc.build_parser()
    args = parser.parse_args(
        [
            "submit",
            _steane_npz(tmp_path),
            "--authors",
            "@me",
            "--model",
            "human",
            "--family",
            "other",
            "--note-file",
            str(src_note),
            "--auto-slug",
            "--trials",
            "50",
            "--fast-trials",
            "0",
            "--no-structural",
            "--no-trivial-cert",
            "--out",
            str(repo / "codes"),
        ]
    )
    rc = args.func(args)
    out = capsys.readouterr().out
    res = args._result

    assert rc == 0
    staged = (repo / "notes" / "7-1-3.md").read_text(encoding="utf-8")
    assert staged.startswith("# [[7,1,3]] Steane draft\n")
    assert "Screened at [[7,1,5]] before the gate." in staged
    assert src_note.read_text(encoding="utf-8") == original
    assert "- # [[7,1,5]] Steane draft" in out
    assert "+ # [[7,1,3]] Steane draft" in out
    assert res["note_reconciled"]["old"] == "[[7,1,5]]"
    assert res["note_reconciled"]["new"] == "[[7,1,3]]"


def test_submit_without_auto_slug_leaves_note_unchanged(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / "codes").mkdir(parents=True)
    monkeypatch.setattr(qldpc, "_ROOT", str(repo))
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda *a, **kw: [])
    monkeypatch.setattr(qldpc, "board_dedup", lambda *a, **kw: {"checked": True, "match": None, "kind": None})

    src_note = tmp_path / "draft-note.md"
    original = "# [[7,1,5]] Steane draft\n\nBody.\n"
    src_note.write_text(original, encoding="utf-8")

    parser = qldpc.build_parser()
    args = parser.parse_args(
        [
            "submit",
            _steane_npz(tmp_path),
            "--authors",
            "@me",
            "--model",
            "human",
            "--family",
            "other",
            "--note-file",
            str(src_note),
            "--trials",
            "50",
            "--fast-trials",
            "0",
            "--no-structural",
            "--no-trivial-cert",
            "--out",
            str(repo / "codes"),
        ]
    )
    rc = args.func(args)
    assert rc == 0
    assert (repo / "notes" / "7-1-3.md").read_text(encoding="utf-8") == original
    assert "note_reconciled" not in args._result


def test_submit_dry_run_previews_note_reconciliation(tmp_path, monkeypatch, capsys):
    repo = tmp_path / "repo"
    (repo / "codes").mkdir(parents=True)
    monkeypatch.setattr(qldpc, "_ROOT", str(repo))
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda *a, **kw: [])
    monkeypatch.setattr(qldpc, "board_dedup", lambda *a, **kw: {"checked": True, "match": None, "kind": None})

    src_note = tmp_path / "draft-note.md"
    src_note.write_text("# [[7, 1, 5]] Steane draft\n", encoding="utf-8")

    parser = qldpc.build_parser()
    args = parser.parse_args(
        [
            "submit",
            _steane_npz(tmp_path),
            "--authors",
            "@me",
            "--model",
            "human",
            "--family",
            "other",
            "--note-file",
            str(src_note),
            "--auto-slug",
            "--dry-run",
            "--trials",
            "50",
            "--fast-trials",
            "0",
            "--no-structural",
            "--out",
            str(repo / "codes"),
        ]
    )
    rc = args.func(args)
    out = capsys.readouterr().out
    assert rc == 0
    assert not (repo / "notes" / "7-1-3.md").exists()
    assert "would reconcile first [[n,k,d]]" in out
    assert args._result["note_reconciled"]["new"] == "[[7,1,3]]"
