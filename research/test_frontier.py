"""The board-advancing rule as a refusal (issue #5700).

``kit/frontier.py`` is one rule for two packaging paths, so what is pinned here
is the rule itself: the gate's cell filter, dominance with one strict axis and
no dominance on a tie, the refusal of an occupied point (issue #13536) with its
one circuit-frontier exception, and agreement with ``research/does_it_advance.py``, the other mirror of
the gate's novelty block.
"""

import json
import os
import random
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "kit"))
sys.path.insert(0, _HERE)

import does_it_advance  # noqa: E402
import frontier as F  # noqa: E402


def row(n, k, d, w, *, slug=None, lc="unrestricted", code_type="CSS"):
    return {
        "n": n,
        "k": k,
        "d": d,
        "w": w,
        "code_type": code_type,
        "weight_class": does_it_advance.weight_class(w),
        "locality_class": lc,
        "slug": slug or f"{n}-{k}-{d}",
    }


CAND = row(72, 12, 6, 6, slug="cand")


def test_an_entry_better_on_one_axis_and_no_worse_elsewhere_dominates():
    for better in (row(70, 12, 6, 6), row(72, 14, 6, 6), row(72, 12, 7, 6), row(72, 12, 6, 4)):
        assert F.dominators(CAND, [better]) == [F.describe(better)]


def test_a_tie_on_every_axis_is_not_dominance():
    twin = row(72, 12, 6, 6, slug="72-12-6-b")
    assert F.dominators(CAND, [twin]) == []
    assert F.blockers([], True) == []


def test_an_entry_worse_on_any_axis_does_not_dominate():
    for mixed in (row(60, 12, 5, 6), row(72, 16, 6, 8), row(80, 12, 8, 6)):
        assert F.dominators(CAND, [mixed]) == []


def test_only_a_cell_no_looser_than_the_candidates_is_a_rival():
    heavy = row(60, 20, 8, 10)  # weight-9plus beats it on n, k, d
    assert not F.in_cell(CAND, heavy) and F.dominators(CAND, [heavy]) == []
    planar = row(60, 20, 8, 6, lc="local-2d-single")  # a stricter cell is a rival
    assert F.dominators(CAND, [planar]) == [F.describe(planar)]
    local_cand = dict(CAND, locality_class="local-2d-single")
    free = row(60, 20, 8, 6)  # an unrestricted entry is not
    assert F.dominators(local_cand, [free]) == []


def test_the_stabilizer_board_and_the_css_board_do_not_mix():
    stab = row(60, 20, 8, 6, code_type="stabilizer")
    assert F.dominators(CAND, [stab]) == []
    assert F.dominators(dict(CAND, code_type="stabilizer"), [stab]) == [F.describe(stab)]


def test_a_row_without_a_weight_is_skipped_on_either_side():
    assert F.dominators(CAND, [dict(row(60, 20, 8, 6), w=None)]) == []
    assert F.dominators(dict(CAND, w=None), [row(60, 20, 8, 6)]) == []


def test_describe_matches_the_gates_wording_and_names_an_unslugged_row():
    assert F.describe(row(72, 6, 6, 6)) == "[[72,6,6]] w=6 72-6-6.json"
    assert F.describe({"n": 72, "k": 6, "d": 6, "w": 6, "name": "codes/72-6-6.json"}) == "[[72,6,6]] w=6 72-6-6.json"
    assert F.describe({"n": 9, "k": 1, "d": 3, "w": 4}) == "[[9,1,3]] w=4 9-1-3.json"


def test_blockers_name_the_dominators_and_the_rule():
    doms = ["[[72,12,7]] w=6 72-12-7.json"]
    (block,) = F.blockers(doms, False)
    assert block.startswith("not board-advancing: dominated in its track cell by [[72,12,7]] w=6 72-12-7.json")
    assert F.RULE in block and "non-frontier result" in block and "no opt-in" in block
    (block,) = F.blockers([], False)
    assert "board_advancing: false" in block


def test_a_dominated_code_is_never_cleared_and_a_missing_label_is_blocked():
    doms = ["[[72,12,7]] w=6 72-12-7.json"]
    assert F.blockers(doms, True) != []
    (block,) = F.blockers([], None)
    assert "never decided" in block and "re-run verify/validate_candidate.py" in block
    assert F.blockers([], True) == []


def test_within_batch_names_who_dominates_whom_and_keeps_ties():
    batch = [
        row(72, 12, 6, 6, slug="a"),
        row(72, 12, 7, 6, slug="b"),
        row(72, 12, 6, 6, slug="c"),
        row(90, 10, 6, 6, slug="d"),
        row(60, 20, 8, 10, slug="e"),
    ]
    out = F.within_batch(batch)
    # a and c tie and both lose to b; d loses to a, b, and c; e is in another cell
    assert set(out) == {0, 2, 3}
    assert out[0] == out[2] == ["[[72,12,7]] w=6 b.json"]
    assert out[3] == ["[[72,12,6]] w=6 a.json", "[[72,12,7]] w=6 b.json", "[[72,12,6]] w=6 c.json"]
    assert F.within_batch([]) == {} and F.within_batch([batch[0]]) == {}


