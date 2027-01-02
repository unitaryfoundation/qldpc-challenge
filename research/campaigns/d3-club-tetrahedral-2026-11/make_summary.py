"""Fold the exhaustion's result files into the campaign ledger (summary.json), one experiment per SAT instance."""

import glob
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))
sys.path.insert(0, os.path.join(_ROOT, "research", "kit"))
from campaign import Ledger, load_campaign, write_summary  # noqa: E402

ASSUMPTIONS = [
    "CSS codes whose checks are subsets of the point set's cliques of diameter <= r (unit cliques at r = 1)",
    "d >= 3 tested exactly: every pair of qubits split by an opposite-side check or a stabilizer of its own side",
    "the D=3 bar at one layer, kd/n >= r^3 / (2 sqrt 2), with k recomputed from the matrices on every model",
    "CryptoMiniSat with XOR clauses; instances closed by UNSAT, not by a time limit, unless the row says timeout",
]


def main():
    camp = load_campaign(os.path.join(_HERE, "campaign.json"))
    led = Ledger(camp)
    seen = set()
    total = 0
    for path in sorted(glob.glob(os.path.join(_HERE, "exhaust-T*.json"))):
        for row in json.load(open(path)):
            key = ("cluster", row["n"], tuple(sorted(round(sum(p), 6) for p in row["points"])))
            if key in seen:
                continue  # the T files are cumulative
            seen.add(key)
            total += 1
            led.start_experiment(
                "other",
                seed=0,
                params={
                    "instance": "face-glued cluster",
                    "n": row["n"],
                    "tetrahedra_glued": row["tets_glued"],
                    "shapes": row["shapes"],
                    "k_min": row["k_min"],
                    "r": 1,
                },
                note=f"exact SAT over the unit cliques of a {row['n']}-point cluster of {row['tets_glued']} tetrahedra",
            )
            led.spend(candidates_screened=1, cpu_hours=round(float(row.get("seconds") or 0) / 3600, 5))
            led.record_screen(trials=1, d=3 if row["result"] == "found" else None, backend="sat", n=row["n"])
            led.record_verdict("not_run")
            led.end_experiment(empty_ok=True)
    for path in sorted(glob.glob(os.path.join(_HERE, "lattice-*.json"))):
        row = json.load(open(path))
        total += 1
        led.start_experiment(
            "other",
            seed=0,
            params={
                "instance": row["which"],
                "n": row["n"],
                "shapes": row["shapes"],
                "k_min": row["k_min"],
                "r": round(row["r_max"], 4),
                "max_w": row["max_w"],
            },
            note=f"exact SAT on the {row['which']} patch at r = {row['r_max']:.3f}: {row['result']}",
        )
        led.spend(candidates_screened=1, cpu_hours=round(float(row.get("seconds") or 0) / 3600, 5))
        led.record_screen(trials=1, d=None, backend="sat", n=row["n"])
        led.record_verdict("not_run")
        led.end_experiment(empty_ok=True)
    led.start_experiment("other", seed=0, params={"instance": "closure"}, note="the campaign's negative results")
    led.record_negative(
        "the D=3 club at d >= 3 has no member on face-glued unit-tetrahedral clusters up to 8 tetrahedra "
        "except the Steane code",
        "355 clusters up to congruence, 4 to 11 points, every unit 4-, 3-, and 2-clique a check candidate: one cluster "
        "carries [[7,1,3]] at kd/n = 0.429 (g = 1.21), every other instance is UNSAT at k >= ceil(0.354 n / 3)",
        assumptions=ASSUMPTIONS,
        revisit_if="a cluster family that is not face-glued (edge- or vertex-sharing tetrahedra, non-lattice "
        "complexes), or a code whose checks are mixed with unit triangles in a pattern the clusters here "
        "do not contain",
        params={"max_tetrahedra": 8, "max_points": 11},
    )
    led.record_negative(
        "no d >= 3 code above the bar on the one-shell FCC patch at r = 1 or the 2 x 2 x 2 cube at r = sqrt 2",
        "FCC one shell: 13 points, 76 unit cliques, UNSAT at k >= 2 in 9 s; cube 2^3: 8 points, 72 "
        "shapes of diameter <= sqrt 2, UNSAT at k >= 3 in 3 s",
        assumptions=ASSUMPTIONS,
        revisit_if="larger patches with a solver budget of hours (FCC two shells is 63 points; the 3-cube and "
        "the FCC shell at r = sqrt 2 are recorded in this campaign's lattice rows)",
        params={"patches": ["fcc1 r=1", "cubic2 r=sqrt2"]},
    )
    led.record_negative(
        "every weight-4, d >= 3 board entry that clears the r = 1 bar already holds a planar layout",
        "97 CSS entries with w <= 4, d >= 3, kd/n >= 0.354, all with [x, y] layouts, 90 of them at r = sqrt 2 in "
        "local-2d-single; a 3D re-layout costs the 2D cell, and the one unit-clique embedding found (Steane, g = 1.21) "
        "would trade a local-2d-single record for the club's first member",
        assumptions=["the board of 2026-11-29", "one layout per entry (the schema's locality block)"],
        revisit_if="an entry may carry a planar and a 3D layout, or the D=3 constant is recalibrated (both maintainer "
        "decisions, issue #5840)",
    )
    led.end_experiment(empty_ok=True)
    summary = led.summary(status="completed", report=f"research/campaigns/{camp.id}/REPORT.md")
    out = os.path.join(_HERE, "summary.json")
    write_summary(summary, out)
    print(
        f"summary.json: {total} instances, {len(summary['negative_results'])} negatives, {os.path.getsize(out)} bytes"
    )


if __name__ == "__main__":
    main()
