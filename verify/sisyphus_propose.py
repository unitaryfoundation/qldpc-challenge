"""Sisyphus as a proposer for the refutation gate: circuit tier (RFC 0001 step 6) and code distance.

Usage:
    python verify/sisyphus_propose.py MEMORY.stim --below CLAIM --seconds S --seed N
    python verify/sisyphus_propose.py CODE.json --code-side X --below D --seconds S --seed N

The first form searches the detector error model of one memory circuit for
an undetected logical fault set lighter than CLAIM and prints one line,

    SISYPHUS_RESULT {"lightest": w, "witness": [...], ...}

where `witness` holds error-instruction indices of the flattened DEM in file
order, the same indexing circuit_tools.witness_errors reads. `lightest` is
null when the search found no fault set at all.

The second form searches one side of a CSS code document for a logical
lighter than D and prints the same line, with `witness` holding qubit
indices. An X-side logical lies in the kernel of the Z checks and outside
the row space of the X checks, as distance.X is defined.

This file decides nothing. It is run as a subprocess by
gate_changed._circuit_refute, which re-derives the DEM itself and accepts a
proposal only after circuit_tools.witness_errors confirms it, and by
gate_changed._sisyphus_code_refute, which accepts one only after
gate_changed._validated_logical confirms it on the submitted matrices: the
same layering the gf2_fast accelerator sits under. A wrong answer from here
costs a missed refutation and can never produce a false one.

Why a subprocess: Sisyphus (sisyphus-qec, pinned in pyproject.toml) is a
Numba program that starts its own worker processes. Keeping it out of the
gate's interpreter means a crash or a hang in it is a non-zero exit or a
killed process group, and the gate's wall-clock cap holds whatever the
search does.

The search is information-set decoding with learned column scores over
round-aligned detector windows; see https://github.com/varunmenon1310/sisyphus.
`--seconds` bounds the search only: building the matrices and loading the
compiled kernels happen before Sisyphus starts its timer. The seed fixes
the random stream but not the outcome, since the stop is wall-clock.
"""

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Steps are never the binding budget: the wall-clock limit is. Sisyphus
# counted about 5e4 steps per second on the largest board DEMs.
MAX_STEPS = 10**9
# Four matches the threads ris_dem uses and the CI runner's cores, and is
# what the sweep behind the gate's budget ran. Never fewer than two:
# Sisyphus 0.2.0 honoured a wall-clock limit only with a worker pool, and
# although 0.2.1 does with one process too, the limit is what bounds the
# gate, so it does not rest on which of the two is installed.
WORKERS = 4
MARKER = "SISYPHUS_RESULT "


def propose(stim_path, below, seconds, seed, workers=WORKERS):
    """Return the result record for one memory circuit; see the module docstring."""
    from importlib.metadata import version

    import circuit_tools as ct
    import stim
    from sisyphus_qec import dem_to_matrices, lift_columns, side_distance

    t0 = time.monotonic()
    dem = ct.derive_dem(stim.Circuit(open(stim_path).read()))
    rec = {
        "lightest": None,
        "witness": None,
        "below": int(below),
        "mechanisms": int(dem.num_errors),
        "detectors": int(dem.num_detectors),
        "seed": int(seed),
        "workers": int(workers),
        "version": version("sisyphus-qec"),
    }
    if dem.num_errors == 0 or dem.num_observables == 0 or below <= 1:
        rec.update(steps=0, search_seconds=0.0, total_seconds=round(time.monotonic() - t0, 3))
        return rec
    H, L, columns = dem_to_matrices(dem)
    res = side_distance(
        H,
        None,
        pair_rows=L,
        num_trials=MAX_STEPS,
        num_workers=max(2, int(workers)),
        time_limit=float(seconds),
        cutoff=int(below) - 1,
        seed=int(seed),
    )
    if res.distance > 0 and res.witness is not None:
        rec["lightest"] = int(res.distance)
        rec["witness"] = sorted(int(i) for i in lift_columns(res.witness, columns))
    rec.update(
        steps=int(res.shots),
        search_seconds=round(float(res.wall_time), 3),
        total_seconds=round(time.monotonic() - t0, 3),
    )
    return rec


def propose_code(doc_path, side, below, seconds, seed, workers=WORKERS):
    """Return the result record for one side of a CSS code document; see the module docstring.

    Nothing is searched, and `lightest` stays None, when nothing can be
    lighter than the claim (below <= 1) or when the other side has no
    checks: the search needs the matrix its words must be orthogonal to,
    and Sisyphus 0.2.1 raises on one without rows.
    """
    from importlib.metadata import version

    import heuristic_distance as H
    import numpy as np

    t0 = time.monotonic()
    doc = json.load(open(doc_path))
    n = int(doc["n"])
    HX, HZ = H._matrix(doc["checks"]["X"], n), H._matrix(doc["checks"]["Z"], n)
    ker, row = (HZ, HX) if side == "X" else (HX, HZ)
    rec = {
        "lightest": None,
        "witness": None,
        "below": int(below),
        "side": side,
        "n": n,
        "seed": int(seed),
        "workers": int(workers),
        "version": version("sisyphus-qec"),
    }
    if below <= 1 or ker.shape[0] == 0:
        rec.update(steps=0, search_seconds=0.0, total_seconds=round(time.monotonic() - t0, 3))
        return rec
    from sisyphus_qec import side_distance

    res = side_distance(
        ker.astype(np.uint8),
        row.astype(np.uint8),
        num_trials=MAX_STEPS,
        num_workers=max(2, int(workers)),
        time_limit=float(seconds),
        cutoff=int(below) - 1,
        seed=int(seed),
        collect_codewords=False,
    )
    if res.distance > 0 and res.witness is not None:
        rec["lightest"] = int(res.distance)
        rec["witness"] = sorted(int(q) for q in np.nonzero(res.witness)[0])
    rec.update(
        steps=int(res.shots),
        search_seconds=round(float(res.wall_time), 3),
        total_seconds=round(time.monotonic() - t0, 3),
    )
    return rec


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("path", help="a memory circuit (.stim), or with --code-side a code document (.json)")
    ap.add_argument("--code-side", choices=("X", "Z"), default=None, help="search this side of a CSS code document")
    ap.add_argument("--below", type=int, required=True, help="the claim; the search stops below it")
    ap.add_argument("--seconds", type=float, required=True, help="wall-clock limit of the search")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--workers", type=int, default=WORKERS)
    a = ap.parse_args(argv)
    if a.code_side:
        rec = propose_code(a.path, a.code_side, a.below, a.seconds, a.seed, a.workers)
    else:
        rec = propose(a.path, a.below, a.seconds, a.seed, a.workers)
    print(MARKER + json.dumps(rec), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
