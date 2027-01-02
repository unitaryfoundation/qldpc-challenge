"""submit reconciles an explicit --slug to the measured d (issue #7108).

A driver that computes --slug from a shallow screen can ask the run to write
codes/<n>-<k>-<d>.json while ``distance.d`` holds the smaller value a later gate
or accelerator pass imposed; ``verify/check_codes_format.py::slug_problem``
refuses exactly that file. submit now rewrites the slug's ``n-k-d`` prefix to
the measured distance, keeping any collision suffix, as it already does for the
PR title and the note's header.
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


def test_reconcile_rewrites_the_distance_and_keeps_a_suffix():
    assert qldpc.reconcile_slug("252-84-16", 252, 84, 15) == (
        "252-84-15",
        {"old": "252-84-16", "new": "252-84-15"},
    )
    assert qldpc.reconcile_slug("252-84-16-b", 252, 84, 15) == (
        "252-84-15-b",
        {"old": "252-84-16-b", "new": "252-84-15-b"},
    )


def test_reconcile_is_noop_when_d_matches_or_nk_differs_or_not_a_slug():
    assert qldpc.reconcile_slug("252-84-15", 252, 84, 15) == ("252-84-15", None)
    assert qldpc.reconcile_slug("352-84-16", 252, 84, 15) == ("352-84-16", None)
    assert qldpc.reconcile_slug("252-94-16", 252, 84, 15) == ("252-94-16", None)
    assert qldpc.reconcile_slug("steane", 7, 1, 3) == ("steane", None)


def test_submit_reconciles_a_stale_slug_before_writing(tmp_path, monkeypatch, capsys):
    repo = tmp_path / "repo"
    (repo / "codes").mkdir(parents=True)
    monkeypatch.setattr(qldpc, "_ROOT", str(repo))
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda *a, **kw: [])
    monkeypatch.setattr(qldpc, "board_dedup", lambda *a, **kw: {"checked": True, "match": None, "kind": None})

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
            "--slug",
            "7-1-5",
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
    assert (repo / "codes" / "7-1-3.json").exists()
    assert not (repo / "codes" / "7-1-5.json").exists()
    assert res["slug"] == "7-1-3"
    assert res["slug_reconciled"] == {"old": "7-1-5", "new": "7-1-3"}
    assert "reconciled 7-1-5 to the measured d=3" in out
