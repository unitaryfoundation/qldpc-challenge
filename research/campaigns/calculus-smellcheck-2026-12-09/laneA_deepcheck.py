#!/usr/bin/env python3
"""Lane A smell check: the accelerated deep-check engine (code-calculus-dev #906).

Runs challenge_deep_verifier(engine="accelerated") on two board entries with
committed witness-backed distances and confirms:
  1. the engine probes and loads gf2_fast for the running interpreter,
  2. at modest trials it does not undercut a distance the board holds
     witnesses for (agreement check),
  3. the per-code wall time that decides the screening-economics campaign.

Agreement here is expected, not guaranteed: the accelerated pass is a
different search, so a cut below a witness-backed d on a small clean code
would itself be a finding (reported, not hidden).
"""

import json
import os
import sys
import time

CHALLENGE = os.environ.get("QLDPC_CHALLENGE_DIR", "/home/mathys/github/qldpc-challenge")
CALCULUS = os.environ.get("CODE_CALCULUS_PATH", "/home/mathys/github/code-calculus-dev")

sys.path[:0] = [CALCULUS, os.path.join(CHALLENGE, "research", "kit")]
from coordination import save_lane  # noqa: E402
from machine.challenge_gate import challenge_deep_verifier  # noqa: E402
from machine.intervals import DistanceLedger  # noqa: E402
from machine.state import CodeState  # noqa: E402

ENTRIES = ["252-6-28", "320-2-32"]
TRIALS = 60000
SEED = 20261209


def main():
    deep = challenge_deep_verifier(CHALLENGE, trials=TRIALS, seed=SEED, engine="accelerated", timeout=1200)
    print("engine ready:", deep.engine, "trials:", deep.trials)
    out = {}
    for slug in ENTRIES:
        path = os.path.join(CHALLENGE, "codes", slug + ".json")
        doc = json.load(open(path))
        state = CodeState.from_challenge(doc)
        ledger = DistanceLedger.from_challenge(state, doc)
        # the entry's claimed distance: the ledger's upper endpoint, which
        # `from_challenge` validates against the entry's stored witnesses
        claimed = ledger.full.upper
        t0 = time.time()
        report = deep(state, ledger, claimed)
        dt = time.time() - t0
        rec = {
            "slug": slug,
            "trials": TRIALS,
            "seed": SEED,
            "claimed_d": claimed,
            "seconds": round(dt, 1),
            "engine": "accelerated",
        }
        # the verifier signature takes (state, ledger, d) per the docstring
        if report is None:
            rec["result"] = "no-report"
        else:
            rec["result"] = {
                "d": report.get("d"),
                "verdict": report.get("verdict"),
                "witness_sides": sorted(report.get("witnesses", {})),
            }
        out[slug] = rec
        print(json.dumps(rec, default=str)[:600])
    save_lane("A", out, directory=os.path.dirname(os.path.abspath(__file__)))


if __name__ == "__main__":
    main()
