#!/usr/bin/env python3
"""Witness-recovery re-run of the deepverify calibration, keyed by document.

The first pass (2026-12-09) keyed records by (n, k, d) slug: two slugs hold
two distinct staged documents each, one document per slug was never checked,
and the witness supports the engine returned were reduced to side names and
dropped. This pass pairs every cc-v033-* verdict file with the candidate in
its own directory, dedupes by the document's checks hash, runs the
accelerated deep check once per distinct document, and persists the
validated witness supports in the record (the witness is the most expensive
data we produce; it is never discarded again).

The deep check is deterministic at the recorded seed, so the two w=29
both-side witnesses the first pass produced for the 254-2-* documents are
recovered exactly.
"""

import glob
import hashlib
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CHALLENGE = os.environ.get("QLDPC_CHALLENGE_DIR", os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
CALCULUS = os.environ.get("CODE_CALCULUS_PATH", "/home/mathys/github/code-calculus-dev")
sys.path[:0] = [CALCULUS, os.path.join(CHALLENGE, "research", "kit"), os.path.join(CHALLENGE, "verify")]

from coordination import save_lane  # noqa: E402
from machine.challenge_gate import challenge_deep_verifier  # noqa: E402
from machine.intervals import DistanceLedger  # noqa: E402
from machine.state import CodeState  # noqa: E402

SEED = 20261209
TRIALS = 2_100_000


def main():
    pairs = {}
    for vpath in sorted(glob.glob(os.path.join(CHALLENGE, "research", "candidates", "cc-v033-*", "*.verdict.json"))):
        cdir = os.path.dirname(vpath)
        cpath = os.path.join(cdir, os.path.basename(vpath)[: -len(".verdict.json")] + ".json")
        if not os.path.isfile(cpath):
            continue
        with open(vpath) as f:
            dv = json.load(f).get("deep_verify") or {}
        if not dv.get("corrected_d"):
            continue
        with open(cpath) as f:
            doc = json.load(f)
        h = hashlib.sha256(json.dumps(doc.get("checks"), sort_keys=True).encode()).hexdigest()[:12]
        claimed = doc.get("distance", {}).get("d")
        prev = pairs.get(h)
        # keep the smallest corrected_d among verdicts of the same document
        if prev is None or dv["corrected_d"] < prev["corrected_d"]:
            pairs[h] = {
                "doc": doc,
                "path": cpath,
                "dir": os.path.basename(cdir),
                "corrected_d": dv["corrected_d"],
                "claimed_d": claimed,
            }
    print("distinct cut documents:", len(pairs), flush=True)

    deep = challenge_deep_verifier(CHALLENGE, trials=TRIALS, seed=SEED, engine="accelerated", timeout=1800)
    print("engine ready:", deep.engine, deep.trials, flush=True)
    for h, rec in sorted(pairs.items()):
        slug = "%d-%d-%d" % (rec["doc"]["n"], rec["doc"]["k"], rec["claimed_d"])
        state = CodeState.from_challenge(rec["doc"])
        ledger = DistanceLedger.from_challenge(state, rec["doc"])
        t0 = time.time()
        report = deep(state, ledger, rec["claimed_d"])
        seconds = round(time.time() - t0, 1)
        out = {
            "checks_hash": h,
            "staged_dir": rec["dir"],
            "staged_path": os.path.relpath(rec["path"], CHALLENGE),
            "claimed_d": rec["claimed_d"],
            "corrected_d": rec["corrected_d"],
            "trials": TRIALS,
            "seed": SEED,
            "seconds": seconds,
            "engine": "accelerated",
            "accelerated_d": report.get("d") if report else None,
            "accelerated_verdict": report.get("verdict") if report else None,
            # the expensive data: every validated witness support the engine
            # returned, kept verbatim
            "witnesses": {side: list(sup) for side, sup in (report.get("witnesses") or {}).items()},
            "missed_known_witness": (
                None if report is None or report.get("d") is None else report["d"] > rec["corrected_d"]
            ),
        }
        print(
            json.dumps(
                {
                    k: out[k]
                    for k in (
                        "checks_hash",
                        "claimed_d",
                        "corrected_d",
                        "accelerated_d",
                        "seconds",
                        "missed_known_witness",
                    )
                }
            ),
            flush=True,
        )
        save_lane("%s-%s" % (slug, h[:6]), out, directory=HERE)


if __name__ == "__main__":
    main()
