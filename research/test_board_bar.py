"""`board_bar.load_board` reads the check weight of both code types."""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import board_bar  # noqa: E402


def _entry(codes, name, code_type, checks):
    doc = {"name": name, "code_type": code_type, "n": 8, "k": 2, "distance": {"d": 3}, "checks": checks}
    (codes / f"{name}.json").write_text(json.dumps(doc))


def test_check_weight_of_css_and_stabilizer_entries(tmp_path):
    codes = tmp_path / "codes"
    codes.mkdir()
    _entry(codes, "css", "CSS", {"X": [[0, 1, 2, 3]], "Z": [[0, 1]]})
    # X on 0..3 and Z on 2..5: qubits 2 and 3 are Y and count once, so weight 6.
    _entry(codes, "stab", "stabilizer", {"S": [{"X": [0, 1, 2, 3], "Z": [2, 3, 4, 5]}, {"X": [6], "Z": [7]}]})
    board = board_bar.load_board(str(tmp_path))
    assert {row[5]: row[3] for row in board} == {"css": 4, "stab": 6}
    # A weight-6 entry competes at w=6 and not below it.
    assert board_bar.bar(board, 8, 2, 6, "stabilizer") == (4, ["stab"])
    assert board_bar.bar(board, 8, 2, 5, "stabilizer") == (1, [])
