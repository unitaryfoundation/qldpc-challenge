"""Tests for the blocking-weighted audit queue (``blocking_rank.py``)."""

import math
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import blocking_rank as br  # noqa: E402
from test_reopened import row  # noqa: E402


def brute(board, i, n_max):
    """Volume row i alone covers per distance, by walking every point."""
    e = board[i]
    out = []
    for d in range(e["d"] + 1):
        total = 0.0
        for n in range(e["n"], n_max + 1):
            for k in range(1, e["k"] + 1):
                point = {**e, "n": n, "k": k, "d": d}
                if d and br.ro.qv.admissible(n, e["w"], d):
                    if not any(br.ro.covers(b, point) for j, b in enumerate(board) if j != i):
                        total += math.log2((n + 1) / n) * math.log2((k + 1) / k) * math.log2((d + 1) / d)
        out.append(total)
    return out


def test_blocked_matches_brute_force(monkeypatch):
    monkeypatch.setattr(br.ro.qv, "MAX_N", 24)
    monkeypatch.setattr(br.ro.qv, "BASE_MAX_N", 18)
    monkeypatch.setattr(br.ro.qv, "EXT_MAX_D", 4)
    rng = random.Random(0)
    for _ in range(40):
        board = [
            row(
                rng.randint(8, 18),
                rng.randint(1, 6),
                rng.randint(2, 6),
                rng.choice([4, 6, 8]),
                rng.choice(["local-2d-single", "local-2d-bilayer", "unrestricted"]),
                rng.choice(["CSS", "CSS", "stabilizer"]),
            )
            for _ in range(7)
        ]
        for i, by_d in enumerate(br.blocked(board)):
            want = brute(board, i, 24)
            assert len(by_d) == len(want)
            assert all(math.isclose(a, b, abs_tol=1e-9) for a, b in zip(by_d, want, strict=True))


def test_covered_and_tied_entries_block_nothing_alone():
    board = [row(100, 10, 12), row(110, 10, 10), row(200, 20, 9), row(200, 20, 9)]
    volumes = [v.sum() for v in br.blocked(board)]
    assert volumes[0] > 0
    assert volumes[1:] == [0, 0, 0]


def test_fallen_always_lowers_the_claim():
    assert [br.fallen(d) for d in (1, 5, 10, 50)] == [0, 4, 9, 45]
    assert all(br.fallen(d) < d for d in range(1, 200))


def test_rank_leaves_out_small_and_certified_codes():
    board = [row(50, 4, 6), row(200, 10, 20), row(300, 40, 20)]
    assert {r["slug"] for r in br.rank(board, exact={"200-10-20"})} == {"300-40-20"}


def test_a_higher_claim_on_the_same_region_ranks_first():
    low, high = br.rank([row(200, 10, 20)]), br.rank([row(200, 10, 30)])
    assert high[0]["score"] > low[0]["score"]
