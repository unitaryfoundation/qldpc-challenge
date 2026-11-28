#!/usr/bin/env python3
r"""Targeted annihilator sweep (issue #6181): the uncovered and the block-shaped entries, with a ledger.

`research/annihilator_sweep.py` attacks every uncertified even-blocklength
entry no committed audit covers, inside one block's kernel of H = [A | B]
(`research/kit/annihilator.py`). This runner drives the same `targets` and
`one` with a worker pool, writes the audit in the same shape under
`research/audits/`, and records every target as an experiment of the campaign
`research/campaigns/annihilator-targeted-2026-11/campaign.json`, so
`./qldpc screened` and `./qldpc negatives` see what was attacked at what
budget.

Two passes, as the issue asks: ``--pass new`` runs the entries no prior audit
covers (the ones added since the 2026-10-04 sweep); ``--pass clean`` re-runs
the entries a prior audit called clean at 40,000 information sets, at a
larger budget. The budget is ``--trials`` information sets per side and block.

    uv run python research/campaigns/annihilator-targeted-2026-11/run.py --pass new --trials 200000 --workers 14 \
        --audit research/audits/annihilator-targeted-2026-11-28.json
"""

import argparse
import glob
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))
for _p in (os.path.join(_ROOT, "research"), os.path.join(_ROOT, "research", "kit"), os.path.join(_ROOT, "verify")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import annihilator_sweep as AS  # noqa: E402
from campaign import Ledger, load_campaign, write_summary  # noqa: E402

AUDITS = os.path.join(_ROOT, "research", "audits")


def prior_audits(exclude):
    return [
        p
        for p in glob.glob(os.path.join(AUDITS, "annihilator-*.json"))
        if os.path.abspath(p) != os.path.abspath(exclude)
    ]


def clean_in(paths):
    """Slugs a prior audit called clean, with the budget it used."""
    out = {}
    for p in paths:
        try:
            with open(p, encoding="utf-8") as f:
                a = json.load(f)
        except (OSError, ValueError):
            continue
        for r in a.get("results") or []:
            if r.get("verdict") == "clean" and r.get("slug"):
                out[r["slug"]] = max(out.get(r["slug"], 0), int(r.get("trials") or 0))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--pass", dest="which", choices=["new", "clean"], required=True)
    ap.add_argument("--trials", type=int, default=200_000)
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--n-max", type=int, default=None)
    ap.add_argument("--audit", required=True, help="research/audits/annihilator-targeted-<date>.json to write")
    ap.add_argument("--summary", default=os.path.join(_HERE, "summary.json"))
    ap.add_argument("--journal", default=None, help="append each experiment here as it ends (resume record)")
    args = ap.parse_args(argv)

    prior = prior_audits(args.audit)
    covered = AS.already_run(prior)
    if args.which == "new":
        todo = AS.targets(covered)
    else:
        clean = clean_in(prior)
        todo = [(n, slug, p) for n, slug, p in AS.targets(set(), include_all=True) if slug in clean]
    if args.n_max:
        todo = [t for t in todo if t[0] <= args.n_max]
    if args.limit:
        todo = todo[: args.limit]
    jobs = [(n, slug, p, args.trials, args.seed) for n, slug, p in todo]
    print(
        f"pass {args.which}: {len(jobs)} targets at {args.trials:,} information sets, {args.workers} workers "
        f"({len(covered)} slugs in {len(prior)} prior audits)",
        flush=True,
    )

    camp = load_campaign(os.path.join(_HERE, "campaign.json"))
    led = Ledger(camp, journal=args.journal)
    results, t0 = [], time.time()
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for i, rec in enumerate(pool.map(AS.one, jobs, chunksize=1), 1):
            results.append(rec)
            led.start_experiment(
                "other",
                seed=args.seed,
                params={
                    "slug": rec["slug"],
                    "n": rec.get("n"),
                    "attack": "single-block annihilator",
                    "pass": args.which,
                },
                note=f"annihilator attack on {rec['slug']} at {args.trials:,} information sets per side and block",
            )
            led.spend(candidates_screened=1, cpu_hours=round(float(rec.get("secs") or 0) / 3600, 4))
            led.record_screen(trials=args.trials, d=rec.get("lightest"), backend="structural", n=rec.get("n"))
            v = rec.get("verdict")
            if v == "refuted":
                led.record_verdict("refuted")
                led.record_negative(
                    "distance over-claimed",
                    f"{rec['slug']}: a logical of weight {rec.get('lightest')} inside one block's kernel, "
                    f"claimed d {rec.get('claimed_d')}; a distance revision is owed",
                )
            elif v == "tightened":
                led.record_verdict("not_run")
                led.record_negative(
                    "side tightened",
                    f"{rec['slug']}: a side's lightest logical fell to {rec.get('lightest')} inside one block's kernel "
                    f"without lowering d {rec.get('claimed_d')}",
                )
            elif v == "error":
                led.record_verdict("not_run")
                led.record_negative("attack error", f"{rec['slug']}: {rec.get('detail')}")
            else:
                led.record_verdict("not_run")
            led.end_experiment(empty_ok=True)
            if v in ("refuted", "tightened", "error"):
                print(f"  {rec['slug']}: {v} {rec.get('lightest') or rec.get('detail') or ''}", flush=True)
            if i % 20 == 0 or i == len(jobs):
                print(f"  {i}/{len(jobs)}  {round(time.time() - t0)}s", flush=True)
            if i % 20 == 0:
                _write(args, results, jobs, covered, prior, led, camp, partial=True)
    _write(args, results, jobs, covered, prior, led, camp, partial=False)
    return 0


def _write(args, results, jobs, covered, prior, led, camp, *, partial):
    counts = {}
    for r in results:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    audit = {
        "issue": 6181,
        "parent_issue": 2706,
        "campaign": camp.id,
        "pass": args.which,
        "partial": partial,
        "dates": time.strftime("%Y-%m-%d"),
        "attack": (
            "single-block annihilator: kernel of one block of H = [A | B], information-set decoding inside the "
            "subspace; a vector in the subspace is a logical of the side when it is outside the side's row space "
            "(research/kit/annihilator.py)"
        ),
        "tool": "research/kit/annihilator.py via research/annihilator_sweep.py",
        "budget": {"trials_per_side_and_block": args.trials, "seed": args.seed},
        "selection": (
            "uncertified even-blocklength entries no prior annihilator audit covers"
            if args.which == "new"
            else "entries a prior annihilator audit called clean at its budget, re-attacked at this one"
        ),
        "prior_audits": [os.path.relpath(p, _ROOT) for p in prior],
        "targets_run": len(results),
        "targets_planned": len(jobs),
        "counts": counts,
        "seconds_per_target": {r["slug"]: r.get("secs") for r in results},
        "results": results,
    }
    with open(args.audit, "w", encoding="utf-8") as f:
        json.dump(audit, f, indent=1)
        f.write("\n")
    summary = led.summary(report=f"research/campaigns/{camp.id}/REPORT.md")
    write_summary(summary, args.summary)


if __name__ == "__main__":
    sys.exit(main())
