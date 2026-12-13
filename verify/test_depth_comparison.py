"""A claim that beats a peer on more than d alone is set beside that peer's search depth.

Issues #8400 (ties on d) and #8884 (points 1-3): the comparison also covers a
peer whose d the claim exceeds, reads every distance side rather than only
the sides at d, and says so when no peer records a depth at all.
"""

import validate_candidate as vc


def _doc(d, *depths, values=None):
    sides = {}
    for i, (name, depth) in enumerate(zip(("X", "Z"), depths)):
        sides[name] = {"value": (values or {}).get(name, d)}
        if depth is not None:
            sides[name]["witness_provenance"] = {"survived_samples": depth}
    return {"distance": {"d": d, **sides}}


def _pauli_doc(depth):
    side = {"value": 5}
    if depth is not None:
        side["witness_provenance"] = {"survived_samples": depth}
    return {"distance": {"d": 5, "P": side}}


def test_depth_is_the_shallowest_side_over_every_side():
    # the Z side's value is 7, above d = 5, but d rests on its search too
    assert vc.search_depth(_doc(5, 100, 40, values={"Z": 7})) == 40
    assert vc.search_depth(_doc(5, 100, 40)) == 40
    # a side that records no depth leaves the whole depth unrecorded
    assert vc.search_depth(_doc(5, 100, None, values={"Z": 7})) is None
    assert vc.search_depth(_doc(5, None, 40)) is None
    assert vc.search_depth(_pauli_doc(9)) == 9
    assert vc.search_depth(_pauli_doc(None)) is None
    assert vc.search_depth({"distance": {"d": 5}}) is None
    doc = _doc(5, 100, 40)
    doc["distance"]["Z"]["witness_provenance"]["survived_samples"] = True
    assert vc.search_depth(doc) is None


def test_depth_peer_rows_cover_ties_and_exceedances_but_not_d_only_gains():
    def entry(name, d, depth):
        return {"name": name, "d": d, "search_depth": depth}

    beaten = [
        (entry("tie.json", 6, 10), ["k"]),
        (entry("exceeds.json", 5, 20), ["d", "k"]),
        (entry("d-only.json", 5, 30), ["d"]),
        (entry("placeholder.json", 1, 40), ["d", "k"]),
        ({"slug": "slugged", "d": 6, "search_depth": 50}, ["n"]),
    ]
    assert vc.depth_peer_rows(beaten) == [
        ("tie", 10, 6),
        ("exceeds", 20, 5),
        ("slugged", 50, 6),
    ]


def test_a_much_shallower_claim_is_flagged():
    out = vc.depth_comparison(100_000, [("peer", 300_000_000, 23)])
    assert out["shallow_relative_to_peer"]
    assert "shallow relative to peer" in vc.depth_sentence(out)


def test_a_comparable_claim_is_reported_and_not_flagged():
    out = vc.depth_comparison(100_000, [("peer", 1_000_000, 23)])
    assert not out["shallow_relative_to_peer"]
    assert "shallow" not in vc.depth_sentence(out)
    assert "peer (d=23) 1,000,000" in vc.depth_sentence(out)


def test_an_unrecorded_claim_depth_is_flagged():
    out = vc.depth_comparison(None, [("peer", 10, 9)])
    assert out["shallow_relative_to_peer"]
    assert "has no recorded depth" in vc.depth_sentence(out)


def test_peers_without_a_depth_are_counted_and_named_as_nothing_compared():
    out = vc.depth_comparison(10, [("a", None, 9), ("b", None, 9)])
    assert out["peers"] == [] and out["peers_without_depth"] == 2
    assert not out["shallow_relative_to_peer"]
    sentence = vc.depth_sentence(out)
    assert "nothing was compared" in sentence and "shallow" not in sentence

    mixed = vc.depth_comparison(10, [("a", 5, 9), ("b", None, 9)])
    assert mixed["peers_without_depth"] == 1
    assert "1 peer(s) record no depth and are left out" in vc.depth_sentence(mixed)


def test_no_peers_is_no_comparison():
    assert vc.depth_comparison(10, []) is None
    assert vc.depth_comparison(None, []) is None
