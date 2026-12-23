"""The PR body does not report the entry `qldpc submit` has just written as a tie with itself (issue #13482)."""

import os

import qldpc


def _row(slug):
    return {
        "slug": slug,
        "n": 392,
        "k": 8,
        "d": 36,
        "w": 10,
        "code_type": "CSS",
        "eff": round(8 * 36 * 36 / 392, 3),
        "locality_class": "unrestricted",
        "weight_class": "weight-9plus",
    }


def _body(monkeypatch, board, out_dir, out):
    """Return the PR body of a candidate at `_row`'s point, written to ``out`` with ``--out out_dir``."""
    monkeypatch.setattr(qldpc, "_load_board_entries", lambda: board)
    monkeypatch.setattr(qldpc, "_board_codes_dir", lambda: "/board/codes")
    row = _row("candidate")
    doc = {
        "n": row["n"],
        "k": row["k"],
        "distance": {"d": row["d"], "X": {"confidence": "upper_bound"}, "Z": {"confidence": "upper_bound"}},
    }
    report = {
        "computed": {
            "max_check_weight": row["w"],
            "locality_class": row["locality_class"],
            "weight_class": row["weight_class"],
        }
    }

    class Args:
        family = "other"
        construction = ""

    Args.out = out_dir
    return qldpc.pr_body(doc, report, Args(), os.path.join(out_dir, out))


def test_the_entry_just_written_is_not_its_own_tie(monkeypatch):
    body = _body(monkeypatch, [_row("392-8-36")], "/board/codes", "392-8-36.json")
    assert "on the Pareto frontier" in body
    assert "Shares the point" not in body


def test_a_real_tie_is_still_named(monkeypatch):
    body = _body(monkeypatch, [_row("392-8-36"), _row("392-8-36-b")], "/board/codes", "392-8-36-b.json")
    assert "Shares the point [[392,8,36]] w=10 with `392-8-36.json`." in body


def test_an_entry_of_the_same_name_ties_a_candidate_written_elsewhere(monkeypatch):
    body = _body(monkeypatch, [_row("392-8-36")], "/scratch", "392-8-36.json")
    assert "with `392-8-36.json`." in body
