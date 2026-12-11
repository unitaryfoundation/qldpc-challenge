"""research/audits/floor_audit.py (issue #10071)."""

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "audits"))

import floor_audit as F  # noqa: E402


def test_the_trivial_corner():
    assert F.exclusion(5, 4, 32) == "trivial_corner"  # n - k = 1: Singleton
    assert F.exclusion(7, 5, 32) == "trivial_corner"  # n - k = 2, n odd
    assert F.exclusion(8, 6, 7) == "trivial_corner"  # n - k = 2 needs weight n (only 1^n)
    assert F.exclusion(8, 6, 8) is None


def test_the_rescue_condition():
    assert F.exclusion(39, 36, 32) == "rescue"  # the issue's proven-impossible point
    assert F.exclusion(34, 31, 32) is None  # its one w = 32 corner passes
    assert F.exclusion(34, 31, 31) == "rescue"


def test_a_covered_point_is_not_open_and_corners_are_minimal():
    rows = [{"slug": "6-2-2", "n": 6, "k": 2, "d": 2, "w": 4}, {"slug": "6-3-1", "n": 6, "k": 3, "d": 1, "w": 2}]
    rec = F.audit(rows, max_n=8, max_w=8)
    assert rec["points"] == rec["covered"] + rec["excluded"] + rec["open"]
    corners = {tuple(c) for c in rec["corners"]}
    assert (6, 2, 4) not in corners  # covered by the d = 2 entry
    for n, k, w in corners:
        assert F.exclusion(n, k, w) is None
        assert not (n >= 6 and k <= 2 and w >= 4)  # nothing the entry covers


def test_the_issue_pin_reproduces():
    import subprocess

    ref = "273e34509"
    if subprocess.run(["git", "cat-file", "-e", ref], cwd=F.ROOT, capture_output=True, check=False).returncode:
        import pytest

        pytest.skip(f"{ref} is not in this clone")
    rec = F.audit(F.board_rows(ref))
    assert len(rec["corners"]) == 384
    assert [c for c in rec["corners"] if c[2] == 32] == [[34, 31, 32]]
    # 9,777 in the issue: it let n - k = 2 take w = n - 1 (the generic split a = b = 1), but the
    # only code there is 1^n of weight n, so the 15 points (n even, 4..32, k = n - 2, w = n - 1) close
    assert rec["open"] == 9762
    assert {w: v["first_n"] for w, v in rec["first_n_below_bound_by_weight"].items()} == {
        4: 6,
        6: 8,
        8: 10,
        12: 14,
        16: 18,
        24: 26,
        32: 34,
    }
