"""Run the beat-surface k=10 single-layer weight-4 campaign (smoke-capable).

Screens 2D-local planar codes built with ``research/local2d/planar.py``
(weight-4 supports) over a range of lattice sizes, against k independent
rotated surface-code patches. Planar codes are bilayer (layers=2), so a
candidate that lands in the bilayer/unrestricted pool is recorded as
out of scope for this single-layer card rather than gated.

    uv run --extra research python research/campaigns/beat-surface-k10-w4-2d/run.py --limit 3 --trials 500

Nothing here is a find until the gate says so, and nothing is submitted.
"""

import argparse
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))
for _p in (os.path.join(_ROOT, "research", "kit"), os.path.join(_ROOT, "research", "local2d"), os.path.join(_ROOT, "verify")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from campaign import Ledger, load_campaign, write_summary  # noqa: E402
from css import compute_k  # noqa: E402
from planar import build_open_directional, grid_coordinates  # noqa: E402
from submit import make_submission  # noqa: E402
from surrogate import distance_rand  # noqa: E402
from validate_candidate import validate_candidate  # noqa: E402

# Weight-4 supports that give a nontrivial k scaling with L (see the
# exploration that found them: Sf=[(0,0),(1,0)], Sg=[(0,0),(1,0)]).
Sf = [(0, 0), (1, 0)]
Sg = [(0, 0), (1, 0)]
Sfb = [(-p, -q) for (p, q) in Sf]
Sgb = [(-p, -q) for (p, q) in Sg]


def main(out=None, refute=True, limit=None, trials=None, seed=0):
    camp = load_campaign(os.path.join(_HERE, "campaign.json"))
    trials = trials if trials is not None else camp.c["methods"]["screening"]["trials_per_candidate"]
    budget = limit if limit is not None else camp.c["budget"]["candidates_screened"]
    led = Ledger(camp)
    print(f"campaign {camp.id}: {camp.name}")
    print(f"  {budget} candidates at {trials} trials")

    n_range = tuple(camp.c["constraints"]["n"])
    k_range = tuple(camp.c["constraints"]["k"])
    max_w = camp.c["constraints"]["max_check_weight"]
    min_d = camp.c["constraints"]["min_distance"]

    best = None
    trivial = 0
    screened = 0
    L = 6
    while screened < budget and L <= 20:
        L += 1
        try:
            HX, HZ = build_open_directional(L, L, S_f=Sf, S_g=Sg, S_fbar=Sfb, S_gbar=Sgb)
        except Exception as e:
            print(f"  L={L} build failed: {e}")
            continue
        n = HX.shape[1]
        k = compute_k(HX, HZ)
        if k == 0:
            trivial += 1
            continue
        w = int(max(HX.sum(axis=1).max(), HZ.sum(axis=1).max()))
        if w > max_w:
            continue
        screened += 1
        params = {"L": L, "k": k}
        led.start_experiment("topological", seed=seed, mode="novel_generation", params=params)
        d = distance_rand(HX, HZ, trials=trials, seed=seed, backend="numpy")
        led.spend(candidates_screened=1)
        led.record_screen(trials=trials, d=d, backend="numpy", n=n, k=k)
        eff = round(k * d * d / n, 3) if d else 0.0
        if best is None or (d and eff > best[0]):
            best = (eff, n, k, d, params)
        in_scope = camp.in_scope(n=n, k=k, d=d, w=w)
        if not in_scope or d is None or d < min_d:
            led.record_verdict("not_run")
            led.end_experiment()
            continue
        coords = grid_coordinates(L, L)
        doc = make_submission(
            HX,
            HZ,
            name=f"[[{n},{k},{d}]] beat-surface k=10 planar code",
            construction=f"Planar open-boundary code, L={L}, weight-4 supports; sampled by the beat-surface-k10-w4-2d campaign.",
            authors=["@your-handle"],
            family="topological",
            confidence="upper_bound",
            coordinates=coords,
            layers=2,
        )
        verdict = validate_candidate(doc, seed=11, refute=refute)
        if verdict["passed"]:
            led.record_verdict("passed")
            row = led.record_candidate(doc, verdict)
            print(f"  gate accepted [[{row['n']},{row['k']},{row['d']}]] -> {row['cell']}")
        else:
            labels = "; ".join(verdict.get("labels") or [])
            led.record_negative("gate rejected", f"[[{n},{k},{d}]] screened at {eff}: {labels}")
            led.record_verdict("duplicate" if "duplicate" in labels.lower() else "refuted")
        led.end_experiment()

    if best is not None:
        eff, n, k, d, params = best
        led.record_negative(
            "smoke run" if limit is not None else "no in-scope survivor",
            f"{screened} weight-4 planar candidates (L=6..{L}), {trials} RIS trials each "
            f"({trivial} further draws had k = 0): best screened kd^2/n was "
            f"{eff} at [[{n},{k},{d}]] (L={params['L']}) against the cell bar (slug {camp.direction['bar']['slug']}); "
            + camp.direction["what_a_negative_would_teach"],
        )
    fired = led.stop_reason()
    print(f"  stopped by: {fired[0]} ({fired[1]})" if fired else "  no stopping condition fired")
    summary = led.summary(report="research/campaigns/beat-surface-k10-w4-2d/REPORT.md")
    out = out or os.path.join(_HERE, "summary.json")
    write_summary(summary, out)
    print(f"  survivors {len(summary['survivors'])}; summary -> {os.path.relpath(out, _ROOT)}")
    return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--trials", type=int, default=None)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--refute", action="store_true", default=True)
    args = ap.parse_args()
    s = main(limit=args.limit, trials=args.trials, seed=args.seed, refute=args.refute)
    print(json.dumps(s["stopped_by"], indent=2))
