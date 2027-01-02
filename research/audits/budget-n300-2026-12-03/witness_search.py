"""Witness search for the 288-4-20 re-stage.

Run the gate's own _circuit_refute at the scaled budget on the committed
circuit, and persist the found witness indices per basis (unlike the audit
campaign, which kept weights only). One seed; appends one JSON line per run.
"""

import json
import os
import sys
import time

sys.path.insert(0, "/home/mathys/github/qldpc-challenge/verify")
import gate_changed as gc

gc.CIRCUIT_SECONDS = 600.0
gc.SISYPHUS_MAX_SECONDS = 300.0

ROOT = "/home/mathys/github/qldpc-challenge"
WORK = "/tmp/opencode/pr8102-split/witness"
OUT = os.path.join(WORK, "witness.json")
SLUG = "288-4-20"


def extract():
    d = os.path.join(WORK, SLUG)
    os.makedirs(d, exist_ok=True)
    for side in ("memory_x", "memory_z"):
        p = os.path.join(d, side + ".stim")
        if not os.path.exists(p):
            blob = f"origin/backfill/circuit-{SLUG}:circuits/{SLUG}/{side}.stim"
            os.system(f"git -C {ROOT} show {blob} > {p}")
    p = os.path.join(d, "doc.json")
    if not os.path.exists(p):
        os.system(f"git -C {ROOT} show origin/backfill/circuit-{SLUG}:codes/{SLUG}.json > {p}")
    return d, json.load(open(p))


d, doc = extract()
t0 = time.time()
rec = {"slug": SLUG, "seed": 0, "claims": {s: doc["circuit"]["d_circ"][s]["value"] for s in ("X", "Z")}}
try:
    hits, notes = gc._circuit_refute(doc, d, 0)
    rec["outcome"] = "ok"
    rec["hits"] = {side: {"found": h[0], "claimed": h[2], "witness": list(h[1])} for side, h in hits.items()}
    rec["notes"] = notes
except Exception as e:
    rec["outcome"] = "raised"
    rec["error"] = f"{type(e).__name__}: {e}"
rec["wall_seconds"] = round(time.time() - t0, 1)
with open(OUT, "a") as f:
    f.write(json.dumps(rec) + "\n")
print(json.dumps({k: rec.get(k) for k in ("slug", "outcome", "wall_seconds", "error")}), flush=True)
print("WITNESS DONE", flush=True)
