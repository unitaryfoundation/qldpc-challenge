"""Tests for the coverage ledger: folding, reproducibility, disjointness.

Run::

    uv run --extra research python test_coverage_ledger.py
"""

import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import pytest  # noqa: E402

try:
    import coverage_ledger as cl  # noqa: E402
except SystemExit as exc:  # calculus_bridge.require() stops without a code-calculus checkout
    pytest.skip(str(exc).splitlines()[0], allow_module_level=True)


def test_region_identity_distinguishes_slug():
    a = cl.region_key(["1-2-3", "abc"], "E-PEEL")
    b = cl.region_key(["1-2-4", "abc"], "E-PEEL")
    c = cl.region_key(["1-2-3", "def"], "E-PEEL")
    assert a != b, "different slugs must differ"
    # The digest is deliberately not part of the key: ``_parent_identity``
    # (16 hex, draw path) and ``_state_sha256`` (64 hex, corpus/runner) never
    # agree, and keying on either would make every region look unscreened.
    assert a == c, "same slug+family must be one region regardless of digest"


def test_draw_is_disjoint_across_digest_schemes():
    """A region screened under a 64-hex digest is not redrawn by a 16-hex draw."""
    ledger = {
        "format": cl.LEDGER_FORMAT,
        "version": cl.LEDGER_VERSION,
        "regions": {"deadbeef" * 8 + "|E-PEEL|1-2-3": {"family": "E-PEEL", "parent": "1-2-3"}},
        "nights": [],
    }
    parents = [(["1-2-3", "abc16hex"], {"axes": [3, 2, 2, 3]})]
    chosen, report = cl.draw(ledger, parents, families=["E-PEEL"], size=10, seed=0)
    assert chosen == [], chosen
    assert report["regions_free"] == 0, report


def test_fold_screen_rows_counts():
    rows = [
        {"parent": "10-4-2", "move": "delete", "pruned": True, "margin": -1},
        {"parent": "10-4-2", "move": "delete", "pruned": False, "margin": 2, "survivor": True},
        {"parent": "10-4-2", "move": "peel", "pruned": True, "margin": 0},
        {"parent": "11-4-2", "move": "unknown-move", "pruned": True},
        {"parent": None, "move": "delete"},
    ]
    regions = cl.region_from_screen_rows(rows)
    # one region for (10-4-2, C-DELETE-CHECK), one for (10-4-2, E-PEEL);
    # the unknown move and the parentless row are skipped.
    assert len(regions) == 2, regions
    keys = {r["family"] for r in regions.values()}
    assert keys == {"C-DELETE-CHECK", "E-PEEL"}, keys
    delete = next(r for r in regions.values() if r["family"] == "C-DELETE-CHECK")
    assert delete["children"] == 2, delete
    assert delete["verdicts"]["screened"] == 2
    assert delete["verdicts"]["pruned"] == 1
    assert delete["verdicts"]["survivor"] == 1
    assert delete["verdicts"]["margin_gt0"] == 1


def test_fold_accepts_short_name_and_family_id():
    """A row may carry either the short move name or the family id."""
    short = cl.region_from_screen_rows([{"parent": "5-2-2", "move": "delete", "pruned": True}])
    family = cl.region_from_screen_rows([{"parent": "5-2-2", "move": "C-DELETE-CHECK", "pruned": True}])
    assert len(short) == 1 and len(family) == 1
    assert next(iter(short.values()))["family"] == "C-DELETE-CHECK"
    assert next(iter(family.values()))["family"] == "C-DELETE-CHECK"
    # Both forms fold to the same key for the same parent.
    assert set(short) == set(family)


def test_tolerant_of_partial_line():
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "screen-0.jsonl")
        with open(path, "w") as fh:
            fh.write(json.dumps({"parent": "5-2-2", "move": "graft", "pruned": True}) + "\n")
            fh.write('{"parent": "5-2-2", "move": "graft"')  # truncated
        regions = cl.regions_from_screen_files([path])
        assert len(regions) == 1
        assert next(iter(regions.values()))["children"] == 1


