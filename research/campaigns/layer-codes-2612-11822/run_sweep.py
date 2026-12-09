"""Layer-code construction sweep at the n<=1000 cap (campaign layer-codes-2612-11822).

For each small CSS base code and each candidate qubit order, the explicit
two-sheet realization of arXiv:2612.11822 SI.1 is evaluated at spacings
s in {2, 3, 4}:

  n_out    computed from the closed-form sheet counts (only exact builds with
           n_out <= 1000 are materialized),
  k_out    = K_in,
  d_lb     = min((L_x+1)*mu_X, L_z*mu_Z)  (Theorem "Distance of the explicit
           realization" + "Piece number" bound; a true lower bound),
  bar      = research/board_bar.py's per-(n,k,6) board bar.

Candidates with d_lb within MARGIN of the bar are built exactly and screened
with the accelerated RIS search (an upper bound); anything whose upper bound
still reaches the bar is staged for the gate.

Ledger rows: one experiment per base-code family, one screen row per built
candidate, verdicts "not_run" for dominated drops.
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
from coordination import staging_dir, unique_path  # noqa: E402
from layer_code import _piece_numbers, build_layer_code, gf2_rank  # noqa: E402
from search import screen  # noqa: E402
from submit import make_submission, save_submission  # noqa: E402

MARGIN = 40  # screen candidates within this margin of the bar (best-first cap below)
SCREEN_TOP = 150  # build+screen at most this many best-margin candidates
S_VALUES = (2, 3, 4)
N_OUT_CAP = 1000  # verify/qldpc_verify.py MAX_N
ORDERS_PER_BASE = 8  # random orders beyond identity/reverse
SCREEN_TRIALS = 8000

CAMPAIGN_ID = "layer-codes-2612-11822"


# ---------------------------------------------------------------------------
# base code pool


def paper_inputs():
    def m(rows):
        return np.array(rows, dtype=np.uint8)

    out = []
    out.append((("paper-422", {}), m([[1, 1, 1, 1]]), m([[1, 1, 1, 1]])))
    out.append((("paper-642", {}), m([[1] * 6]), m([[1] * 6])))
    out.append((("paper-412", {}), m([[1, 1, 0, 0], [0, 0, 1, 1]]), m([[1, 1, 1, 1]])))
    steane = [[1, 0, 1, 0, 1, 0, 1], [0, 1, 1, 0, 0, 1, 1], [0, 0, 0, 1, 1, 1, 1]]
    out.append((("paper-steane", {}), m(steane), m(steane)))
    shor_x = [[1, 1, 1, 1, 1, 1, 0, 0, 0], [0, 0, 0, 1, 1, 1, 1, 1, 1]]
    shor_z = [
        [1, 1, 0, 0, 0, 0, 0, 0, 0],
        [0, 1, 1, 0, 0, 0, 0, 0, 0],
        [0, 0, 0, 1, 1, 0, 0, 0, 0],
        [0, 0, 0, 0, 1, 1, 0, 0, 0],
        [0, 0, 0, 0, 0, 0, 1, 1, 0],
        [0, 0, 0, 0, 0, 0, 0, 1, 1],
    ]
    out.append((("paper-shor", {}), m(shor_x), m(shor_z)))
    out.append((("paper-rep3", {}), m([[1, 1, 0], [0, 1, 1]]), m([[1, 1, 0], [0, 1, 1]])))
    return out


def random_sparse_css(N, m_X, m_Z, w_max, rng, tries=400):
    """Random CSS codes for the base pool.

    HZ takes random rows of weight 2..w_max; HX rows are sampled from the
    left kernel of HZ with weight 2..w_max.  Yields (HX, HZ) with
    k = N - rank HX - rank HZ >= 1 and full ranks.
    """
    seen = set()
    out = []
    for _ in range(tries):
        HZ = np.zeros((m_Z, N), dtype=np.uint8)
        for r in range(m_Z):
            w = rng.integers(2, min(w_max, N) + 1)
            cols = rng.choice(N, size=w, replace=False)
            HZ[r, cols] = 1
        if gf2_rank(HZ.astype(np.int64)) < m_Z:
            continue
        # left kernel of HZ: vectors y with y @ HZ.T = 0  <=>  HZ @ y = 0
        ech = _kernel_basis(HZ)  # rows = basis of ker(HZ) as a map on column vectors
        if ech is None or len(ech) == 0:
            continue
        dim = len(ech)
        HX_rows = []
        want_rank = min(m_X, dim)
        for _ in range(4 * m_X + 8):
            if len(HX_rows) >= want_rank:
                break
            v = np.zeros(N, dtype=np.uint8)
            # sparse combination of kernel basis rows
            k_terms = rng.integers(1, min(3, dim) + 1)
            for b in rng.choice(dim, size=k_terms, replace=False):
                v ^= ech[b]
            w = int(v.sum())
            if 2 <= w <= w_max:
                HX_rows.append(v)
        if not HX_rows:
            continue
        HX = np.array(HX_rows, dtype=np.uint8)
        r = gf2_rank(HX.astype(np.int64))
        if r < want_rank or r != len(HX_rows):
            continue
        k = N - r - gf2_rank(HZ.astype(np.int64))
        if k < 1:
            continue
        key = (HX.tobytes(), HZ.tobytes())
        if key in seen:
            continue
        seen.add(key)
        out.append((HX, HZ))
    return out


def _kernel_basis(H):
    """Basis (rows) of the kernel of H over GF(2) (vectors v with H v = 0)."""
    m = H.copy() % 2
    rows, cols = m.shape
    # forward elimination recording pivots
    pivots = []
    r = 0
    for c in range(cols):
        piv = None
        for i in range(r, rows):
            if m[i, c]:
                piv = i
                break
        if piv is None:
            continue
        m[[r, piv]] = m[[piv, r]]
        for i in range(rows):
            if i != r and m[i, c]:
                m[i] ^= m[r]
        pivots.append((c, r))
        r += 1
        if r == rows:
            break
    free = [c for c in range(cols) if c not in {p[0] for p in pivots}]
    basis = []
    for f in free:
        v = np.zeros(cols, dtype=np.uint8)
        v[f] = 1
        for c, rr in pivots:
            if m[rr, f]:
                v[c] = 1
        basis.append(v)
    return basis


def base_pool(seed=0):
    rng = np.random.default_rng(seed)
    out = list(paper_inputs())
    count = 0
    for N in (6, 8, 10, 12):
        for m_X in range(1, 5):
            for m_Z in range(1, 5):
                if N * (m_X + 1) * (m_Z + 1) > 90:
                    continue
                for HX, HZ in random_sparse_css(N, m_X, m_Z, 6, rng, tries=60):
                    count += 1
                    out.append(((f"random-N{N}-mx{m_X}-mz{m_Z}-{count}", {}), HX, HZ))
    return out


# ---------------------------------------------------------------------------
# sizes without building


def out_size(HXo, HZo, s):
    """Exact output qubit count for the ordered input at spacing s."""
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


# ---------------------------------------------------------------------------


def main():
    camp = load_campaign(os.path.join(HERE, "campaign.json"))
    led = Ledger(camp, journal=os.path.join(staging_dir(), "layer-codes-journal.jsonl"))
    board = board_bar.load_board()
    t0 = time.time()
    audit = {}
    records = []
    best = []
    built_map = {}
    survivors = []

    pool = base_pool(seed=0)
    print(f"base pool: {len(pool)} bases", flush=True)

    led.start_experiment(
        "topological",
        seed=0,
        mode="novel_generation",
        params={
            "constructor": "layer_code.build_layer_code (arXiv:2612.11822 SI.1)",
            "screen_trials": SCREEN_TRIALS,
            "orders_per_base": ORDERS_PER_BASE,
            "margin": MARGIN,
            "screen_top": SCREEN_TOP,
        },
    )
    audit = {}

    for bi, ((bname, bparams), HX, HZ) in enumerate(pool):
        rng = np.random.default_rng(abs(hash(bname)) % (2**31))
        orders = [list(range(HX.shape[1])), list(reversed(range(HX.shape[1])))]
        N0 = HX.shape[1]
        for step in range(2, N0):  # multiplicative interleaves (mu-boosting)
            if np.gcd(step, N0) == 1:
                orders.append([(i * step) % N0 for i in range(N0)])
        for _ in range(ORDERS_PER_BASE):
            o = list(range(HX.shape[1]))
            rng.shuffle(o)
            orders.append(o)
        N = HX.shape[1]
        for order in orders:
            HXo = HX[:, order]
            HZo = HZ[:, order]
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
                bar, who = board_bar.bar(board, n_out, K, 6, "CSS")
                rec = {
                    "base": bname,
                    "order": order,
                    "s": s,
                    "n": n_out,
                    "k": K,
                    "mu": [mu_x, mu_z],
                    "d_lb": int(d_lb),
                    "bar": int(bar),
                    "bar_setter": who[0] if who else None,
                    "clears_lb": bool(d_lb >= bar),
                }
                rec["_HX"], rec["_HZ"] = HX, HZ
                records.append(rec)
                led.record_screen(trials=1, d=int(d_lb), backend="mu_bound", n=n_out, k=K)
                led.record_verdict("not_run")
    # pick the best-margin points for an exact build + accelerated screen
    ranked = sorted(records, key=lambda r: r["d_lb"] - r["bar"], reverse=True)
    picks = [r for r in ranked[:SCREEN_TOP]]
    for rec in picks:
        try:
            built = build_layer_code(rec["_HX"], rec["_HZ"], order=rec["order"], s=rec["s"])
        except Exception as e:  # noqa: BLE001
            print(f"  build failed {rec['base']} s={rec['s']}: {e}", flush=True)
            continue
        assert built["n"] == rec["n"] and built["k"] == rec["k"], (built["n"], rec["n"])
        built_map[id(rec)] = built
        best.append(rec)

    print(
        f"evaluated {len(records)} (base, order, s) points; "
        f"{sum(r['clears_lb'] for r in records)} clear the bar on the lower bound; "
        f"best margin {ranked[0]['d_lb'] - ranked[0]['bar'] if ranked else None}; "
        f"building+screening top {len(best)} "
        f"({time.time() - t0:.0f}s)",
        flush=True,
    )

    # exact build + accelerated screen
    cands = []
    for rec in best:
        built = built_map[id(rec)]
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
    # dedupe identical outputs
    seen_fp = set()
    uniq = []
    for spec, hx, hz in cands:
        fp = (hx.tobytes(), hz.tobytes())
        if fp in seen_fp:
            continue
        seen_fp.add(fp)
        uniq.append((spec, hx, hz))
    print(f"screening {len(uniq)} built candidates at {SCREEN_TRIALS} trials", flush=True)
    recs = screen(
        uniq,
        min_k=1,
        min_d=2,
        trials=SCREEN_TRIALS,
        seed=1,
        backend="fast",
        verbose=False,
        workers=1,
        audit=audit,
        progress=200,
        dominated="flag",
    )
    print(f"screen done: {len(recs)} records; audit={audit}", flush=True)
    for r in recs:
        spec = r["spec"]
        bar = spec["bar"]
        r["bar"] = bar
        r["d_lb"] = spec["d_lb"]
        r["clears_ub"] = bool(r["d"] >= bar)
        r["mu"] = spec["mu"]
        led.record_screen(trials=SCREEN_TRIALS, d=int(r["d"]), backend="fast", n=r["n"], k=r["k"])
        if r.get("dominated_by"):
            led.record_verdict("dominated")
        elif r["d"] >= bar:
            led.record_verdict("not_run")  # gate pending; survivor below
            survivors.append(r)
        else:
            led.record_verdict("not_run")
    # close the experiment
    led.end_experiment()

    # stage survivors (upper bound still at/above the bar)
    pool_by_name = {name: (HX, HZ) for (name, _), HX, HZ in pool}
    for r in survivors:
        spec = r["spec"]
        HXb, HZb = pool_by_name[spec["base"]]
        built = build_layer_code(HXb, HZb, order=spec["order"], s=spec["s"])
        d = r["d"]
        doc = make_submission(
            built["HX"],
            built["HZ"],
            name=f"[[{built['n']},{built['k']},{d}]] layer code (base {spec['base']}, s={spec['s']})",
            construction=(
                "Explicit two-sheet layer-code realization of the Williamson-Baspin "
                "layer code construction (arXiv:2309.16503), following arXiv:2612.11822 "
                "SI.1: sheets of edge surface codes on lattice planes "
                f"(L_x={built['L_x']}, L_z={built['L_z']}, spacing s={spec['s']}) joined "
                "by junction and wall rules determined by the Tanner graph of the CSS "
                f"base code {spec['base']}; qubit order {spec['order']}."
            ),
            authors=["@mathys"],
            family="topological",
            confidence="upper_bound",
            witness=r.get("witness"),
            trials=SCREEN_TRIALS,
        )
        path = unique_path(f"{staging_dir()}/{built['n']}-{built['k']}-{d}.json", doc)
        save_submission(doc, path)
        print(f"staged survivor: {path}", flush=True)
        r["staged"] = path

    summary_in = {
        "records": len(records),
        "clearing_lower_bound": sum(r["clears_lb"] for r in records),
        "screened": len(uniq),
        "survivors": len(survivors),
        "audit": audit,
    }
    led.spend(walltime_hours=(time.time() - t0) / 3600.0, candidates_screened=len(uniq) + len(records))
    out = {
        "summary_in": summary_in,
        "records_top": sorted(
            ({k: v for k, v in r.items() if not k.startswith("_")} for r in records),
            key=lambda r: -(r["d_lb"] - r["bar"]),
        )[:40],
        "survivors": [{k: v for k, v in r.items() if k != "witness"} for r in survivors],
        "best_d_lb_minus_bar": max((r["d_lb"] - r["bar"] for r in records), default=None),
    }
    with open(os.path.join(HERE, "sweep_results.json"), "w") as f:
        json.dump(out, f, indent=1)
    write_summary(led.summary(), os.path.join(HERE, "summary.json"))
    print("ledger summary written", flush=True)
    for r in out["records_top"][:15]:
        print(
            f"  best-margin: base={r['base']} s={r['s']} n={r['n']} k={r['k']} "
            f"mu={r['mu']} d_lb={r['d_lb']} bar={r['bar']} "
            f"margin={r['d_lb'] - r['bar']}",
            flush=True,
        )


if __name__ == "__main__":
    main()
