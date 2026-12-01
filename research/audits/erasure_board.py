"""Erasure failure rates for every board entry up to a blocklength, one row per entry (issue #5808).

    uv run --extra research python research/audits/erasure_board.py --max-n 100 --trials 1000 --workers 8 \
        --out research/audits/erasure-<date>.csv

Each row: slug, n, k, d, w, code_type, the witness check, and the failure
rate under independent erasures at each p (both Pauli types; for CSS also
Z-only and X-only), from ``research/kit/erasure.py``'s exact test on every
sample. The point of the table is the comparison the depolarizing distance
cannot make: two entries at the same (n, k, d) can differ by an order of
magnitude in how often a random erasure pattern covers a logical.
"""

import argparse
import csv
import glob
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
for _p in (os.path.join(_ROOT, "research", "kit"), os.path.join(_ROOT, "verify")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

PS = (0.05, 0.1, 0.2)


def profile_one(args):
    path, ps, trials, seed, sides = args
    import erasure

    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    slug = os.path.basename(path)[:-5]
    try:
        kind, M1, M2 = erasure.matrices(doc)
        rows = doc["checks"].get("X", []) + doc["checks"].get("Z", []) if kind == "CSS" else []
        w = max((len(r) for r in rows), default=None)
        if kind == "stabilizer":
            w = max((len(set(g.get("X", [])) | set(g.get("Z", []))) for g in doc["checks"]["S"]), default=None)
        if sides is None:
            sides = ("both", "Z", "X") if kind == "CSS" else ("both",)
        else:
            if "all" in sides:
                sides = ("both", "Z", "X") if kind == "CSS" else ("both",)
            else:
                sides = tuple(s for s in sides if s in (("both", "Z", "X") if kind == "CSS" else ("both",)))
        prof = erasure.erasure_profile(doc, ps=ps, trials=trials, seed=seed, sides=sides)
    except Exception as e:  # noqa: BLE001 - one bad entry is one row
        return {
            "slug": slug,
            "n": doc.get("n"),
            "k": doc.get("k"),
            "d": (doc.get("distance") or {}).get("d"),
            "error": str(e),
        }
    row = {
        "slug": slug,
        "n": doc["n"],
        "k": doc["k"],
        "d": prof["d"],
        "w": w,
        "code_type": kind,
        "witnesses_consistent": prof["witnesses"]["consistent"],
        "erasure_distance": prof["witnesses"]["erasure_distance"],
    }
    for key, recs in prof["rates"].items():
        for r in recs:
            row[f"{key}_p{r['p']}"] = round(r["rate"], 5)
    return row


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--codes", default=os.path.join(_ROOT, "codes"))
    ap.add_argument("--min-n", type=int, default=0)
    ap.add_argument("--max-n", type=int, default=100)
    ap.add_argument("--trials", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--p", type=float, nargs="+", default=list(PS))
    ap.add_argument("--sides", nargs="+", default=None,
                    choices=["both", "X", "Z", "all"],
                    help="which erasure sides to profile (default: all applicable per code type)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    paths = []
    for p in sorted(glob.glob(os.path.join(a.codes, "*.json"))):
        try:
            with open(p, encoding="utf-8") as f:
                n = json.load(f).get("n", 10**9)
        except (OSError, ValueError):
            continue
        if a.min_n <= n <= a.max_n:
            paths.append(p)
    t0 = time.time()
    jobs = [(p, tuple(a.p), a.trials, a.seed, tuple(a.sides) if a.sides else None) for p in paths]
    with ProcessPoolExecutor(max_workers=a.workers) as pool:
        rows = list(pool.map(profile_one, jobs, chunksize=4))
    keys = []
    for r in rows:
        for k in r:
            if k not in keys:
                keys.append(k)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=keys)
        wr.writeheader()
        wr.writerows(rows)
    bad = sum(1 for r in rows if "error" in r)
    print(f"{len(rows)} entries with n <= {a.max_n} in {time.time() - t0:.0f} s, {bad} errors; wrote {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
