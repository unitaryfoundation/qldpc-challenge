#!/usr/bin/env python3
"""Run the accelerated deep check (code-calculus-dev #906) on the cut claims.

One experiment per candidate. For each candidate: load the staged document
(its witnesses are kept data; this reads them, it does not edit them), run
challenge_deep_verifier with engine="accelerated" at --trials (default
2,000,000, the budget #906 benchmarked), and compare the result against the
gate ladder's authoritative corrected_d recorded in the candidate's verdict
file. Writes one lane-<slug>.json per candidate via coordination.save_lane.

Agreement question, in order of importance:
  1. accelerated d must not exceed the verdicts corrected d (the engine must
     not miss a witness the ladder already found);
  2. it may find something lighter (then the corrected d was still too high);
  3. seconds per code decides the screening economics.
"""

import argparse
import glob
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
# the checkout this script lives in: research/campaigns/<id>/ is three levels down
CHALLENGE = os.environ.get("QLDPC_CHALLENGE_DIR", os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
CALCULUS = os.environ.get("CODE_CALCULUS_PATH", "/home/mathys/github/code-calculus-dev")
sys.path[:0] = [CALCULUS, os.path.join(CHALLENGE, "research", "kit"), os.path.join(CHALLENGE, "verify")]

from coordination import save_lane  # noqa: E402
from machine.challenge_gate import challenge_deep_verifier  # noqa: E402
from machine.intervals import DistanceLedger  # noqa: E402
from machine.state import CodeState  # noqa: E402

SLUGS = ["210-4-28", "252-6-30", "252-4-30", "254-2-33", "254-2-34", "320-4-32", "368-4-35", "368-4-33"]
SEED = 20261209


def corrected_d(slug):
    """Read the gate ladders authoritative lighter weight from the verdicts."""
    best = None
    for path in sorted(
        glob.glob(os.path.join(CHALLENGE, "research", "candidates", "cc-v033-*", slug + ".verdict.json"))
    ):
        with open(path) as f:
            dv = json.load(f).get("deep_verify") or {}
        if dv.get("corrected_d"):
            best = dv["corrected_d"] if best is None else min(best, dv["corrected_d"])
    return best


def candidate_path(slug):
    paths = sorted(glob.glob(os.path.join(CHALLENGE, "research", "candidates", "cc-v033-*", slug + ".json")))
    return paths[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=2_000_000)
    ap.add_argument("--slugs", nargs="*", default=SLUGS)
    args = ap.parse_args()

    deep = challenge_deep_verifier(CHALLENGE, trials=args.trials, seed=SEED, engine="accelerated", timeout=1800)
    print("engine ready:", deep.engine, "trials:", deep.trials, flush=True)

    for slug in args.slugs:
        path = candidate_path(slug)
        doc = json.load(open(path))
        claimed = doc.get("distance", {}).get("d")
        corrected = corrected_d(slug)
        state = CodeState.from_challenge(doc)
        ledger = DistanceLedger.from_challenge(state, doc)
        t0 = time.time()
        report = deep(state, ledger, claimed)
        seconds = round(time.time() - t0, 1)
        rec = {
            "slug": slug,
            "claimed_d": claimed,
            "corrected_d": corrected,
            "trials": args.trials,
            "seed": SEED,
            "seconds": seconds,
            "engine": "accelerated",
            "accelerated_d": report.get("d") if report else None,
            "accelerated_verdict": report.get("verdict") if report else None,
            "witness_sides": sorted(report.get("witnesses", {})) if report else [],
        }
        rec["agrees_with_correction"] = (
            None if rec["accelerated_d"] is None or corrected is None else rec["accelerated_d"] <= corrected
        )
        rec["missed_known_witness"] = (
            None if rec["accelerated_d"] is None or corrected is None else rec["accelerated_d"] > corrected
        )
        print(json.dumps(rec), flush=True)
        save_lane(slug, rec, directory=HERE)


if __name__ == "__main__":
    main()
