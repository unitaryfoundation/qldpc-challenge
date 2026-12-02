"""Finite-size bar test for the Layer-code program of arXiv:2612.02133v1.

Reads the board with research/board_bar.py and the published finite-size
formulas; spends no distance trials and stages no candidate. Run from the
repository root:

    .venv/bin/python research/campaigns/layer-nesting-2612/run.py
"""

import json
import os
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path[:0] = [os.path.join(ROOT, "research", "kit"), os.path.join(ROOT, "research"), os.path.join(ROOT, "verify")]

import ceiling  # noqa: E402  (same directory)
from board_bar import bar, load_board  # noqa: E402
from campaign import Ledger, load_campaign, write_summary  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
CAMP = os.path.join(HERE, "campaign.json")

# Table 2 of arXiv:2612.02151 gives N / n^(D/(D-2)) <= 10 for all displayed
# inputs; these are the smallest displayed values (the most generous case).
OVERHEAD = {3: 1.50, 4: 2.28, 5: 3.05, 6: 4.05}
# Theorem 36: max check weight 3(D-1), degree 2D, d(Theta)=Omega(L)d(C).
# The constant hidden in Omega is not published; test a range of optimistic
# values for it.


def analyse():
    board = load_board(ROOT)
    css = [e for e in board if e[4] == "CSS"]
    cases = []
    for D, c in OVERHEAD.items():
        for n, k, d, w, _, name in css:
            if not (8 <= n <= 128) or k < 1 or d < 2:
                continue
            N = round(c * n ** (D / (D - 2)))
            if N > 1000:  # verifier's blocklength cap
                continue
            L = n ** (1 / (D - 2))
            wout = 3 * (D - 1)
            threshold, setters = bar(board, N, k, wout)
            cases.append(
                {
                    "D": D,
                    "n_in": n,
                    "k": k,
                    "d_in": d,
                    "N_out": N,
                    "w_out": wout,
                    "L": round(L, 2),
                    "bar": threshold,
                    "bar_setter": setters[0][:40] if setters else None,
                    "d_lower_c1": round(L * d, 1),
                    "input": name[:40],
                }
            )
    sensitivity = {}
    for cst in (1, 2, 3, 4, 5, 8, 10):
        clears = [x for x in cases if cst * x["L"] * x["d_in"] > x["bar"]]
        sensitivity[str(cst)] = {
            "clears": len(clears),
            "examples": [
                (x["D"], x["n_in"], x["k"], x["N_out"], x["bar"]) for x in sorted(clears, key=lambda x: -x["bar"])[:3]
            ],
        }

    # Theorem 46 / Eq. 26 of the main paper: kappa_phys = 4 t^2 w^2 d / s^(D-1).
    # Corollary 13 needs kappa_phys < 1 for distance amplification; the Layer
    # seed has t = 2 (Remark 42). Use both the seed's published bounds and
    # the theorem's uniform bounds.
    nesting = {}
    for D in (3, 4, 5):
        for label, seed_w, seed_d in (("seed", 6, 6), ("uniform", 12, 14)):
            numer = 4 * 2**2 * seed_w**2 * seed_d
            s_min = int(numer ** (1 / (D - 1))) + 1
            nesting[f"D{D}-{label}"] = {
                "kappa_phys_numerator": numer,
                "s_min_for_contraction": s_min,
                "layer_volume_lower_bound": s_min ** (2 * D),
            }
    return {
        "board_entries": len(board),
        "css_entries": len(css),
        "layer_cases": len(cases),
        "cases_clearing_bar_c1": sum(x["d_lower_c1"] > x["bar"] for x in cases),
        "sensitivity": sensitivity,
        "nesting_overhead": nesting,
        "cases": cases,
    }


