"""The two polynomial components in arXiv:2612.40289 must rebuild as GB codes.

Those are the only stabilizer supports the paper writes down. The
semi-hyperbolic tile codes around them are not in this test.
"""

from tile_gb_components import COMPONENTS, component_report


def test_twisted_torus_components_match_claimed_parameters():
    for label, p1, p2, f_terms, g_terms, claimed_n, claimed_k in COMPONENTS:
        got = component_report(p1, p2, f_terms, g_terms)
        assert got["css"], label
        assert got["n"] == claimed_n
        assert got["k"] == claimed_k