def test_draw_reproducible_and_disjoint():
    parents = [([f"{n}-2-2", "d%d" % n], {"slug": f"{n}-2-2"}) for n in range(1, 21)]
    empty = {"format": cl.LEDGER_FORMAT, "version": cl.LEDGER_VERSION, "regions": {}, "nights": []}
    c1, _ = cl.draw(empty, parents, families=("E-PEEL", "E-GRAFT"), size=11, seed=7)
    c2, _ = cl.draw(empty, parents, families=("E-PEEL", "E-GRAFT"), size=11, seed=7)
    assert [x[0] for x in c1] == [x[0] for x in c2], "same seed, same draw"

    # Record the first draw, then a second: the two must not overlap.
    ledger = json.loads(json.dumps(empty))
    cl.record_night(
        ledger, "night-1", [{"key": k, "parent": ident[0], "identity": ident, "family": f} for k, ident, f, _ in c1]
    )
    c3, _ = cl.draw(ledger, parents, families=("E-PEEL", "E-GRAFT"), size=11, seed=8)
    first = {x[0] for x in c1}
    second = {x[0] for x in c3}
    assert not (first & second), "recorded regions must not be re-drawn"


def test_markers_record_zero_child_regions():
    """A marker for a region that enumerated no child still marks it screened."""
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "regions.jsonl")
        with open(path, "w") as fh:
            fh.write(json.dumps({"parent": "9-2-2", "family": "E-PEEL", "children": 0, "status": "run"}) + "\n")
            fh.write(json.dumps({"parent": "9-2-2", "family": "E-GRAFT", "children": 4, "status": "run"}) + "\n")
        regions = cl.regions_from_markers([path])
        assert len(regions) == 2, regions
        peel = next(r for r in regions.values() if r["family"] == "E-PEEL")
        assert peel["children"] == 0
        assert peel["verdicts"]["screened"] == 0


def test_partial_region_is_redrawn():
    """A parent killed mid-flight must stay drawable, not be skipped forever."""
    ledger = {
        "format": cl.LEDGER_FORMAT,
        "version": cl.LEDGER_VERSION,
        "regions": {"E-PEEL|1-2-3": {"parent": "1-2-3", "family": "E-PEEL", "status": "partial", "complete": False}},
        "nights": [],
    }
    parents = [(["1-2-3", "abc"], {"axes": [3, 2, 2, 3]})]
    chosen, report = cl.draw(ledger, parents, families=["E-PEEL"], size=10, seed=0)
    assert report["regions_free"] == 1, report
    assert len(chosen) == 1, chosen

    # Marking it complete removes it.
    ledger["regions"]["E-PEEL|1-2-3"]["complete"] = True
    chosen2, report2 = cl.draw(ledger, parents, families=["E-PEEL"], size=10, seed=0)
    assert report2["regions_free"] == 0, report2
    assert chosen2 == [], chosen2


def test_family_statuses_midflight():
    """Only the family still enumerating is `partial`; earlier ones are `run`."""
    import run_draw

    fams = ["C-ADD-CHECK", "C-DELETE-CHECK", "E-GRAFT", "E-PEEL"]
    # Stopped while E-GRAFT was enumerating: the two before it are done.
    got = dict(run_draw.family_statuses(fams, {"C-ADD-CHECK", "C-DELETE-CHECK", "E-GRAFT"}, partial=True))
    assert got == {"C-ADD-CHECK": "run", "C-DELETE-CHECK": "run", "E-GRAFT": "partial", "E-PEEL": "unrun"}, got
    # Not cut short: every family was walked to the end, so all are `run` --
    # including one that yielded no child (a genuinely empty region).
    got2 = dict(run_draw.family_statuses(fams, {"C-ADD-CHECK", "E-GRAFT"}, partial=False))
    assert set(got2.values()) == {"run"}, got2
    # Nothing started (parent failed before any child): all `unrun`.
    got3 = dict(run_draw.family_statuses(fams, set(), partial=True))
    assert set(got3.values()) == {"unrun"}, got3


