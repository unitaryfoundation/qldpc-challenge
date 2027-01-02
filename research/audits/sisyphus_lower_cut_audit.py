"""Tier 0 recall audit for lowering the Sisyphus-alone gate cut below n=200 / d=12.

Compares ``verify/sisyphus_propose.py --code-side`` against ``gf2_fast`` RIS
on CSS entries in the ``100 <= n < 200`` and/or ``6 <= d < 12`` band (synthesizing
over-claimed targets ``claimed = d + 1`` on board codes whose true/current best
witness is ``d``, and optionally testing historical refuted entries).

Produces a compact JSON ledger (1-space indent per AGENTS.md) so a Tier 1 PR
adjusting ``SISYPHUS_ALONE_MIN_N`` or ``SISYPHUS_ALONE_MIN_D`` in
``verify/gate_changed.py`` rests on empirical recall and wall-clock measurements.

Usage::

    uv run --extra research python research/audits/sisyphus_lower_cut_audit.py \
        --n-min 100 --n-max 199 --d-min 6 --d-max 11 --limit 25 --json-out audit.json
"""

import argparse
import glob
import json
import os
import subprocess
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
_VERIFY = os.path.join(_ROOT, "verify")
if _VERIFY not in sys.path:
    sys.path.insert(0, _VERIFY)

import gate_changed  # noqa: E402
import qldpc_verify  # noqa: E402


def select_entries(root, *, n_min, n_max, d_min, d_max, limit):
    """Select CSS board entries matching the requested (n, d) band."""
    out = []
    for path in sorted(glob.glob(os.path.join(root, "codes", "*.json"))):
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, json.JSONDecodeError):
            continue
        if doc.get("code_type", "CSS") != "CSS":
            continue
        n = int(doc.get("n") or 0)
        d = int((doc.get("distance") or {}).get("d") or 0)
        if n_min <= n <= n_max and d_min <= d <= d_max:
            out.append((path, doc))
    if limit and len(out) > limit:
        step = max(1, len(out) // limit)
        out = out[::step][:limit]
    return out


def probe_sisyphus(path, claimed_d, *, seconds, seed):
    """Run ``verify/sisyphus_propose.py --code-side`` on X and Z sides for ``claimed_d``."""
    t0 = time.monotonic()
    best = None
    best_side = None
    for side in ("X", "Z"):
        cmd = [
            sys.executable,
            os.path.join(_VERIFY, "sisyphus_propose.py"),
            path,
            "--code-side",
            side,
            "--below",
            str(claimed_d),
            "--seconds",
            str(seconds),
            "--seed",
            str(seed),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        for line in proc.stdout.splitlines():
            if line.startswith(gate_changed.SISYPHUS_MARKER):
                rec = json.loads(line[len(gate_changed.SISYPHUS_MARKER) :])
                w = rec.get("lightest")
                if isinstance(w, int) and (best is None or w < best):
                    best = w
                    best_side = side
    return {
        "lightest": best,
        "side": best_side,
        "caught": best is not None and best < claimed_d,
        "seconds": round(time.monotonic() - t0, 2),
    }


def probe_ris_fast(doc, claimed_d, *, trials, seed, threads=4):
    """Run ``gf2_fast.distance_rand_witness`` (with early-exit when available) on ``doc``."""
    import gf2_fast

    n = int(doc["n"])
    HX = qldpc_verify._matrix(doc["checks"]["X"], n)
    HZ = qldpc_verify._matrix(doc["checks"]["Z"], n)
    t0 = time.monotonic()
    try:
        w, side, _ = gf2_fast.distance_rand_witness(
            HX, HZ, trials=trials, seed=seed, pair_depth=8, threads=threads, stop_below=claimed_d
        )
    except TypeError:
        w, side, _ = gf2_fast.distance_rand_witness(HX, HZ, trials=trials, seed=seed, pair_depth=8, threads=threads)
    caught = bool(side) and int(w) < claimed_d
    return {
        "lightest": int(w) if side else None,
        "side": str(side) if side else None,
        "caught": caught,
        "seconds": round(time.monotonic() - t0, 2),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="Recall audit comparing Sisyphus vs RIS-fast below n=200 / d=12.")
    ap.add_argument("--n-min", type=int, default=100)
    ap.add_argument("--n-max", type=int, default=199)
    ap.add_argument("--d-min", type=int, default=6)
    ap.add_argument("--d-max", type=int, default=11)
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--ris-trials", type=int, default=250_000)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--json-out", default="")
    args = ap.parse_args(argv)

    entries = select_entries(
        _ROOT, n_min=args.n_min, n_max=args.n_max, d_min=args.d_min, d_max=args.d_max, limit=args.limit
    )
    rows = []
    for path, doc in entries:
        d = int(doc["distance"]["d"])
        claimed = d + 1  # synthetic 1-below over-claim; known logical of weight d exists
        sec = gate_changed._sisyphus_code_seconds(claimed)
        sis = probe_sisyphus(path, claimed, seconds=sec, seed=args.seed)
        ris = probe_ris_fast(doc, claimed, trials=args.ris_trials, seed=args.seed)
        rows.append(
            {
                "slug": os.path.splitext(os.path.basename(path))[0],
                "n": int(doc["n"]),
                "k": int(doc["k"]),
                "d": d,
                "claimed": claimed,
                "sisyphus": sis,
                "ris_fast": ris,
            }
        )
    summary = {
        "band": {"n": [args.n_min, args.n_max], "d": [args.d_min, args.d_max]},
        "count": len(rows),
        "sisyphus_caught": sum(1 for r in rows if r["sisyphus"]["caught"]),
        "ris_fast_caught": sum(1 for r in rows if r["ris_fast"]["caught"]),
        "sisyphus_seconds": round(sum(r["sisyphus"]["seconds"] for r in rows), 2),
        "ris_fast_seconds": round(sum(r["ris_fast"]["seconds"] for r in rows), 2),
        "rows": rows,
    }
    text = json.dumps(summary, indent=1) + "\n"
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            f.write(text)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
