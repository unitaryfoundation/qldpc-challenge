"""Over-claim / true-claim runs of the circuit gate at the proposed budget.

(CIRCUIT_SECONDS=600, SISYPHUS_MAX_SECONDS=300), on committed backfill
circuits. Mirrors the production gate: _circuit_refute with in-process
constant patches, 1 python seed per run (the accelerator battery's shape).
Appends one JSON line per (entry, mode, seed) to results.jsonl.
"""

import json
import os
import sys
import time
import traceback

sys.path.insert(0, "/home/mathys/github/qldpc-challenge/verify")
import gate_changed as gc

# Proposed budget, in-process only (nothing on disk is patched).
gc.CIRCUIT_SECONDS = 600.0
gc.SISYPHUS_MAX_SECONDS = 300.0

ROOT = "/home/mathys/github/qldpc-challenge"
WORK = "/tmp/opencode/pr8102-split/campaign"
OUT = os.path.join(WORK, "results.jsonl")

ENTRIES = ["288-4-20", "277-44-7", "204-22-17", "209-57-7"]
RUNS = [("overclaim", 0), ("trueclaim", 0)]


def extract(slug):
    d = os.path.join(WORK, slug)
    os.makedirs(d, exist_ok=True)
    for side in ("memory_x", "memory_z"):
        p = os.path.join(d, side + ".stim")
        if not os.path.exists(p):
            blob = f"origin/backfill/circuit-{slug}:circuits/{slug}/{side}.stim"
            os.system(f"git -C {ROOT} show {blob} > {p}")
    p = os.path.join(d, "doc.json")
    if not os.path.exists(p):
        os.system(f"git -C {ROOT} show origin/backfill/circuit-{slug}:codes/{slug}.json > {p}")
    return d, json.load(open(p))


def run(slug, mode, seed):
    d, doc = extract(slug)
    if mode == "overclaim":
        for side in ("X", "Z"):
            doc["circuit"]["d_circ"][side]["value"] += 1
    t0 = time.time()
    rec = {
        "slug": slug,
        "mode": mode,
        "seed": seed,
        "claims": {s: doc["circuit"]["d_circ"][s]["value"] for s in ("X", "Z")},
        "budget": {"circuit_seconds": gc.CIRCUIT_SECONDS, "sisyphus_max": gc.SISYPHUS_MAX_SECONDS},
    }
    try:
        hits, notes = gc._circuit_refute(doc, d, seed)
        rec.update(outcome="ok", hits={k: [v[0], v[2]] for k, v in hits.items()}, notes=notes)
    except Exception as e:
        rec.update(outcome="raised", error=f"{type(e).__name__}: {e}", trace=traceback.format_exc(limit=3))
    rec["wall_seconds"] = round(time.time() - t0, 1)
    with open(OUT, "a") as f:
        f.write(json.dumps(rec) + "\n")
    print(json.dumps({k: rec.get(k) for k in ("slug", "mode", "seed", "outcome", "wall_seconds", "error")}), flush=True)


for slug in ENTRIES:
    for mode, seed in RUNS:
        run(slug, mode, seed)
print("CAMPAIGN DONE", flush=True)
