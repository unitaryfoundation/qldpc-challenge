"""research/audits/floor_audit.py (issue #10071)."""

import os
import subprocess
import sys

import pytest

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
    assert F.exclusion(34, 31, 31) == "rescue"


def test_the_projection_count():
    # n - k = 3 reduces to w >= n - 1 (the rank-3 rule from PR #10165)
    for n in range(5, 40):
        assert F.exclusion(n, n - 3, n - 2) in ("rescue", "projection")
        assert F.exclusion(n, n - 3, n - 1) is None
    assert F.exclusion(34, 31, 32) == "projection"  # the issue's one w = 32 corner
    assert F.exclusion(6, 3, 4) == "projection"  # the issue's unresolved [[6,3]] at w = 4
    assert F.exclusion(7, 3, 3) == "projection"  # an exhaustive negative from the issue thread


@pytest.mark.fullboard
def test_no_exclusion_removes_a_board_entry():
    for r in F.board_rows():
        if r["d"] >= 2 and 1 <= r["w"] <= F.MAX_W:
            assert F.exclusion(r["n"], r["k"], r["w"]) is None, r


def test_a_covered_point_is_not_open_and_corners_are_minimal():
    rows = [{"slug": "6-2-2", "n": 6, "k": 2, "d": 2, "w": 4}, {"slug": "6-3-1", "n": 6, "k": 3, "d": 1, "w": 2}]
    rec = F.audit(rows, max_n=8, max_w=8)
    assert rec["points"] == rec["covered"] + rec["excluded"] + rec["open"]
    for n, k, w in (tuple(c) for c in rec["corners"]):
        assert F.exclusion(n, k, w) is None
        assert not (n >= 6 and k <= 2 and w >= 4)  # nothing the d = 2 entry covers


def test_the_issue_pin():
    ref = "273e34509"
    if subprocess.run(["git", "cat-file", "-e", ref], cwd=F.ROOT, capture_output=True, check=False).returncode:
        pytest.skip(f"{ref} is not in this clone")
    rec = F.audit(F.board_rows(ref))
    # The issue counts 9,777 open points and 384 corners. It let n - k = 2 take w = n - 1 (the
    # generic split a = b = 1), but the only code there is 1^n of weight n, so 15 points close
    # (n even, 4..32, k = n - 2, w = n - 1). The projection count closes 1,264 more, among them
    # the issue's one w = 32 corner [[34,31]].
    assert rec["open"] == 8498
    assert rec["excluded_by_reason"] == {"trivial_corner": 3775, "rescue": 9018, "projection": 1264}
    assert len(rec["corners"]) == 383
    assert [c for c in rec["corners"] if c[2] == 32] == [[63, 59, 32], [64, 60, 32]]
    first = {w: v["first_n"] for w, v in rec["first_n_below_bound_by_weight"].items()}
    assert first == {4: 7, 6: 10, 8: 11, 12: 15, 16: 19, 24: 27, 32: 35}
