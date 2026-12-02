#!/usr/bin/env python3
"""Pilot: circuits for CSS entries with 201 <= n <= 300 that have no circuit tier.

Pilot only. It monkeypatches the in-process MAX_CIRCUIT_N to 300 so the
generator and fast-path verifier can run at the larger n; nothing under
verify/ is edited, and these results are not a gate verdict or a submission.

Usage:
  uv run --extra research python research/pilot_n_cap.py --limit 1 --seconds 5
"""

import argparse
import glob
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "verify"), os.path.join(ROOT, "research"), os.path.join(ROOT, "cli")]

import circuit_autogen as ca  # noqa: E402
import circuit_tools as CT  # noqa: E402
import circuit_verify as cv  # noqa: E402
import stim  # noqa: E402

PILOT_N = 300


def load_docs():
    docs = []
    for path in sorted(glob.glob(os.path.join(ROOT, "codes", "*.json"))):
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        doc["_slug"] = os.path.basename(path)[:-5]
        docs.append(doc)
    return docs


def d_of(doc):
    return (doc.get("distance") or {}).get("d")


def pilot_population(docs):
    out = []
    for doc in docs:
        if doc.get("circuit"):
            continue
        if doc.get("code_type") != "CSS":
            continue
        if not (201 <= doc["n"] <= 300):
            continue
        if (d_of(doc) or 0) < 2:
            continue
        out.append(doc)
    return out


