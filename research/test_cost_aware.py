#!/usr/bin/env python3
"""Tests for cost-aware sweep scheduling (step 4 of the whole-board sweep).

The three defects these cover, all measured before the fix:

1. a flat slice window re-offered the same expensive regions forever (37% of the
   archived ledger's regions were recorded 2-3x),
2. ``run_draw.py`` re-sorted the draw by slug, discarding its cheap-first order,
3. ``split_draw.py`` balanced shards by region count, which is constant per
   parent (one region per family), so an n=930 parent looked like an n=8 one.

Run under ``run_tests.py`` (it collects ``research/test_*.py``), so they are
enforced on every PR. The cost model is a pure function of ``n`` and the tests
pin its shape, not its exact numbers, so re-measuring the anchors cannot silently
break the scheduler's guarantee.
"""

import json
import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_CAMP = os.path.join(_HERE, "campaigns", "cc-unscreened-sampler")
sys.path.insert(0, _CAMP)

import cost  # noqa: E402
import split_draw  # noqa: E402

try:
    import run_draw  # noqa: E402
except SystemExit:  # calculus_bridge.require() stops without a code-calculus checkout
    run_draw = None
needs_calculus = pytest.mark.skipif(run_draw is None, reason="code-calculus not found")

# --- the cost model -----------------------------------------------------------


def test_region_cost_never_falls_below_the_cheapest_measured_anchor():
    # Cost is NOT monotone in n: measured anchors have n=336 below n=146
    # (10.1 vs 29.4 s/region), because a region's cost is dominated by the
    # parent's structure and family mix, not by n (see cost.py's module docstring
    # and MEASURED). What the interpolant must still guarantee is that no n is
    # estimated as cheaper than the cheapest anchor at or below it -- i.e. every
    # estimate is positive and at least the n=8 floor.
    ns = [8, 20, 50, 146, 336, 518, 930]
    costs = [cost.region_seconds(n) for n in ns]
    assert all(c >= cost.MEASURED[0][1] for c in costs), costs
    assert all(c > 0 for c in costs), costs


def test_region_cost_reproduces_the_measured_anchors():
    for n, seconds in cost.MEASURED:
        assert cost.region_seconds(n) == pytest.approx(seconds)


def test_region_cost_scales_with_the_trial_depth():
    assert cost.region_seconds(146, trials=4000) == 2 * cost.region_seconds(146, trials=2000)


def test_batch_window_is_never_shorter_than_the_floor():
    # The floor keeps a cheap slice from being driven to zero by the estimate.
    for n in (None, 8, 146):
        assert cost.batch_window(n, base=300) >= 300


def test_batch_window_covers_the_most_expensive_region_in_the_batch():
    # The guarantee that ends the re-offer loop: a window sized from the batch's
    # max n is at least the estimate for that region.
    for n in (146, 336, 518, 930):
        assert cost.batch_window(n) >= cost.region_seconds(n)


def test_batch_window_grows_with_n_and_respects_the_cap():
    assert cost.batch_window(930) > cost.batch_window(146)
    assert cost.batch_window(930, cap=100) == 100


def test_max_n_in_draw_reads_the_point_and_ignores_junk():
    doc = {"draw": [{"axes": [12, 1, 1, 1]}, {"axes": [930, 2, 2, 2]}, {"axes": []}, {"no_axes": True}]}
    assert cost.max_n_in_draw(doc) == 930
    assert cost.max_n_in_draw({"draw": []}) is None


def test_observed_seconds_come_from_the_ledger_and_win_over_the_estimate():
    doc = {"draw": [{"key": "E-GRAFT|p", "axes": [146, 18, 14, 8]}]}
    ledger = {"regions": {"E-GRAFT|p": {"seconds": 40.0}}}
    # A measured 40s beats the n=146 estimate, so the window is safety*40.
    assert cost.region_seconds_from_ledger(doc, ledger) == 40.0
    w = cost.observed_or_estimated_window(doc, ledger, base=0)
    assert w == pytest.approx(cost.SAFETY * 40.0)


