"""The accelerated pass's wall cap depends on n (issue #7799).

Below FAST_LARGE_N the 8,000,000-trial target completes inside the 90-minute
cap on the runner, so the cap never binds; above it the cap always binds, the
depth is a time budget, and the pull-request gate bounds it at 30 minutes
while refute-weekly carries the depth once the entry lands.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gate_changed as G  # noqa: E402


def test_small_codes_keep_the_full_cap_and_large_codes_get_the_bounded_one():
    assert G.fast_seconds_for(72) == G.FAST_SECONDS == 90 * 60.0
    assert G.fast_seconds_for(G.FAST_LARGE_N - 1) == G.FAST_SECONDS
    assert G.fast_seconds_for(G.FAST_LARGE_N) == G.FAST_SECONDS_LARGE == 30 * 60.0
    assert G.fast_seconds_for(978) == G.FAST_SECONDS_LARGE
    assert G.FAST_SECONDS_LARGE < G.FAST_SECONDS


def test_the_cap_is_what_the_receipt_and_the_tag_report(monkeypatch):
    """The receipt's fast_seconds and the human tag read the same function the search is capped by."""
    src = open(G.__file__, encoding="utf-8").read()
    assert src.count("fast_seconds_for(doc") >= 3  # the search call, the tag, the receipt
    assert "max_seconds=FAST_SECONDS)" not in src
