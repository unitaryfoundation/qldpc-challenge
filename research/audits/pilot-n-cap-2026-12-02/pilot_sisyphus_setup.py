#!/usr/bin/env python3
"""Pilot: time the Sisyphus proposer's full wall clock on one pilot circuit.

Generates the entry's memory circuits at the pilot n, writes them to a
persistent directory, then runs sisyphus_propose.propose directly with a
generous --seconds and reports total_seconds (setup included), search_seconds,
and the lightest fault set found. Pilot only.

  uv run --extra research python research/pilot_sisyphus_setup.py 277-44-7 --seconds 300
"""

import argparse
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "verify"), os.path.join(ROOT, "research"), os.path.join(ROOT, "cli")]

import circuit_autogen as ca  # noqa: E402
import circuit_verify as cv  # noqa: E402
import sisyphus_propose as sp  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("slug")
    ap.add_argument("--seconds", type=float, default=300.0)
    ap.add_argument("--seed", type=int, default=1234)
    ap.add_argument("--keep", default=None, help="write the .stim files here instead of a temp dir")
    args = ap.parse_args()
    ca.MAX_CIRCUIT_N = 300
    cv.MAX_CIRCUIT_N = 300
    with open(os.path.join(ROOT, "codes", f"{args.slug}.json"), encoding="utf-8") as f:
        doc = json.load(f)
    d = doc["distance"]["d"]
    block, files, family = ca.generate(
        doc,
        coords=(doc.get("locality") or {}).get("coordinates"),
        rounds=d,
        seed=0,
        max_candidates=2,
        seconds=30.0,
        log=lambda msg: None,
    )
    trial = dict(doc)
    trial["circuit"] = block
    out = {"slug": args.slug, "n": doc["n"], "d": d, "family": family,
           "d_circ": {s: block["d_circ"][s]["value"] for s in ("X", "Z")}}
    if args.keep:
        os.makedirs(args.keep, exist_ok=True)
        workdir = args.keep
    else:
        workdir = tempfile.mkdtemp(prefix="pilot-sis-")
    for name, text in files.items():
        with open(os.path.join(workdir, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    report = cv.verify_circuit(trial, workdir)
    out["verify_ok"] = bool(report["ok"])
    for side in ("X", "Z"):
        path = os.path.join(workdir, f"memory_{side.lower()}.stim")
        claim = block["d_circ"][side]["value"]
        t0 = time.monotonic()
        rec = sp.propose(path, claim, args.seconds, args.seed)
        out[side] = {
            "claim": claim,
            "total_seconds": rec.get("total_seconds"),
            "search_seconds": rec.get("search_seconds"),
            "steps": rec.get("steps"),
            "lightest": rec.get("lightest"),
            "call_seconds": round(time.monotonic() - t0, 2),
        }
    print(json.dumps(out))
    if not args.keep:
        import shutil
        shutil.rmtree(workdir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