def main():
    result = analyse()
    with open(os.path.join(HERE, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
        f.write("\n")

    # Rigorous bound that does not depend on the unpublished distance constant.
    # ceiling.json is written by ceiling.py alone, so the committed file has one
    # canonical schema.
    cap = ceiling.main()

    camp = load_campaign(CAMP)
    led = Ledger(camp)
    t0 = time.monotonic()
    led.start_experiment(
        "topological",
        seed=0,
        mode="novel_generation",
        note=f"analytic bar test: {result['layer_cases']} board-bar evaluations, no distance trials, no gate spend",
        params={
            "D": "3,4,5,6",
            "overhead_3d": 1.50,
            "overhead_4d": 2.28,
            "overhead_5d": 3.05,
            "overhead_6d": 4.05,
            "cases_evaluated": result["layer_cases"],
        },
    )
    led.spend(cpu_hours=max((time.monotonic() - t0) / 3600, 1e-6))
    led.record_negative(
        "Layer-code seeds from arXiv:2612.02133/2612.02151 clear no board bar at c <= 2",
        f"{result['layer_cases']} finite (D, input) configurations were priced with "
        f"research/board_bar.py; 0 clear at distance constant c = 1 and 2. "
        "Sensitivity: c >= 3 gives 48+ clearings, but those are lower-bound "
        "comparisons, not measured codes.",
        assumptions=[
            "N/n^(D/(D-2)) taken from the minimum values in Table 2 of arXiv:2612.02151",
            "d(Theta) >= c L d(C) with c <= 2; the papers do not publish c",
            "output check weight bounded by 3(D-1) per Theorem 36",
            "board read at origin/main 719d99f; n cap 1000",
        ],
        revisit_if="A published or measured value c >= 3 for the Layer-code "
        "distance constant, or an explicit finite instance with "
        "HX/HZ and a gated distance.",
    )
    led.record_negative(
        "Nested Cartesian RG output is unreachable at n <= 1000",
        "kappa_phys = 4 t^2 w^2 d / s^(D-1) with t = 2 needs s >= 59 (seed bounds) "
        "or s >= 180 (uniform bounds) in D = 3; one nesting level then multiplies "
        "the layer volume by at least 4.2e10.",
        assumptions=[
            "Theorem 46 and Eq. 26 of arXiv:2612.02133 with seed t = 2",
            "Corollary 13 requires both contractions < 1",
        ],
        revisit_if="A construction that lowers kappa_phys by orders of magnitude, or a board cap far above n = 1000.",
    )
    led.record_negative(
        "No finite Layer code clears the board under the n <= 1000 cap, at any D",
        f"Using Eq. (254) of arXiv:2612.02151 as a lower bound on the qubit count "
        f"(N >= n[Ls^2 + (Ls-1)^2]) and the concatenation ceiling d <= d_in * Ls, "
        f"{cap['configurations']} configurations over every CSS board input and "
        f"D in 3..6 were packed to the cap: {cap['clearing_bar']} clear the bar. "
        f"The closest needs the realised distance to be "
        f"{cap['min_multiplier_needed']}x the concatenation distance.",
        assumptions=[
            "layer code realises C concatenated with a surface patch, so d <= d_in * Ls",
            "check weight bounded by 3(D-1) per Theorem 36",
            "n <= 1000 per verify/qldpc_verify.py MAX_N",
            "board read at origin/main 719d99f",
        ],
        revisit_if="A variant whose distance exceeds the concatenation "
        "distance d_in*Ls by more than 1.5x, or a larger n cap.",
    )
    led.record_verdict("not_run")
    led.end_experiment(empty_ok=True)
    write_summary(led.summary(), os.path.join(HERE, "summary.json"))
    print(f"layer cases={result['layer_cases']} clearing(c=1)={result['cases_clearing_bar_c1']}")
    for cst, v in result["sensitivity"].items():
        print(f"  c={cst}: {v['clears']} clear")
    for key, v in result["nesting_overhead"].items():
        print(f"  {key}: s>={v['s_min_for_contraction']}, layer volume >= {v['layer_volume_lower_bound']}")


if __name__ == "__main__":
    main()
