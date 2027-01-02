"""The 2612.37575 headline rows must rebuild on the cyclic quadcycle constructor.

The appendix polynomials are the only parity-check data in the paper. Matching
n, k, and check weight 12 is what shows the transcription uses the same
six-block complex as research/quadcycle4d.py. Distance is not claimed here.
"""

from uq_finite_instances import ROWS, row_report


def test_headline_rows_match_claimed_k_and_weight():
    for name, ell, a, b, c, d, claimed_k in ROWS:
        got = row_report(ell, a, b, c, d)
        assert got["css"], name
        assert got["n"] == 6 * ell
        assert got["k"] == claimed_k
        assert got["weight"] == 12