def test_observed_window_ignores_a_region_not_in_this_draw():
    doc = {"draw": [{"key": "E-GRAFT|p", "axes": [8, 1, 1, 1]}]}
    ledger = {"regions": {"E-GRAFT|other": {"seconds": 999.0}}}
    assert cost.region_seconds_from_ledger(doc, ledger) is None


def test_window_falls_back_to_the_estimate_without_observed_seconds():
    doc = {"draw": [{"key": "E-GRAFT|p", "axes": [930, 1, 1, 1]}]}
    assert cost.region_seconds_from_ledger(doc, {}) is None
    w = cost.observed_or_estimated_window(doc, {}, base=0)
    assert w == pytest.approx(cost.batch_window(930))


# --- the runner preserves the draw's cheap-first order ------------------------


def _draw(*slug_n_fams):
    items = []
    for slug, n, fams in slug_n_fams:
        for f in fams:
            items.append({"parent": slug, "family": f, "axes": [n, 1, 1, 1]})
    return {"draw": items}


@needs_calculus
def test_drawn_by_parent_preserves_draw_order_not_slug_order():
    # The draw is cheap-first; a slug sort would put 'z-small' (n=8) after
    # 'a-big' (n=930). Insertion order must be the draw's own.
    doc = _draw(("z-small", 8, ["E-GRAFT"]), ("a-big", 930, ["E-GRAFT"]))
    assert list(run_draw.drawn_by_parent(doc)) == ["z-small", "a-big"]


@needs_calculus
def test_drawn_by_parent_merges_families_per_parent():
    doc = _draw(("p", 8, ["E-GRAFT", "E-PEEL"]), ("p", 8, ["E-GRAFT"]))
    got = run_draw.drawn_by_parent(doc)
    assert got["p"] == {"E-GRAFT", "E-PEEL"} and list(got) == ["p"]


# --- the shard split balances by cost, not region count -----------------------


def test_parent_cost_grows_with_n():
    small = split_draw._parent_cost([{"axes": [8, 1, 1, 1]}])
    big = split_draw._parent_cost([{"axes": [930, 1, 1, 1]}])
    assert big > small


def test_split_balances_estimated_cost_across_shards(tmp_path):
    # One giant parent (n=930, all 8 families) and six tiny ones. Region-count
    # balancing would put the giant anywhere (8 regions == 8 regions); cost
    # balancing must isolate it on its own shard and share the small parents.
    fams = ["C-ADD-CHECK", "C-DELETE-CHECK", "E-PEEL", "E-PUNCTURE", "E-EXTEND", "E-GRAFT", "E-SPLIT", "P-REBASE"]
    doc = _draw(("giant", 930, fams))
    for i in range(6):
        doc["draw"].extend(_draw(("small-%d" % i, 8, ["E-GRAFT"]))["draw"])
    path = tmp_path / "draw.json"
    path.write_text(json.dumps(doc))
    out = tmp_path / "out"
    split_draw.main(["--draw", str(path), "--out", str(out), "--parts", "3"])

    giant = split_draw._parent_cost([{"axes": [930, 1, 1, 1]}] * len(fams))
    small = split_draw._parent_cost([{"axes": [8, 1, 1, 1]}])
    parent_sets, loads, region_total = [], [], 0
    for i in range(3):
        shard = json.loads((out / ("draw-%d.json" % i)).read_text())["draw"]
        parent_sets.append({it["parent"] for it in shard})
        loads.append(split_draw._parent_cost(shard))
        region_total += len(shard)

    # Every region is placed exactly once.
    assert region_total == len(doc["draw"])
    # The giant sits alone (nothing else can share its cost burden), and the six
    # small parents are split across the other two shards.
    assert [p for p in parent_sets if "giant" in p] == [{"giant"}]
    assert max(loads) == pytest.approx(giant)
    assert sorted(len(p) for p in parent_sets) == [1, 3, 3]
    assert abs(loads[1] - loads[2]) <= small