def test_the_rule_agrees_with_does_it_advance_on_random_boards():
    """Two mirrors of the gate's novelty block must not disagree with each other."""
    rng = random.Random(5700)
    classes = list(does_it_advance.LOCAL_ORDER)
    for _ in range(300):
        board = []
        for i in range(rng.randint(0, 12)):
            n = rng.randint(10, 40)
            k = rng.randint(1, 10)
            w = rng.choice([4, 6, 8, 12])
            board.append(
                dict(
                    row(
                        n,
                        k,
                        rng.randint(1, 8),
                        w,
                        slug=f"e{i}",
                        lc=rng.choice(classes),
                        code_type=rng.choice(["CSS", "stabilizer"]),
                    ),
                    name=f"e{i}.json",
                )
            )
        cand = row(
            rng.randint(10, 40),
            rng.randint(1, 10),
            rng.randint(1, 8),
            rng.choice([4, 6, 8, 12]),
            lc=rng.choice(classes),
            code_type=rng.choice(["CSS", "stabilizer"]),
        )
        mirror = does_it_advance.novelty(
            board, cand["n"], cand["k"], cand["d"], cand["w"], code_type=cand["code_type"], lc=cand["locality_class"]
        )
        assert sorted(F.dominators(cand, board)) == sorted(mirror["dominated_by"])
        assert (not F.dominators(cand, board)) == mirror["board_advancing"]
        assert mirror == F.novelty(cand, board)


def test_novelty_names_the_axes_gained_and_keeps_the_two_d_only_questions_apart():
    board = [
        row(72, 12, 5, 6, slug="peer"),  # tied on n, k, w; beaten on d alone
        row(80, 12, 6, 6, slug="bigger"),  # beaten on n
        row(72, 12, 1, 6, slug="placeholder"),  # d = 1: beaten on d, not a peer
        row(60, 20, 8, 10, slug="heavy"),  # another cell
        row(72, 12, 6, 6, slug="twin"),  # a tie: neither beaten nor dominating
    ]
    nov = F.novelty(CAND, board)
    assert nov["board_advancing"] and nov["dominated_by"] == [] and nov["cell"] == ["weight-6", "unrestricted"]
    assert nov["advances_by"] == ["d", "n"]
    assert nov["d_only_peers"] == ["[[72,12,5]] w=6 peer.json"]
    assert not nov["d_only_gain"]  # the board also yielded on n, so the gain is not d-only
    assert dict((desc, gains) for desc, gains in nov["beaten"]) == {
        "[[72,12,5]] w=6 peer.json": ["d"],
        "[[80,12,6]] w=6 bigger.json": ["n"],
        "[[72,12,1]] w=6 placeholder.json": ["d"],
    }
    only_d = F.novelty(CAND, [row(72, 12, 5, 6, slug="peer")])
    assert only_d["d_only_gain"] and only_d["advances_by"] == ["d"]
    assert not F.novelty(CAND, [row(72, 12, 1, 6, slug="placeholder")])["d_only_gain"]


def test_novelty_of_a_dominated_candidate_still_lists_what_it_beats():
    nov = F.novelty(CAND, [row(72, 12, 7, 6, slug="better"), row(80, 12, 6, 6, slug="bigger")])
    assert not nov["board_advancing"] and nov["dominated_by"] == ["[[72,12,7]] w=6 better.json"]
    assert nov["advances_by"] == ["n"] and nov["beaten"] == [["[[80,12,6]] w=6 bigger.json", ["n"]]]
    assert F.novelty(dict(CAND, w=None), [row(80, 12, 6, 6)])["beaten"] == []


def test_an_occupied_point_is_refused_with_the_entry_named():
    twin = row(72, 12, 6, 6, slug="72-12-6-b")
    (msg,) = F.blockers(F.dominators(CAND, [twin]), True, F.ties(CAND, [twin]))
    assert "[[72,12,6]] w=6 72-12-6-b.json" in msg and "already held" in msg and "no opt-in" in msg


def test_a_tighter_locality_class_is_not_a_tie():
    free = row(72, 12, 6, 6, slug="72-12-6-b")
    planar = dict(CAND, locality_class="local-2d-single")
    assert F.ties(planar, [free]) == []
    assert F.ties(CAND, [dict(planar, slug="72-12-6-c")])  # the reverse is held


