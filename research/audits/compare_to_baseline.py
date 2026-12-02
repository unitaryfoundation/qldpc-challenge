#!/usr/bin/env python
"""Compare a candidate code entry to a named surface-code baseline entry.

Usage:
    python research/audits/compare_to_baseline.py codes/CAND.json codes/BASE.json
    python research/audits/compare_to_baseline.py codes/CAND.json codes/BASE.json --json

Prints a structured, read-only comparison of structural parameters (n, k, d,
kd^2/n) and, when present, the Tier B ``benchmark`` block of the candidate
(hardware track, noise model, decoder, resource counts, target/measured logical
error rates, status). It also checks that the baseline entry exists on the board
and encodes at least the candidate's k.

Intended for Tier B/C documented comparisons (issue #4601). Non-scoring: the
verifier records what the block says in ``computed.benchmark``; this script
only reads and reports.
"""

import argparse
import json
import os


def load(path):
    with open(path) as f:
        return json.load(f)


def summary(d, path):
    dist = d.get("distance", {}) or {}
    dval = dist.get("d")
    return {
        "slug": os.path.basename(path).replace(".json", ""),
        "n": d.get("n"),
        "k": d.get("k"),
        "d": dval,
        "family": d.get("family"),
        "confidence": dist.get("X", {}).get("confidence") if isinstance(dist.get("X"), dict) else None,
        "benchmark": d.get("benchmark"),
    }


def kd2(s):
    n, k, dd = s["n"], s["k"], s["d"]
    if n and dd:
        return (k * dd * dd) / n
    return None


def baseline_on_board(slug):
    """Return the baseline entry dict if codes/<slug>.json exists, else None."""
    cand_path = os.path.join("codes", slug + ".json")
    if os.path.exists(cand_path):
        try:
            return load(cand_path)
        except Exception:
            return None
    return None


def print_structural(c, b):
    print(f"{'metric':24}{'candidate':>14}{'baseline':>14}")
    print("-" * 52)
    for key in ("n", "k", "d"):
        print(f"{key:24}{str(c[key]):>14}{str(b[key]):>14}")
    print(f"{'family':24}{str(c['family']):>14}{str(b['family']):>14}")
    ck = kd2(c)
    bk = kd2(b)
    print(
        f"{'kd^2/n':24}{str(round(ck, 3) if ck is not None else 'n/a'):>14}"
        f"{str(round(bk, 3) if bk is not None else 'n/a'):>14}"
    )


def print_benchmark(c, b):
    bm = c.get("benchmark")
    if not bm:
        print("\nNo benchmark block on the candidate (Tier B not claimed).")
        return
    print("\n--- benchmark block (Tier B) ---")
    print(f"  schema_version : {bm.get('schema_version')}")
    print(f"  status         : {bm.get('status')}")
    print(f"  hardware_track : {bm.get('hardware_track')}")
    nm = bm.get("noise_model") or {}
    print(f"  noise_model    : {nm.get('type')} @ p = {nm.get('physical_error_rate')}")
    sb = bm.get("surface_baseline") or {}
    print(f"  baseline slug  : {sb.get('slug')}")
    print(f"  baseline type  : {sb.get('type')}")
    dec = bm.get("decoder") or {}
    print(f"  decoder        : {dec.get('name')} ({dec.get('type')})")
    res = bm.get("resources") or {}
    cand = res.get("candidate") or {}
    base = res.get("baseline") or {}
    print(
        "  resources (candidate): data=%s ancilla=%s total=%s rounds=%s volume=%s"
        % (
            cand.get("data_qubits"),
            cand.get("ancilla_qubits"),
            cand.get("total_qubits"),
            cand.get("rounds"),
            cand.get("spacetime_volume"),
        )
    )
    print(
        "  resources (baseline) : data=%s ancilla=%s total=%s rounds=%s volume=%s"
        % (
            base.get("data_qubits"),
            base.get("ancilla_qubits"),
            base.get("total_qubits"),
            base.get("rounds"),
            base.get("spacetime_volume"),
        )
    )
    tgt = bm.get("target_logical_error_rate")
    meas = bm.get("measured_logical_error_rate")
    print(f"  target pL      : {tgt}")
    print(f"  measured pL    : {meas}")
    if tgt is not None and meas is not None:
        print(f"  meets target   : {meas <= tgt}")

    # board check for baseline
    slug = sb.get("slug")
    if slug:
        entry = baseline_on_board(slug)
        if entry is None:
            print(
                f"  board check    : baseline '{slug}' NOT found in codes/ "
                "(verifier would fail benchmark_baseline_on_board)"
            )
        else:
            ok_k = (entry.get("k", 0) >= c["k"]) if c["k"] else True
            print(
                f"  board check    : baseline '{slug}' found on board; "
                f"k={entry.get('k')} (>= candidate k={c['k']}: {ok_k}); n={entry.get('n')}"
            )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("candidate", help="path to candidate entry JSON")
    ap.add_argument("baseline", help="path to baseline entry JSON")
    ap.add_argument("--json", action="store_true", help="emit machine-readable JSON instead of text")
    args = ap.parse_args()

    cand = load(args.candidate)
    base = load(args.baseline)
    c = summary(cand, args.candidate)
    b = summary(base, args.baseline)

    if args.json:
        out = {"candidate": c, "baseline": b, "kd2_candidate": kd2(c), "kd2_baseline": kd2(b)}
        print(json.dumps(out, indent=1, sort_keys=True))
        return

    print_structural(c, b)
    print_benchmark(c, b)


if __name__ == "__main__":
    main()
