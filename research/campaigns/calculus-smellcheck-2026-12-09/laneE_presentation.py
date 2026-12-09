#!/usr/bin/env python3
"""Lane E smell check (budget-qualified): search_presentations on the held finds.

The raw presentation_candidates generator is O(n^2) dense row-space
recomputations (minutes at n=252, recorded as a finding); the campaign API is
``search_presentations``, which takes a budget, scores (w, r) per candidate
under one layout, and reports a budget-qualified negative. Run at budget 60
per entry on the two held finds and the 392-8-33 parent.
"""

import json
import os
import sys
import time

CHALLENGE = "/home/mathys/github/qldpc-challenge"
CALCULUS = os.environ.get("CODE_CALCULUS_PATH", "/home/mathys/github/code-calculus-dev")
sys.path[:0] = [CALCULUS, os.path.join(CHALLENGE, "research", "kit"), os.path.join(CHALLENGE, "verify")]

from coordination import save_lane  # noqa: E402
from machine.intervals import DistanceLedger  # noqa: E402
from machine.presentation_search import search_presentations  # noqa: E402
from machine.state import CodeState  # noqa: E402

SLUGS = ["252-6-28", "252-2-27", "392-8-33"]
BUDGET = 60


def main():
    out = {}
    for slug in SLUGS:
        doc = json.load(open(os.path.join(CHALLENGE, "codes", slug + ".json")))
        state = CodeState.from_challenge(doc)
        ledger = DistanceLedger.from_challenge(state, doc)
        t0 = time.time()
        try:
            res = search_presentations(
                state, ledger, None, budget=BUDGET, include_column_cnot=True, include_row_mix=True
            )
        except Exception as e:
            res = {"status": "error", "error": repr(e)[:200]}
        dt = time.time() - t0
        # keep the report, drop the full candidate payloads (60 full
        # operation matrices serialized to 50 MB once already)
        dropped = len(res.pop("candidates", []) or [])
        res["seconds"] = round(dt, 1)
        res["candidates_dropped"] = dropped
        print(slug, json.dumps(res, default=str))
        out[slug] = res
    save_lane("E", out, directory=os.path.dirname(os.path.abspath(__file__)))


if __name__ == "__main__":
    main()
