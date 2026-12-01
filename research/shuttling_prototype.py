"""Run the Tier 0 shuttling prototype over the board's BB/GB/local-SAT entries."""

import argparse
import glob
import json
import os
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "kit"))
import shuttling

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--R", type=float, default=5.0, help="blockade radius")
    ap.add_argument("--families", nargs="+", default=["BB", "GB", "local-sat"])
    ap.add_argument("--out", default="/tmp/opencode/shuttling_prototype.json")
    ap.add_argument("--max-n", type=int, default=0, help="skip entries with n larger than this (0=all)")
    args = ap.parse_args()

    results = {f: [] for f in args.families}
    for path in sorted(glob.glob(os.path.join(ROOT, "codes", "*.json"))):
        try:
            doc = json.load(open(path))
        except Exception:
            continue
        fam = shuttling.entry_family(doc.get("name", ""))
        if fam not in args.families:
            continue
        coords, checks = shuttling.load_entry_checks_and_coords(doc)
        if not coords or not checks:
            continue
        if len(coords) != doc.get("n"):
            continue
        if args.max_n and doc.get("n", 0) > args.max_n:
            continue
        sched, rep = shuttling.greedy_schedule(coords, checks, args.R)
        rec = {
            "slug": os.path.basename(path),
            "name": doc.get("name"),
            "n": doc.get("n"),
            "k": doc.get("k"),
            "family": fam,
            "R": args.R,
            "n_checks": rep["n_checks"],
            "n_measured": rep["n_measured"],
            "unmeasured": len(rep["unmeasured"]),
            "stages": rep["stages"],
            "score_ok": rep["score_ok"],
            "metrics": rep["metrics"],
        }
        results[fam].append(rec)

    summary = {}
    for fam in args.families:
        rs = results[fam]
        stages = [r["stages"] for r in rs]
        unmeas = [r["unmeasured"] for r in rs]
        summary[fam] = {
            "entries": len(rs),
            "stages_min": min(stages) if stages else None,
            "stages_median": statistics.median(stages) if stages else None,
            "stages_max": max(stages) if stages else None,
            "stages_mean": round(statistics.mean(stages), 2) if stages else None,
            "unmeasured_mean": round(statistics.mean(unmeas), 2) if unmeas else None,
            "all_score_ok": all(r["score_ok"] for r in rs) if rs else None,
        }
    print("R =", args.R)
    for fam in args.families:
        print(fam, summary[fam])
    print()

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w") as f:
        json.dump({"R": args.R, "summary": summary, "results": results}, f, indent=1)
    print("wrote", args.out)


if __name__ == "__main__":
    main()
