"""A claim that ties a peer on d is set beside that peer's search depth (issue #8400)."""

import validate_candidate as vc


def _doc(d, *depths):
    sides = {}
    for name, depth in zip(("X", "Z"), depths):
        sides[name] = {"value": d}
        if depth is not None:
            sides[name]["witness_provenance"] = {"survived_samples": depth}
    return {"distance": {"d": d, **sides}}


def test_depth_is_the_shallowest_side_at_the_distance():
    assert vc.search_depth(_doc(5, 100, 40)) == 40
    assert vc.search_depth(_doc(5, 100, None)) is None
    doc = _doc(5, 100, 40)
    doc["distance"]["Z"]["value"] = 7
    assert vc.search_depth(doc) == 100


def test_a_much_shallower_claim_is_flagged():
    out = vc.depth_comparison(_doc(23, 100_000, 100_000), [("p.json", _doc(23, 300_000_000, 300_000_000))])
    assert out["shallow_relative_to_peer"]
    assert "shallow relative to peer" in vc.depth_sentence(out)


def test_a_comparable_claim_is_reported_and_not_flagged():
    out = vc.depth_comparison(_doc(23, 100_000, 100_000), [("p.json", _doc(23, 1_000_000, 1_000_000))])
    assert not out["shallow_relative_to_peer"]
    assert "shallow" not in vc.depth_sentence(out)


def test_an_unrecorded_claim_depth_is_flagged_and_an_unrecorded_peer_is_left_out():
    assert vc.depth_comparison(_doc(9, None, None), [("p.json", _doc(9, 10, 10))])["shallow_relative_to_peer"]
    assert vc.depth_comparison(_doc(9, 10, 10), [("p.json", _doc(9, None, None))]) is None
