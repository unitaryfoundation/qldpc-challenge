"""An exact certificate proves only d on a side it marks "exact": false (issue #8461)."""

import qldpc_verify as qv


def _case(d, x, z):
    doc = {"distance": {"d": d, "X": {"value": x}, "Z": {"value": z}}}
    cert = {"d": d, "d_exact": True, "sides": {"X": {"value": x, "exact": True}, "Z": {"value": z, "exact": False}}}
    sector = {key: {"upper": up, "lower": None, "exact": False} for key, up in (("d", d), ("X", x), ("Z", z))}
    return qv.apply_certificate(sector, doc, cert)


def test_a_distance_one_certificate_says_nothing_about_the_other_side():
    out = _case(1, 1, 3)
    assert (out["X"]["lower"], out["X"]["exact"]) == (1, True)
    assert (out["Z"]["lower"], out["Z"]["exact"]) == (None, False)


def test_the_unproved_side_is_bounded_below_by_the_distance():
    out = _case(2, 2, 4)
    assert (out["Z"]["lower"], out["Z"]["exact"]) == (2, False)
    assert (out["d"]["lower"], out["d"]["exact"]) == (2, True)


def test_a_side_whose_witness_is_the_distance_is_exact_either_way():
    out = _case(2, 2, 2)
    assert (out["Z"]["lower"], out["Z"]["exact"]) == (2, True)
