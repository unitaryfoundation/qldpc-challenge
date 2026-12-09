"""Second pass: RIS upper bounds on the highest-d_lb layer-code candidates.

The first sweep ranked candidates by margin (d_lb - bar), which favors small
n. This pass ranks by d_lb itself -- the points with the highest true-distance
potential -- and screens the top ones, so the negative result carries honest
upper bounds for the strongest outputs rather than only for the closest ones.
"""

from __future__ import annotations

import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path[:0] = [
    HERE,
    os.path.join(ROOT, "research", "kit"),
    os.path.join(ROOT, "verify"),
    ROOT,
    os.path.join(ROOT, "research"),
]

import board_bar  # noqa: E402
from campaign import Ledger, load_campaign, write_summary  # noqa: E402
from coordination import staging_dir  # noqa: E402
from layer_code import build_layer_code  # noqa: E402
from search import screen  # noqa: E402

SCREEN_TRIALS = 20000
TOP = 60


def main():
    camp = load_campaign(os.path.join(HERE, "campaign.json"))
    led = Ledger(camp, journal=os.path.join(staging_dir(), "layer-codes-journal.jsonl"))
    led.start_experiment(
        "topological",
        seed=1,
        mode="novel_generation",
        params={"pass": "d_lb_ranked_screen", "screen_trials": SCREEN_TRIALS, "top": TOP},
    )
    board = board_bar.load_board()

    from layer_code import _piece_numbers, gf2_rank
    from run_sweep import N_OUT_CAP, S_VALUES, base_pool, out_size

    points = []
    for (bname, _), HX, HZ in base_pool(seed=0):
        N = HX.shape[1]
        rng = np.random.default_rng(abs(hash(bname)) % (2**31))
        orders = [list(range(N)), list(reversed(range(N)))]
        for step in range(2, N):
            if np.gcd(step, N) == 1:
                orders.append([(i * step) % N for i in range(N)])
        for _ in range(8):
            o = list(range(N))
            rng.shuffle(o)
            orders.append(o)
        for order in orders:
            HXo, HZo = HX[:, order], HZ[:, order]
            K = N - gf2_rank(HXo.astype(np.int64)) - gf2_rank(HZo.astype(np.int64))
            if K < 1:
                continue
            mu_x, mu_z = _piece_numbers(HXo, HZo, K)
            if mu_x is None:
                continue
            for s in S_VALUES:
                n_out = out_size(HXo, HZo, s)
                if n_out > N_OUT_CAP:
                    continue
                m_X, m_Z = HXo.shape[0], HZo.shape[0]
                L_x, L_z = s * (m_Z + 1), s * (m_X + 1)
                d_lb = min((L_x + 1) * mu_x, L_z * mu_z)
                points.append(
                    {
                        "base": bname,
                        "order": order,
                        "s": s,
                        "n": n_out,
                        "k": K,
                        "mu": [mu_x, mu_z],
                        "d_lb": int(d_lb),
                        "_HX": HX,
                        "_HZ": HZ,
                    }
                )
    points.sort(key=lambda r: -r["d_lb"])
    picks = points[:TOP]
    print(f"{len(points)} in-cap points; screening top {TOP} by d_lb (max d_lb {picks[0]['d_lb']})", flush=True)

    cands, seen = [], set()
    for rec in picks:
        built = build_layer_code(rec["_HX"], rec["_HZ"], order=rec["order"], s=rec["s"])
        assert built["n"] == rec["n"] and built["k"] == rec["k"]
        fp = (built["HX"].tobytes(), built["HZ"].tobytes())
        if fp in seen:
            continue
        seen.add(fp)
        bar, _ = board_bar.bar(board, rec["n"], rec["k"], 6, "CSS")
        rec["bar"] = int(bar)
        cands.append(
            (
                {
                    "base": rec["base"],
                    "order": rec["order"],
                    "s": rec["s"],
                    "mu": rec["mu"],
                    "d_lb": rec["d_lb"],
                    "bar": rec["bar"],
                },
                built["HX"].astype(np.int64),
                built["HZ"].astype(np.int64),
            )
        )
    audit = {}
    t0 = time.time()
    recs = screen(
        cands, min_k=1, min_d=2, trials=SCREEN_TRIALS, seed=2, backend="fast", workers=1, audit=audit, dominated="flag"
    )
    print(f"screened {len(cands)} in {time.time() - t0:.0f}s; audit={audit}", flush=True)
    rows = []
    for r in recs:
        spec = r["spec"]
        row = {
            "base": spec["base"],
            "s": spec["s"],
            "n": r["n"],
            "k": r["k"],
            "mu": spec["mu"],
            "d_lb": spec["d_lb"],
            "bar": spec["bar"],
            "d_ris_ub": int(r["d"]),
            "dominated_by": r.get("dominated_by"),
            "board_wl": r.get("board_wl"),
            "gap": int(spec["bar"] - r["d"]),
        }
        rows.append(row)
        led.record_screen(trials=SCREEN_TRIALS, d=int(r["d"]), backend="fast", n=r["n"], k=r["k"])
        led.record_verdict("dominated" if r.get("dominated_by") else "not_run")
    led.end_experiment()
    best_gap = min((r["gap"] for r in rows), default=None)
    print(f"best gap (bar - RIS upper bound) over the strongest candidates: {best_gap}", flush=True)
    out = {"rows": rows, "audit": audit, "best_gap": best_gap}
    with open(os.path.join(HERE, "pass2_results.json"), "w") as f:
        json.dump(out, f, indent=1)
    write_summary(led.summary(), os.path.join(HERE, "summary.json"))
    for r in rows[:12]:
        print(
            f"  d_ub={r['d_ris_ub']} bar={r['bar']} gap={r['gap']} n={r['n']} k={r['k']} "
            f"mu={r['mu']} s={r['s']} {r['base']}",
            flush=True,
        )


if __name__ == "__main__":
    main()
