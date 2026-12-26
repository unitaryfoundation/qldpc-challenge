"""The certification queue holds upper-bound entries in the stated order, with the certifier's inputs.

Every CSS row carries the certifier's inputs, bands come from the documented
thresholds, the order is the rule in the file's header, and the next ten are
its head (issue #4027). How far the committed file lags today's board is
reported and never fatal: the weekly workflow regenerates it.
"""

import glob
import importlib.util
import json
import os

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))


def _script():
    spec = importlib.util.spec_from_file_location(
        "certification_queue_script", os.path.join(_HERE, "certification_queue.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _queue():
    with open(os.path.join(_HERE, "todo.json"), encoding="utf-8") as f:
        return json.load(f)


def test_bands_follow_the_documented_thresholds():
    Q = _script()
    assert Q.band_for("stabilizer", 10, 3, None, 0) == "P"
    assert Q.band_for("CSS", 100, 8, 12.0, 3) == "A"
    assert Q.band_for("CSS", 100, 8, 12.0, 2) == "B"  # too few peers for A, but under an hour
    assert Q.band_for("CSS", 390, 16, None, 0) == "B"  # the Perlmutter-closed region
    assert Q.band_for("CSS", 390, 17, None, 0) == "C"
    assert Q.band_for("CSS", 700, 24, None, 0) == "C"
    assert Q.band_for("CSS", 701, 10, None, 0) == "D"
    assert Q.band_for("CSS", 300, 25, None, 0) == "D"
    assert Q.peers_for(100, 10, [(90, 9, 5.0, "a"), (120, 12, 7.0, "b"), (200, 10, 1.0, "c")]) == (6.0, 2)


def test_the_order_puts_unbounded_and_trivially_bounded_entries_before_solver_bounded_ones():
    Q = _script()

    def rec(slug, source, n=100, median=None, record=False, band="B", d=8, code_type="CSS"):
        sides = "XZ" if code_type == "CSS" else "P"
        return {
            "slug": slug,
            "d": d,
            "sides": {s: {"value": d} for s in sides},
            "code_type": code_type,
            "record": record,
            "band": band,
            "bound_source": source,
            "peers": {"median_side_secs": median},
            "n": n,
        }

    rows = [
        rec("c", "solver", n=50),
        rec("b", "trivial", n=90),
        rec("a", "none", n=100),
        rec("r", "solver", record=True),
    ]
    assert [r["slug"] for r in sorted(rows, key=Q.queue_key)] == ["r", "b", "a", "c"]
    rows += [
        rec("small", "solver", n=900, band="D", d=4),
        rec("small-record", "none", record=True, d=2),
        rec("d1", "none", n=10, d=1),  # a placeholder: nothing to prove
        rec("d5", "none", n=10, d=5),
        rec("pauli", "none", n=10, band="P", d=3, code_type="stabilizer"),
    ]
    order = [r["slug"] for r in Q.order_queue(rows)]
    assert order == ["small-record", "pauli", "small", "r", "d1", "d5", "b", "a", "c"]


def _row(slug, code_type, d, n=100, record=False, sides=None):
    names = "XZ" if code_type == "CSS" else "P"
    return {
        "slug": slug,
        "code_type": code_type,
        "n": n,
        "d": d,
        "record": record,
        "band": "B" if code_type == "CSS" else "P",
        "bound_source": "none",
        "peers": {"median_side_secs": None},
        "sides": sides or {s: {"value": d} for s in names},
    }


def test_quick_entries_of_both_code_types_lead():
    Q = _script()
    rows = [
        _row("slow-css-record", "CSS", 5, n=10, record=True),
        _row("slow-pauli-record", "stabilizer", 9, n=10, record=True),
        _row("pauli-d8", "stabilizer", 8, n=30),
        _row("css-d4", "CSS", 4, n=40),
        _row("pauli-d3", "stabilizer", 3, n=50),
        _row("pauli-d1", "stabilizer", 1, n=5),
        # the sweep never opens it: a certificate at d would not be honored
        _row("uneven", "CSS", 3, n=5, sides={"X": {"value": 3}, "Z": {"value": 7}}),
    ]
    order = [r["slug"] for r in Q.order_queue(rows)]
    assert order[:3] == ["pauli-d8", "css-d4", "pauli-d3"]
    assert order[3:] == ["slow-css-record", "slow-pauli-record", "uneven", "pauli-d1"]


def test_a_quick_backlog_does_not_starve_the_slow_entries(monkeypatch):
    Q = _script()
    monkeypatch.setattr(Q, "QUICK_HEAD", 3)
    rows = [_row(f"css-{i}", "CSS", 3, n=10 + i) for i in range(4)]
    rows += [_row(f"pauli-{i}", "stabilizer", 6, n=10 + i) for i in range(4)]
    rows += [_row("slow", "CSS", 12, record=True)]
    order = [r["slug"] for r in Q.order_queue(rows)]
    assert order[:4] == ["css-0", "pauli-0", "css-1", "slow"]
    assert sorted(order) == sorted(r["slug"] for r in rows), "ordering neither adds nor drops an entry"


@pytest.mark.board
def test_the_committed_queue_is_the_upper_bound_set_in_order():
    Q = _script()
    q = _queue()
    assert q["issue"] == 4027 and q["rule"] and set(q["bands"]) == set("ABCDP")
    build = Q.load_site_build()
    honored = Q.honored_certs(build)
    board = {os.path.basename(p)[:-5] for p in glob.glob(os.path.join(_ROOT, "codes", "*.json"))}
    listed = [r["slug"] for r in q["entries"]]
    assert len(listed) == len(set(listed))
    # Membership against today's board is a staleness question, not a
    # correctness one: an entry or a certificate that lands between the weekly
    # regenerations makes the committed queue lag by that entry, and the
    # workflow catches up on Monday. Reported, never fatal (the lesson of
    # #2391 for the provenance table). A listed slug that is not on the board
    # at all is also staleness: an entry removed or relabeled since.
    want = board - set(honored)
    stale = sorted(set(listed) ^ want)
    if stale:
        print(f"queue is {len(stale)} entries behind the board: {' '.join(stale[:10])}")
    for r in q["entries"]:
        assert r["band"] in q["bands"]
        if r["code_type"] == "CSS":
            for side in r["sides"].values():
                assert side["generators"] == r["k"] and side["lp_vars"] > r["n"]
                assert side["lp_constraints"] >= 2
        else:
            assert r["band"] == "P" and "P" in r["sides"]
    # A file written under an earlier rule is stale like the rest, and the next
    # Monday run rewrites it.
    if q["rule"] == Q.RULE:
        assert [r["slug"] for r in Q.order_queue(q["entries"])] == listed, "the file is in the order its rule states"
    else:
        print("the queue was written under an earlier rule")
    assert all(r["bound_source"] in ("none", "trivial", "solver") for r in q["entries"])
    assert [r["position"] for r in q["entries"]] == list(range(1, len(listed) + 1))
    assert q["next_ten"] == listed[:10]
    c = q["counts"]
    assert c["upper_bound"] == len(listed)
    # The honored-certificate count is the same staleness question: a
    # certificate filed or removed since the queue was written (#4144 removed
    # an orphaned one) moves it by that certificate until Monday.
    if c["exact"] != len(honored):
        print(f"queue counted {c['exact']} honored certificates; the board has {len(honored)} today")
    assert sum(c["by_band"].values()) == len(listed)
    assert sum(c["by_bound_source"].values()) == len(listed)