def test_marker_partial_status_not_screened():
    """A `partial` marker does not mark the region screened; `run` does."""
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "regions.jsonl")
        with open(path, "w") as fh:
            fh.write(json.dumps({"parent": "9-2-2", "family": "E-PEEL", "children": 3, "status": "partial"}) + "\n")
            fh.write(json.dumps({"parent": "9-2-2", "family": "E-GRAFT", "children": 4, "status": "run"}) + "\n")
        regions = cl.regions_from_markers([path])
        peel = next(r for r in regions.values() if r["family"] == "E-PEEL")
        graft = next(r for r in regions.values() if r["family"] == "E-GRAFT")
        assert peel["complete"] is False, peel
        assert graft["complete"] is True, graft


def test_ledger_roundtrip_and_atomic_write():
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "ledger.json")
        doc = cl.load_ledger(path)
        assert doc["regions"] == {}
        cl.record_regions(
            doc,
            "test",
            {
                cl.region_key(["3-2-2", "h"], "E-PEEL"): {
                    "parent": "3-2-2",
                    "identity": ["3-2-2", "h"],
                    "family": "E-PEEL",
                    "cells": [],
                    "children": 5,
                    "verdicts": {"screened": 5},
                },
            },
        )
        cl.save_ledger(doc, path)
        back = cl.load_ledger(path)
        assert back["regions"] == doc["regions"]
        assert back["nights"] == doc["nights"]


def test_draw_easy_first_orders_by_blocklength():
    """The whole-board draw clears cheap regions before the n=1000 ones."""
    parents = [([f"{n}-2-2", "d%d" % n], {"slug": f"{n}-2-2", "axes": [n, 2, 2, 2]}) for n in (1000, 8, 500, 12, 200)]
    empty = {"format": cl.LEDGER_FORMAT, "version": cl.LEDGER_VERSION, "regions": {}, "nights": []}
    chosen, _ = cl.draw(empty, parents, families=("E-PEEL",), size=None, seed=0, easy_first=True)
    ns = [item[3]["axes"][0] for item in chosen]
    assert ns == sorted(ns), ns
    assert ns[0] == 8 and ns[-1] == 1000, ns
    # easy_first=False still returns every region, just unordered by cost.
    plain, _ = cl.draw(empty, parents, families=("E-PEEL",), size=None, seed=0, easy_first=False)
    assert {x[0] for x in plain} == {x[0] for x in chosen}


def test_board_limits_read_from_trusted_stack():
    """The whole-board bound and the weight cap come from verify, not a literal."""
    import run_draw

    board = os.path.join(HERE, "..", "..", "..", "codes")
    board = os.path.abspath(board)
    if not os.path.isdir(os.path.join(os.path.dirname(board), "verify")):
        return  # a stripped checkout; nothing to compare against
    assert run_draw.board_max_blocklength(board) == 1000
    assert run_draw.board_max_check_weight(board) == 32


def test_fast_slices_and_deep_depth_match_the_gate():
    """The screen's slice schedule and stage-2 depth are the gate's own."""
    import screen_child as sc

    verify = os.path.abspath(os.path.join(HERE, "..", "..", "..", "verify"))
    if not os.path.isdir(verify):
        return
    if verify not in sys.path:
        sys.path.insert(0, verify)
    import gate_changed

    for t in (2000, 50000, 145000):
        assert sc.fast_slices(t) == gate_changed.fast_slices(t), t
    for n in (8, 72, 200, 1000):
        assert sc.gate_deep_trials(n) == gate_changed._budget(n, deep=True)[0], n
    # The flat 50,000 this replaced was 3x too shallow at n=1000.
    assert sc.gate_deep_trials(1000) == 145000


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for test in tests:
        try:
            test()
            print("ok   %s" % test.__name__)
        except AssertionError as exc:
            failed += 1
            print("FAIL %s: %s" % (test.__name__, exc))
    print("\n%d/%d passed" % (len(tests) - failed, len(tests)))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