def test_the_circuit_exception_needs_every_blocking_entry_to_ship_circuits_and_lose():
    def held(d_circ, **kw):
        return dict(row(72, 12, 6, 6, slug="72-12-6-b"), d_circ=d_circ, **kw)

    assert F.circuit_exemption(CAND, [held(4)], 5)[0]
    assert not F.circuit_exemption(CAND, [held(5)], 5)[0]  # a circuit tie is a tie
    exempt, why = F.circuit_exemption(CAND, [held(None)], 5)
    assert not exempt and "contribute circuits to that entry" in why
    assert not F.circuit_exemption(CAND, [held(4)], None)[0]  # no circuits, no exception
    # one losing entry does not clear a second that ships none
    assert not F.circuit_exemption(CAND, [held(4), dict(held(None), slug="72-12-6-c")], 5)[0]
    # a dominating entry is beaten the same way, and the circuit frontier has no cells
    dominator = dict(row(70, 12, 7, 6), d_circ=4)
    assert F.circuit_exemption(CAND, [dominator], 5)[0]
    planar = dict(CAND, locality_class="local-2d-single")
    assert not F.circuit_exemption(planar, [held(5)], 5)[0]


def test_a_row_without_a_circuit_distance_is_read_from_its_file(tmp_path):
    doc = {"circuit": {"d_circ": {"X": {"value": 5}, "Z": {"value": 4}}}}
    (tmp_path / "72-12-6-b.json").write_text(json.dumps(doc), encoding="utf-8")
    twin = row(72, 12, 6, 6, slug="72-12-6-b")
    assert F.circuit_exemption(CAND, [twin], 5, str(tmp_path))[0]
    assert not F.circuit_exemption(CAND, [twin], 4, str(tmp_path))[0]
    assert not F.circuit_exemption(CAND, [dict(twin, slug="absent")], 5, str(tmp_path))[0]


@pytest.mark.fullboard
def test_side_by_side_reads_the_callers_board_and_the_circuit_exception_asks_every_piece():
    cand, piece = row(12, 8, 2, 6, slug="cand"), row(6, 4, 2, 6)
    pieces = F.side_by_side(cand, [piece])
    assert [p["slug"] for p in pieces] == ["6-4-2", "6-4-2"]
    assert "2 x 6-4-2.json" in F.blockers([], True, (), pieces)[0]
    assert F.side_by_side(cand, []) == ()  # an entry the caller's board lacks holds nothing
    assert F.side_by_side(row(12, 9, 2, 6), [piece]) == ()
    bare, circuits = dict(pieces[0], d_circ=None), dict(pieces[0], d_circ=1)
    assert not F.circuit_exemption(cand, [bare], 2, pieces=(bare, circuits))[0]
    assert F.circuit_exemption(cand, [circuits], 2, pieces=(circuits, circuits))[0]
    assert not F.circuit_exemption(cand, [circuits], 1, pieces=(circuits, circuits))[0]  # as good side by side


def test_the_packaging_tools_make_cis_geometric_exception(monkeypatch):
    piece = {**row(36, 6, 6, 6), "locality_class": "local-2d-bilayer", "proved": 6, "g": 1.0, "d_circ": None}
    entries = F.check_frontier.SmallEntries("nowhere", {f"codes/{piece['slug']}.json": ""})
    entries.rows = {piece["slug"]: piece}
    monkeypatch.setattr(F.check_frontier, "_names", lambda root, moved: [f"{piece['slug']}.json"])
    monkeypatch.setitem(F._SMALL, "nowhere", entries)
    cand = {**CAND, "locality_class": "local-2d-bilayer"}
    for extra, exempt in (
        ({}, False),
        ({"g": 2.0}, False),
        ({"g": 2.0, "proved": 6}, True),
        ({"g": 1.0, "proved": 6}, False),
    ):
        cand_row = {**cand, **extra}
        assert (F.side_by_side(cand_row, [piece], "nowhere") == ()) == exempt
        ci = F.check_frontier.refusals([{"slug": "c", "d_circ": None, **cand_row}], [piece], entries)[0]
        assert bool(ci) != exempt


@pytest.mark.fullboard
def test_ci_and_the_packaging_tools_name_the_same_pieces():
    board = does_it_advance.load_board()
    points = [(b["slug"], b["n"], b["d"]) for b in board]
    entries = F.check_frontier.SmallEntries(F._ROOT)
    rng = random.Random(3)
    for b in rng.sample([b for b in board if 20 < b["n"] < 200 and b["d"] >= 2], 12):
        cand = dict(b, slug="cand")
        rows = [entries._row(s) for s, n, d in points if n < cand["n"] and d >= cand["d"]]  # all of them, unlike ours
        ours = [p["slug"] for p in F.side_by_side(cand, board)]
        assert ours == [p["slug"] for p in F.check_frontier.side_by_side(cand, rows) or ()]
