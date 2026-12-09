"""Compressed-layer probe (campaign layer-codes-2612-11822, addendum pass).

Question (the paper's own open one, SI SIV.7): does any both-side-amplified
layer-code realization with subquadratic size clear the weight-6/unrestricted
bar at n <= 700, where admissible() imposes no weight or distance cap?

Three levers probed here:
  1. s = 1.  The SI fixes s >= 2 only for check locality; the unrestricted
     cell does not need a layout, so s = 1 is admissible.  It quarters the
     output size (verified: [[4,2,2]] 224 -> 56) and shifts the reachable
     (n, d) points at fixed n budget.
  2. Exhaustive small bases.  All CSS code classes with 4 <= n <= 8 (kit
     census iterator, direct sums dropped), plus sampled connected bases at
     n in {9, 10, 11}: the mu >= 4 the ceiling argument needs would have to
     come from a base with d_in >= 4, and only an exhaustive sweep can say
     none exists.
  3. mu-maximizing orders (coprime interleaves + random), which the paper
     itself uses to raise mu (Shor: 1 -> 3).

For every (base, order, s) with n_out <= 700: d_lb = min((L_x+1)*mu_X,
L_z*mu_Z) against the weight-6/unrestricted bar.  Best-margin points are
built exactly and screened with the accelerated RIS search.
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
from census_css import _matrix_from_masks, iter_css_classes  # noqa: E402
from coordination import staging_dir  # noqa: E402
from layer_code import _piece_numbers, build_layer_code, gf2_rank  # noqa: E402
from search import screen  # noqa: E402

N_CAP = 700
S_VALUES = (1, 2)
SCREEN_TRIALS = 8000
SCREEN_TOP = 120


def tanner_connected(HX, HZ):
    n = HX.shape[1]
    adj = {}
    for row in list(HX) + list(HZ):
        cols = np.flatnonzero(row)
        for a in cols:
            for b in cols:
                if a != b:
                    adj.setdefault(int(a), set()).add(int(b))
    if not adj:
        return False
    seen = {min(adj)}
    stack = [min(adj)]
    while stack:
        v = stack.pop()
        for w in adj.get(v, ()):
            if w not in seen:
                seen.add(w)
                stack.append(w)
    return len(seen) == n


def census_bases():
    out = []
    for n in range(4, 9):
        for x_rows, z_rows, k in iter_css_classes(n, k_min=1):
            HX = _matrix_from_masks(x_rows, n)
            HZ = _matrix_from_masks(z_rows, n)
            if not tanner_connected(HX, HZ):
                continue
            out.append(((f"census-n{n}", {"n": n}), HX, HZ))
    return out


def sampled_bases(seed=11):
    from run_sweep import random_sparse_css

    rng = np.random.default_rng(seed)
    out = []
    count = 0
    for N in (9, 10, 11):
        for m_X in range(1, 5):
            for m_Z in range(1, 5):
                if N * (m_X + 1) * (m_Z + 1) > 260:
                    continue
                for HX, HZ in random_sparse_css(N, m_X, m_Z, 6, rng, tries=80):
                    count += 1
                    out.append(((f"sample-n{N}-{count}", {"n": N}), HX, HZ))
    return out


def out_size(HXo, HZo, s):
    N = HXo.shape[1]
    m_X, m_Z = HXo.shape[0], HZo.shape[0]
    L_x = s * (m_Z + 1)
    L_z = s * (m_X + 1)
    n = N * (L_x * (L_z - 1) + (L_x + 1) * L_z)
    for supp in [np.flatnonzero(r) for r in HZo]:
        W = s * int(supp[-1] - supp[0])
        n += W * (L_z - 1) + (W - 1) * L_z
    for supp in [np.flatnonzero(r) for r in HXo]:
        W = s * int(supp[-1] - supp[0])
        n += L_x * (W + 1) + (L_x + 1) * W
    return int(n)


def main():
    camp = load_campaign(os.path.join(HERE, "campaign.json"))
    led = Ledger(camp, journal=os.path.join(staging_dir(), "layer-probe-journal.jsonl"))
    led.start_experiment(
        "topological",
        seed=4,
        mode="novel_generation",
        params={
            "pass": "compressed_probe",
            "s_values": list(S_VALUES),
            "n_cap": N_CAP,
            "screen_trials": SCREEN_TRIALS,
            "screen_top": SCREEN_TOP,
        },
    )
    board = board_bar.load_board()
    t0 = time.time()

    pool = census_bases() + sampled_bases()
    print(f"pool: {len(pool)} connected bases (census n<=8 exhaustive + sampled n<=11)", flush=True)

    points = []
    for (bname, bparams), HX, HZ in pool:
        N = HX.shape[1]
        r = np.random.default_rng((N * 104729 + sum(map(ord, bname))) % (2**31))
        orders = [list(range(N)), list(reversed(range(N)))]
        for step in range(2, N):
            if np.gcd(step, N) == 1:
                orders.append([(i * step) % N for i in range(N)])
        for _ in range(6):
            o = list(range(N))
            r.shuffle(o)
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
                if n_out > N_CAP:
                    continue
                m_X, m_Z = HXo.shape[0], HZo.shape[0]
                L_x, L_z = s * (m_Z + 1), s * (m_X + 1)
                d_lb = min((L_x + 1) * mu_x, L_z * mu_z)
                bar6, _ = board_bar.bar(board, n_out, K, 6, "CSS")
                points.append(
                    {
                        "base": bname,
                        "order": order,
                        "s": s,
                        "n": n_out,
                        "k": K,
                        "mu": [mu_x, mu_z],
                        "d_lb": int(d_lb),
                        "bar": int(bar6),
                        "_HX": HX,
                        "_HZ": HZ,
                    }
                )
    print(
        f"{len(points)} in-cap (n<={N_CAP}) points; "
        f"{sum(p['d_lb'] >= p['bar'] for p in points)} clear the bar on the lower bound; "
        f"max d_lb {max((p['d_lb'] for p in points), default=0)} "
        f"({time.time() - t0:.0f}s)",
        flush=True,
    )

    ranked = sorted(points, key=lambda p: p["d_lb"] - p["bar"], reverse=True)
    picks, seen_fp, built = [], set(), []
    for p in ranked:
        if len(picks) >= SCREEN_TOP:
            break
        try:
            b = build_layer_code(p["_HX"], p["_HZ"], order=p["order"], s=p["s"])
        except Exception as e:  # noqa: BLE001
            print(f"  build failed {p['base']} s={p['s']}: {e}", flush=True)
            continue
        assert b["n"] == p["n"] and b["k"] == p["k"]
        fp = (b["HX"].tobytes(), b["HZ"].tobytes())
        if fp in seen_fp:
            continue
        seen_fp.add(fp)
        picks.append(p)
        built.append(b)
    # second pass: the strongest-distance points, independent of the margin
    for p in sorted(points, key=lambda q: -q["d_lb"]):
        if len(picks) >= SCREEN_TOP + 60 or len(picks) >= 2 * SCREEN_TOP:
            break
        try:
            b = build_layer_code(p["_HX"], p["_HZ"], order=p["order"], s=p["s"])
        except Exception:  # noqa: BLE001
            continue
        fp = (b["HX"].tobytes(), b["HZ"].tobytes())
        if fp in seen_fp:
            continue
        seen_fp.add(fp)
        picks.append(p)
        built.append(b)
    print(f"screening {len(picks)} best-margin builds at {SCREEN_TRIALS} trials", flush=True)
    audit = {}
    recs = screen(
        [
            (
                {
                    "base": p["base"],
                    "order": p["order"],
                    "s": p["s"],
                    "mu": p["mu"],
                    "d_lb": p["d_lb"],
                    "bar": p["bar"],
                },
                b["HX"].astype(np.int64),
                b["HZ"].astype(np.int64),
            )
            for p, b in zip(picks, built)
        ],
        min_k=1,
        min_d=2,
        trials=SCREEN_TRIALS,
        seed=3,
        backend="fast",
        workers=1,
        audit=audit,
        dominated="flag",
    )
    print(f"screen done: audit={audit}", flush=True)
    rows = []
    for rec in recs:
        spec = rec["spec"]
        row = {
            "base": spec["base"],
            "s": spec["s"],
            "n": rec["n"],
            "k": rec["k"],
            "mu": spec["mu"],
            "d_lb": spec["d_lb"],
            "bar": spec["bar"],
            "d_ris_ub": int(rec["d"]),
            "gap": int(spec["bar"] - rec["d"]),
            "dominated_by": rec.get("dominated_by"),
        }
        rows.append(row)
        led.record_screen(trials=SCREEN_TRIALS, d=int(rec["d"]), backend="fast", n=rec["n"], k=rec["k"])
        led.record_verdict("dominated" if rec.get("dominated_by") else "not_run")
    for p in points:
        led.record_screen(trials=1, d=int(p["d_lb"]), backend="structural", n=p["n"], k=p["k"])
        led.record_verdict("not_run")
    led.end_experiment(empty_ok=len(points) == 0)
    led.spend(walltime_hours=(time.time() - t0) / 3600.0, candidates_screened=len(points))
    best_gap = min((r["gap"] for r in rows), default=None)
    out = {
        "points": len(points),
        "clearing_lb": sum(p["d_lb"] >= p["bar"] for p in points),
        "max_d_lb": max((p["d_lb"] for p in points), default=0),
        "max_mu": [max((p["mu"][0] for p in points), default=0), max((p["mu"][1] for p in points), default=0)],
        "screened": len(rows),
        "best_gap": best_gap,
        "audit": audit,
        "rows": rows[:60],
        "top_points_margin": [{k: v for k, v in p.items() if not k.startswith("_")} for p in ranked[:40]],
        "top_points_dlb": [
            {k: v for k, v in p.items() if not k.startswith("_")} for p in sorted(points, key=lambda q: -q["d_lb"])[:40]
        ],
    }
    with open(os.path.join(HERE, "probe_results.json"), "w") as f:
        json.dump(out, f, indent=1)
    write_summary(led.summary(), os.path.join(HERE, "summary.json"))
    print(f"best gap (bar - RIS upper bound): {best_gap}", flush=True)
    for r in rows[:10]:
        print(
            f"  d_ub={r['d_ris_ub']} bar={r['bar']} gap={r['gap']} n={r['n']} k={r['k']} "
            f"mu={r['mu']} s={r['s']} {r['base']}",
            flush=True,
        )


if __name__ == "__main__":
    main()
