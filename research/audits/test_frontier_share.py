"""Tests for the per-code frontier contribution (``frontier_share.py``)."""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import frontier_share as fs  # noqa: E402
from test_reopened import row  # noqa: E402

BOARD = [row(100, 10, 12), row(150, 12, 12), row(160, 11, 11)]


def test_an_entry_and_the_same_code_as_a_candidate_add_the_same():
    for i, r in enumerate(BOARD):
        rest = BOARD[:i] + BOARD[i + 1 :]
        ((entry,), (cand,)) = fs.share([r], BOARD), fs.share([{**r, "candidate": True}], rest)
        assert entry["adds"] == pytest.approx(cand["adds"])
        assert entry["beats"] == cand["beats"]


def test_dominated_and_tied_codes_add_nothing():
    dominated, tied = fs.share([{**row(170, 10, 10), "candidate": True}, {**BOARD[1], "candidate": True}], BOARD)
    assert dominated["adds"] == tied["adds"] == 0
    assert dominated["blocked_by"] and tied["blocked_by"]


def test_an_undominated_code_adds_something_and_counts_what_it_beats():
    (r,) = fs.share([{**row(140, 12, 12), "candidate": True}], BOARD)
    assert r["adds"] > 0
    assert r["beats"] == 2
    assert not r["blocked_by"]


def test_beats_respects_the_cell():
    (r,) = fs.share([{**row(90, 20, 20, w=8), "candidate": True}], BOARD)
    assert r["beats"] == 0
