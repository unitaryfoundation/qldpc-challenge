"""Run the beat-surface k=100 unrestricted campaign (smoke-capable).

Screens bivariate-bicycle candidates (sample_bb) in the campaign's search
space (n in [300, 1000], k in [95, 105], check weight <= 8, distance >= 4)
against k independent rotated surface-code patches. Cyclic generalized-bicycle
sampling (sample_cyclic_gb) is available via --cyclic but is slow and off by
default for smoke runs.

    uv run --extra research python research/campaigns/beat-surface-k100-w8-unrestricted/run.py --limit 3 --trials 2000

The full budget (2000 candidates at 200000 trials) is for the unattended loop;
this script honours --limit/--trials so a smoke run can prove the definition
drives the loop end to end.

Nothing here is a find until the gate says so, and nothing is submitted.
"""

import argparse
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))
for _p in (os.path.join(_ROOT, "research", "kit"), os.path.join(_ROOT, "verify")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from campaign import Ledger, load_campaign, write_summary  # noqa: E402
from css import compute_k  # noqa: E402
from search import sample_bb  # noqa: E402
from submit import make_submission  # noqa: E402
from surrogate import distance_rand  # noqa: E402
from validate_candidate import validate_candidate  # noqa: E402


def main(out=None, refute=True, limit=None, trials=None, cyclic=False, seed=0):
    camp = load_campaign(os.path.join(_HERE, "campaign.json"))
    card = camp.direction
    trials = trials if trials is not None else camp.c["methods"]["screening"]["trials_per_candidate"]
    budget = limit if limit is not None else camp.c["budget"]["candidates_screened"]
    led = Ledger(camp)
    print(f"campaign {camp.id}: {camp.name}")
    print(f"  {budget} candidates at {trials} trials (limit={limit})")

    n_range = tuple(camp.c["constraints"]["n"])
    k_range = tuple(camp.c["constraints"]["k"])
    max_w = camp.c["constraints"]["max_check_weight"]
    min_d = camp.c["constraints"]["min_distance"]

    best = None
    trivial = 0
    screened = 0
    sampled = sample_bb(10**9, l_range=(14, 24), m_range=(14, 24), weight=4, seed=seed,
                        n_range=n_range, max_weight=max_w)
    for i, (spec, HX, HZ) in enumerate(sampled):
        if screened >= budget:
            break
        n = HX.shape[1]
        k = compute_k(HX, HZ)
        if k == 0:
            trivial += 1
            continue
        w = int(max(HX.sum(axis=1).max(), HZ.sum(axis=1).max()))
        if w > max_w:
            continue
        screened += 1
        if not (k_range[0] <= k <= k_range[1]):
            # off-band k: still screened, recorded as out of scope
            params = {"l": spec["l"], "m": spec["m"], "A": str(spec["A"]), "B": str(spec["B"]), "k": k}
            led.start_experiment("bivariate-bicycle", seed=i, mode="novel_generation", params=params)
            d = distance_rand(HX, HZ, trials=trials, seed=seed, backend="numpy")
            led.spend(candidates_screened=1)
            led.record_screen(trials=trials, d=d, backend="numpy", n=n, k=k)
            led.record_verdict("not_run")
            led.end_experiment()
            if screened >= budget:
                break
            continue
        params = {"l": spec["l"], "m": spec["m"], "A": str(spec["A"]), "B": str(spec["B"]), "k": k}
        led.start_experiment("bivariate-bicycle", seed=i, mode="novel_generation", params=params)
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
        doc = make_submission(
            HX,
            HZ,
            name=f"[[{n},{k},{d}]] beat-surface k=100 BB code",
            construction=f"Bivariate bicycle on Z_{spec['l']} x Z_{spec['m']}, A = {spec['A']}, "
            f"B = {spec['B']}; sampled by the beat-surface-k100-w8-unrestricted campaign.",
            authors=["@your-handle"],
            family="bivariate-bicycle",
            confidence="upper_bound",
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

    if cyclic:
        try:
            from search import sample_cyclic_gb
        except Exception as e:
            print(f"  cyclic GB unavailable: {e}")
            sample_cyclic_gb = None
        if sample_cyclic_gb is not None:
            cy = sample_cyclic_gb(10**9, m_range=(300, 345), weight=(4, 4), k_band=(190, 210), seed=seed)
            for i, (spec, HX, HZ) in enumerate(cy):
                if screened >= budget:
                    break
                n = HX.shape[1]
                k = spec.get("k", 0) or compute_k(HX, HZ)
                if k == 0:
                    trivial += 1
                    continue
                if not (k_range[0] <= k <= k_range[1]):
                    continue
                w = int(max(HX.sum(axis=1).max(), HZ.sum(axis=1).max()))
                if w > max_w:
                    continue
                screened += 1
                params = {"m": spec["m"], "a": str(spec["a"]), "b": str(spec["b"]), "k": k}
                led.start_experiment("cyclic-gb", seed=i, mode="novel_generation", params=params)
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
                doc = make_submission(
                    HX,
                    HZ,
                    name=f"[[{n},{k},{d}]] beat-surface k=100 cyclic GB code",
                    construction=f"Cyclic generalized bicycle on Z_{spec['m']}; sampled by the beat-surface-k100 campaign.",
                    authors=["@your-handle"],
                    family="generalized-bicycle",
                    confidence="upper_bound",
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
            "smoke run" if limit is not None else "bar not reached",
            f"{screened} candidates with k in {list(k_range)} at n in {list(n_range)}, {trials} RIS trials each "
            f"({trivial} further draws had k = 0 and were not charged): best screened kd^2/n was "
            f"{eff} at [[{n},{k},{d}]] against the cell bar (slug {card['bar']['slug']}); " + card["what_a_negative_would_teach"],
        )
    fired = led.stop_reason()
    print(f"  stopped by: {fired[0]} ({fired[1]})" if fired else "  no stopping condition fired")
    summary = led.summary(report="research/campaigns/beat-surface-k100-w8-unrestricted/REPORT.md")
    out = out or os.path.join(_HERE, "summary.json")
    write_summary(summary, out)
    print(f"  survivors {len(summary['survivors'])}; summary -> {os.path.relpath(out, _ROOT)}")
    return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--trials", type=int, default=None)
    ap.add_argument("--cyclic", action="store_true")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--refute", action="store_true", default=True)
    args = ap.parse_args()
    s = main(limit=args.limit, trials=args.trials, cyclic=args.cyclic, seed=args.seed, refute=args.refute)
    print(json.dumps(s["stopped_by"], indent=2))