def sample(pop, per_band=8):
    """Deterministic stratified sample: per n band, cover the d range."""
    bands = [(201, 225), (226, 250), (251, 275), (276, 300)]
    buckets = [(2, 3), (4, 6), (7, 10), (11, 16), (17, 10**9)]
    chosen = []
    for lo, hi in bands:
        band = [d for d in pop if lo <= d["n"] <= hi]
        take = []
        for blo, bhi in buckets:
            b = sorted(
                [d for d in band if blo <= d_of(d) <= bhi],
                key=lambda d: (d_of(d), d["n"], d["_slug"]),
            )
            if b and len(take) < per_band:
                # take the smallest-n / smallest-d point in each bucket
                take.append(b[0])
        # fill up to per_band with evenly spaced remaining entries
        rest = sorted(
            [d for d in band if d not in take],
            key=lambda d: (d_of(d), d["n"], d["_slug"]),
        )
        if rest and len(take) < per_band:
            step = max(1, len(rest) // (per_band - len(take)))
            take.extend(rest[::step][: per_band - len(take)])
        chosen.extend(take[:per_band])
    return chosen


def dem_stats(files, workdir):
    out = {}
    for side in ("X", "Z"):
        path = os.path.join(workdir, f"memory_{side.lower()}.stim")
        circ = stim.Circuit.from_file(path)
        dem = CT.derive_dem(circ)
        out[side] = {
            "mechanisms": dem.num_errors,
            "detectors": dem.num_detectors,
            "observables": dem.num_observables,
            "stim_bytes": os.path.getsize(path),
        }
    return out


def run_one(doc, *, seconds, candidates, gate=False, seed=0):
    rec = {
        "slug": doc["_slug"],
        "n": doc["n"],
        "k": doc["k"],
        "d": d_of(doc),
        "family": doc.get("family"),
        "has_coords": bool((doc.get("locality") or {}).get("coordinates")),
    }
    t0 = time.time()
    try:
        coords = (doc.get("locality") or {}).get("coordinates")
        block, files, family = ca.generate(
            doc,
            coords=coords,
            rounds=d_of(doc),
            seed=seed,
            max_candidates=candidates,
            seconds=seconds,
            log=lambda msg: None,
        )
        rec["generator_family"] = family
        rec["rounds"] = block["rounds"]
        rec["d_circ"] = {s: block["d_circ"][s]["value"] for s in ("X", "Z")}
        rec["d_circ_min"] = min(rec["d_circ"].values())
        rec["stim_version"] = block["stim_version"]
    except ca.CircuitUnavailable as e:
        rec.update(status="unavailable", reason=str(e), seconds=round(time.time() - t0, 2))
        return rec
    except Exception as e:  # noqa: BLE001 - a pilot records the failure, not a verdict
        rec.update(status="error", reason=f"{type(e).__name__}: {e}", seconds=round(time.time() - t0, 2))
        return rec

    with tempfile.TemporaryDirectory(prefix="pilot-ncap-") as tmp:
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        rec["dem"] = dem_stats(files, tmp)
        trial = dict(doc)
        trial["circuit"] = block
        t1 = time.time()
        report = cv.verify_circuit(trial, tmp)
        rec["verify_seconds"] = round(time.time() - t1, 2)
        rec["verify_ok"] = bool(report["ok"])
        rec["verify_failed"] = [c["check"] for c in report["checks"] if not c["ok"]]
        if gate:
            import gate_changed as gc

            t2 = time.time()
            try:
                hits, notes = gc._circuit_refute(trial, tmp, seed + 1234, sisyphus_seconds=0)
                rec["gate_ris_seconds"] = round(time.time() - t2, 2)
                rec["gate_hits"] = {s: {"weight": w, "claimed": c} for s, (w, _, c) in hits.items()}
                rec["gate_notes"] = notes
            except Exception as e:  # noqa: BLE001
                rec["gate_ris_seconds"] = round(time.time() - t2, 2)
                rec["gate_error"] = f"{type(e).__name__}: {e}"
    rec["seconds"] = round(time.time() - t0, 2)
    rec["status"] = "verified" if rec.get("verify_ok") else "verify_failed"
    return rec


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="limit the sample size")
    ap.add_argument("--start", type=int, default=1, help="1-based sample index to start at")
    ap.add_argument("--slugs", default="", help="comma-separated slugs to run instead of the sample")
    ap.add_argument("--append", action="store_true", help="append to --out instead of truncating")
    ap.add_argument("--per-band", type=int, default=8)
    ap.add_argument("--seconds", type=float, default=30.0)
    ap.add_argument("--candidates", type=int, default=2)
    ap.add_argument("--gate-limit", type=int, default=0, help="run the gate RIS on the first N verified entries")
    ap.add_argument("--out", default=os.path.join(ROOT, "pilot-n-cap", "results.jsonl"))
    ap.add_argument("--list", action="store_true", help="print the sample and exit")
    args = ap.parse_args(argv)

    ca.MAX_CIRCUIT_N = PILOT_N
    cv.MAX_CIRCUIT_N = PILOT_N

    docs = load_docs()
    pop = pilot_population(docs)
    picked = sample(pop, args.per_band)
    if args.slugs:
        wanted = [s.strip() for s in args.slugs.split(",") if s.strip()]
        by_slug = {d["_slug"]: d for d in pop}
        missing = [s for s in wanted if s not in by_slug]
        if missing:
            raise SystemExit(f"not in the pilot population: {missing}")
        picked = [by_slug[s] for s in wanted]
    elif args.start > 1:
        picked = picked[args.start - 1 :]
    if args.limit:
        picked = picked[: args.limit]
    print(f"population {len(pop)}, sample {len(picked)} (start {args.start})", flush=True)
    if args.list:
        for d in picked:
            print(d["_slug"], d["n"], d["k"], d_of(d), d.get("family"))
        return 0

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    counts = {"verified": 0, "verify_failed": 0, "unavailable": 0, "error": 0}
    gate_done = 0
    with open(args.out, "a" if args.append else "w", encoding="utf-8") as out:
        for i, doc in enumerate(picked, 1):
            gate = args.gate_limit and gate_done < args.gate_limit
            print(f"[{i}/{len(picked)}] {doc['_slug']} n={doc['n']} d={d_of(doc)}", flush=True)
            rec = run_one(doc, seconds=args.seconds, candidates=args.candidates, gate=gate)
            counts[rec["status"]] = counts.get(rec["status"], 0) + 1
            if gate and rec.get("status") == "verified":
                gate_done += 1
            out.write(json.dumps(rec) + "\n")
            out.flush()
            print(
                f"    {rec['status']}"
                + (f" family={rec.get('generator_family')}" if rec.get("generator_family") else "")
                + (f" d_circ={rec.get('d_circ')}" if rec.get("d_circ") else "")
                + (f" reason={rec.get('reason')}" if rec.get("reason") else "")
                + (f" fail={rec.get('verify_failed')}" if rec.get("verify_failed") else "")
                + f" {rec['seconds']}s",
                flush=True,
            )
    print(json.dumps({"counts": counts, "out": args.out}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
