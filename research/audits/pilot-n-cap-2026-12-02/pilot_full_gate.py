#!/usr/bin/env python3
"""Pilot: regenerate one sampled entry and run the FULL circuit gate refutation.

RIS plus Sisyphus, at the gate's own budget, on a pilot-generated circuit at
201 <= n <= 300. Pilot only: MAX_CIRCUIT_N is monkeypatched in-process, nothing
under verify/ is edited, and this is not a submission or a gate verdict.

  uv run --extra research python research/pilot_full_gate.py 277-44-7
"""

import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "verify"), os.path.join(ROOT, "research"), os.path.join(ROOT, "cli")]

import circuit_autogen as ca  # noqa: E402
import circuit_verify as cv  # noqa: E402
import gate_changed as gc  # noqa: E402
import stim  # noqa: E402


def main(argv):
    slug = argv[0]
    seconds = float(argv[1]) if len(argv) > 1 else 30.0
    candidates = int(argv[2]) if len(argv) > 2 else 2
    ca.MAX_CIRCUIT_N = 300
    cv.MAX_CIRCUIT_N = 300
    path = os.path.join(ROOT, "codes", f"{slug}.json")
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    d = doc["distance"]["d"]
    coords = (doc.get("locality") or {}).get("coordinates")
    t0 = time.time()
    try:
        block, files, family = ca.generate(
            doc,
            coords=coords,
            rounds=d,
            seed=0,
            max_candidates=candidates,
            seconds=seconds,
            log=lambda msg: None,
        )
    except ca.CircuitUnavailable as e:
        print(json.dumps({"slug": slug, "status": "unavailable", "reason": str(e)}))
        return 0
    trial = dict(doc)
    trial["circuit"] = block
    with tempfile.TemporaryDirectory(prefix="pilot-fullgate-") as tmp:
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        report = cv.verify_circuit(trial, tmp)
        out = {
            "slug": slug,
            "n": doc["n"],
            "d": d,
            "family": family,
            "d_circ": {s: block["d_circ"][s]["value"] for s in ("X", "Z")},
            "verify_ok": bool(report["ok"]),
            "gen_seconds": round(time.time() - t0, 2),
        }
        t1 = time.time()
        hits, notes = gc._circuit_refute(trial, tmp, seed=1234)
        out["full_gate_seconds"] = round(time.time() - t1, 2)
        out["hits"] = {s: {"weight": w, "claimed": c} for s, (w, _, c) in hits.items()}
        out["notes"] = notes
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
