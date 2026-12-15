"""Tests of the one-step child ledger (campaigns/cc-onestep-ledger-2026-12/onestep).

Pure parts only (no stim, no board): the guards, the rebuild round trip, the ledger's keying and shards.
Moves are applied through a pinned code-calculus checkout (``$CODE_CALCULUS`` or a sibling of this repository);
without one the campaign's own rebuild stands in and the conformance test is skipped.
"""

import os
import sys

import pytest

_CAMP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "campaigns", "cc-onestep-ledger-2026-12")
sys.path.insert(0, _CAMP)

from onestep import calculus, moves  # noqa: E402
from onestep.gf2 import bits, drop, rank, support, wt  # noqa: E402
from onestep.ledger import Stage, key_of, shard_of  # noqa: E402


@pytest.fixture(autouse=True)
def moves_applied_by(monkeypatch):
    """Attach the pinned calculus when there is one; else fall back to the local rebuild (and say so)."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        calculus.attach(calculus.default_path(root))
        return True
    except calculus.CalculusError:
        monkeypatch.setattr(moves, "rebuild", moves.rebuild_local)
        return False


def steane():
    """[[7,1,3]]: both sectors use the Hamming checks."""
    H = [bits(s) for s in ([0, 1, 2, 4], [0, 1, 3, 5], [0, 2, 3, 6])]
    rec = dict(
        slug="steane",
        checks_sha256="x",
        n=7,
        k=1,
        d=3,
        w=4,
        family="topological",
        locality_class="unrestricted",
        checks=dict(X=[support(h) for h in H], Z=[support(h) for h in H]),
        distance={},
    )
    return moves.Parent.from_pool(rec)


def test_bit_helpers():
    assert support(bits([0, 3, 5])) == [0, 3, 5] and wt(bits([1, 2])) == 2
    assert drop(0b101101, 2) == 0b10101  # qubit 2 deleted, higher bits shift down
    assert rank([0b11, 0b01, 0b10]) == 2


def test_every_proposed_child_rebuilds_from_its_recipe_and_keeps_k():
    p = steane()
    kids = list(moves.propose(p, {"peel", "graft"}, 8))
    assert kids, "the Steane code has live graft children"
    for c in kids:
        X2, Z2, n2 = moves.rebuild(p, c.move, c.args)
        assert (tuple(X2), tuple(Z2), n2) == (c.X, c.Z, c.n)
        assert n2 - rank(X2) - rank(Z2) == p.k
        assert 1 <= c.w <= 8


def test_calculus_and_local_rebuild_agree_on_every_child(moves_applied_by):
    if not moves_applied_by:
        pytest.skip("no pinned code-calculus checkout")
    p = steane()
    kids = list(moves.propose(p, {"peel", "graft"}, 8))
    assert kids
    for c in kids:
        X1, Z1, n1 = moves.rebuild(p, c.move, c.args)
        X2, Z2, n2 = moves.rebuild_local(p, c.move, c.args)
        assert n1 == n2 and sorted(X1) == sorted(X2) and sorted(Z1) == sorted(Z2)


def test_wrong_pin_is_refused():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = calculus.default_path(root)
    if not os.path.isdir(os.path.join(path, "machine")):
        pytest.skip("no code-calculus checkout")
    with pytest.raises(calculus.CalculusError):
        calculus.attach(path, "0" * 40)


def test_weight_bound_drops_children_and_says_why():
    import collections

    stats = collections.Counter()
    assert not list(moves.propose(steane(), {"graft"}, 2, stats))
    assert any("dropped" in k for k in stats)


def test_ledger_dedups_by_key_last_wins_and_survives_a_torn_line(tmp_path):
    st = Stage(str(tmp_path), "s")
    a = dict(parent="p", move="graft", args=dict(sector="X", q=1, order=[0, 1]))
    st.append(dict(a, v=1))
    st.append(dict(a, v=2))
    st.append(dict(parent="p", done=True))
    with open(st.path(), "a") as fh:
        fh.write('{"parent": "p", "mov')  # a killed run's torn last line
    rows = st.read()
    assert rows[key_of("p", "graft", a["args"])]["v"] == 2 and "marker|p" in rows and len(rows) == 2


def test_shards_depend_on_the_key_only():
    keys = [key_of("p", "peel", dict(sector="X", q=i, order=None)) for i in range(200)]
    first = [shard_of(k, 4) for k in keys]
    assert first == [shard_of(k, 4) for k in reversed(keys[::-1])] and set(first) == {0, 1, 2, 3}


def test_a_child_can_be_a_parent_for_a_second_step():
    p = steane()
    c = next(iter(moves.propose(p, {"graft"}, 8)))
    q = moves.Parent.from_child(c, 2, "topological", "unrestricted", "y")
    assert (q.n, q.k) == (c.n, c.k) and q.slug.startswith("steane>graft")
    assert all(g.n == q.n - 1 for g in moves.propose(q, {"peel", "graft"}, 8))
