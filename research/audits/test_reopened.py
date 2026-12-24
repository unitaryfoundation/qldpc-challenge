"""Tests for the reopened-region report (``reopened.py``)."""

import json
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import reopened as ro  # noqa: E402

_CLASS = {4: "weight-4", 6: "weight-6", 8: "weight-8"}


def row(n, k, d, w=6, loc="unrestricted", ct="CSS", **extra):
    base = {"n": n, "k": k, "d": d, "w": w, "code_type": ct, "weight_class": _CLASS[w], "locality_class": loc}
    return {**base, "slug": f"{n}-{k}-{d}", **extra}


def test_candidate_is_reopened_only_when_nothing_else_blocks_it():
    old, new = row(100, 10, 12), row(100, 10, 8)
    cand = row(110, 10, 10)
    assert [r[0] for r in ro.reopened([cand], [old], [new])] == [cand]
    assert ro.reopened([cand], [old], [new, row(105, 10, 10)]) == []


def test_candidate_never_blocked_is_not_reported():
    assert ro.reopened([row(90, 10, 10)], [row(100, 10, 12)], [row(100, 10, 8)]) == []


def test_cells_and_boards_are_respected():
    old, new = row(100, 10, 12, w=8), row(100, 10, 8, w=8)
    assert ro.reopened([row(110, 10, 10, w=6)], [old], [new]) == []
    assert ro.reopened([row(110, 10, 10, w=8, ct="stabilizer")], [old], [new]) == []


def test_a_tie_is_reported_as_a_tie():
    cand = row(110, 10, 10)
    ((_, _, ties),) = ro.reopened([cand], [row(100, 10, 12)], [row(110, 10, 10)])
    assert len(ties) == 1


def test_a_code_is_not_blocked_by_its_own_old_claim():
    old, new = row(100, 10, 12, checks="a"), row(100, 10, 8, checks="a")
    assert ro.reopened([new], [old], [new]) == []
    assert len(ro.reopened([new], [{**old, "checks": "b"}], [new])) == 1


def test_a_tied_candidate_is_not_listed_as_usable(capsys):
    cand = row(110, 10, 10, checks="c", path=os.path.join(ro.ROOT, "x.json"), gate="passed")
    old = row(100, 10, 12, checks="b")
    ro.show(ro.build([old], [row(110, 10, 10, checks="a")], [cand], 200), 5)
    assert "reopened: 0 distinct" in capsys.readouterr().out
    ro.show(ro.build([old], [row(120, 10, 10, checks="a")], [cand], 200), 5)
    assert "reopened: 1 distinct" in capsys.readouterr().out


def test_copy_of_a_board_code_is_labelled():
    cand = row(100, 10, 9, checks="a", path="x.json", gate="passed")
    report = ro.build([row(90, 10, 12, checks="b")], [row(100, 10, 8, checks="a")], [cand], 200)
    assert report["candidates"][0]["files"] == [{"path": "x.json", "gate": "on the board"}]


def test_loosened_drops_covered_and_repeated_rows():
    old = row(100, 10, 12)
    assert ro.loosened([old, dict(old)], [row(100, 10, 8)]) == [old]
    assert ro.loosened([old], [row(98, 10, 12)]) == []


def test_loosened_loses_nothing():
    """Dropping covered rows must not change which candidates are reopened."""
    rng = random.Random(0)

    def draw():
        loc = rng.choice(["local-2d-single", "local-2d-bilayer", "unrestricted"])
        return row(rng.randint(10, 16), rng.randint(1, 5), rng.randint(2, 7), rng.choice([4, 6, 8]), loc)

    hits = 0
    for _ in range(300):
        board, retired, cands = ([draw() for _ in range(m)] for m in (4, 5, 12))
        full = [r[0] for r in ro.reopened(cands, retired, board)]
        assert [r[0] for r in ro.reopened(cands, ro.loosened(retired, board), board)] == full
        hits += len(full)
    assert hits > 50


def test_open_points_match_brute_force():
    rng = random.Random(1)
    for _ in range(50):
        old = row(10, 6, 6)
        board = [row(rng.randint(5, 20), rng.randint(1, 8), rng.randint(2, 8)) for _ in range(5)]
        got = {d: p["count"] for d, p in ro.open_points(old, board, 20).items()}
        want = {}
        for d in range(1, 7):
            count = sum(not any(ro.covers(b, row(n, k, d)) for b in board) for n in range(10, 21) for k in range(1, 7))
            if count:
                want[d] = count
        assert got == want


def test_open_points_stop_at_the_size_cap():
    assert ro.open_points(row(690, 1, 41, w=8), [], 1000)[41]["n_max"] == 700
    assert ro.open_points(row(690, 1, 41, w=8), [], 1000)[40]["n_max"] == 1000


def test_candidate_files(tmp_path):
    code = {
        "n": 4,
        "k": 2,
        "code_type": "CSS",
        "checks": {"X": [[0, 1, 2, 3]], "Z": [[0, 1, 2, 3]]},
        "distance": {"d": 2},
    }
    (tmp_path / "rejected").mkdir()
    for name in ("a.json", "b.json", "rejected/c.json"):
        (tmp_path / name).write_text(json.dumps(code))
    (tmp_path / "b.verdict.json").write_text(json.dumps({"passed": True, "submittable": False}))
    (tmp_path / "log.json").write_text("[1]")
    rows, read = ro.load_candidates([str(tmp_path)], [row(4, 2, 3)])
    assert read == 2
    assert {r["slug"]: r["gate"] for r in rows} == {"a": "ungated", "b": "refused"}
    assert ro.load_candidates([str(tmp_path)], [row(5, 2, 3)]) == ([], 2)


def test_pair_argument():
    assert ro.parse_pair("144-12-12:10") == ("144-12-12", 10)
    with pytest.raises(ro.argparse.ArgumentTypeError):
        ro.parse_pair("144-12-12")
