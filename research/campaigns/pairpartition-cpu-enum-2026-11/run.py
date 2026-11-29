#!/usr/bin/env python3
r"""Pair-partition and non-abelian LP enumeration at n <= 600 with a three-stage CPU screen (issue #6184).

Families:

* irregular 4 x 10 pair-partition CPM lifts over Z_m, m <= 60 (`pp_irregular.py`),
  from pairings whose exponent solution space does not force equal columns
  (`pairings-<template>.json`, found by `find_pairings.py`), with the
  no-4-cycle screen on both exponent arrays;
* non-abelian lifted products with 1 x 2 bases over the ZSZ groups
  (`research/kit/nonabelian_lp.py`), entry-weight profiles giving check
  weight 6 and 7.

Funnel, every stage on the gf2_fast accelerator:

1. ``--screen-trials`` (20,000) RIS samples per candidate at pair depth 8;
2. ``--mid-trials`` (200,000) at pair depth ``--pair-depth`` (32) on the survivors;
3. ``--deep-trials`` (2,000,000) at that depth, once per seed in ``--seeds``
   (11, 12), on the survivors of 2.

A candidate survives a stage when the lightest logical found is at least the
distance its cell needs to advance the board (`frontier.dominators` over the
board as the quick loader reads it) and at least the issue's floor (7, and 19
for the weight-8 pair-partition lifts). Survivors of stage 3 are packaged with
``research/kit/submit.make_submission`` (the deep witness replaces the
packaging search's witness on its side), staged with ``save_submission`` under
``coordination.unique_path``, and gated with ``coordination.gate_and_record``.
Nothing is submitted; the GPU pass resolves the survivors
(``gpu_manifest.json`` for ``verify/ris_gpu.py --campaign``).

Every screened candidate is an experiment of the campaign ledger, so
``./qldpc screened`` finds the family members and depths.

    uv run --extra research python research/campaigns/pairpartition-cpu-enum-2026-11/run.py \
        --out research/candidates/<run>/ --workers 14
"""

import argparse
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))
for _p in (
    _HERE,
    os.path.join(_ROOT, "research"),
    os.path.join(_ROOT, "research", "kit"),
    os.path.join(_ROOT, "verify"),
):
    if _p not in sys.path:
        sys.path.insert(0, _p)


import coordination  # noqa: E402
import does_it_advance as DIA  # noqa: E402
import frontier  # noqa: E402
import nonabelian_lp as NL  # noqa: E402
import pp_irregular as PP  # noqa: E402
import prescreen  # noqa: E402
import submit as SUB  # noqa: E402
from campaign import Ledger, load_campaign, write_summary  # noqa: E402
from css import compute_k  # noqa: E402
from surrogate import distance_rand_witness, lightest_logical  # noqa: E402

FLOOR = {"pair-partition-cpm": {"weight-8": 19, "weight-9": 7}, "lifted-product": 7}
LP_PROFILES = {
    "w6": (6, [[2, 2]], [[2, 2]]),
    "w7": (7, [[3, 1]], [[3, 1]]),
    "w8": (8, [[3, 2]], [[3, 2]]),
    "w9": (9, [[3, 3]], [[3, 3]]),
    "w9b": (9, [[3, 3]], [[3, 2]]),
}


# --- candidates ---------------------------------------------------------------


def pp_candidates(templates, m_values, pairings_dir, per_pairing, draws, seed, log):
    """Yield (spec, HX, HZ) for the pair-partition family."""
    if not m_values:
        return
    for template in templates:
        path = os.path.join(pairings_dir, f"pairings-{template}.json")
        if not os.path.exists(path):
            log(f"  no pairings file for {template} ({path}); skipping the template")
            continue
        pairings = json.load(open(path, encoding="utf-8"))[:per_pairing]
        log(
            f"  {template}: {len(pairings)} non-degenerate pairings, "
            f"m in {m_values[0]}..{m_values[-1]} ({len(m_values)} values)"
        )
        for m in m_values:
            for pi, pairing in enumerate(pairings):
                fixed = {
                    tuple(int(x) for x in key.split(",")): [tuple(p) for p in pairs]
                    for key, pairs in pairing["pairings"].items()
                }
                for di in range(draws):
                    got = PP.draw_with_pairings(template, m, fixed, seed=seed * 1_000_003 + m * 1009 + pi * 31 + di)
                    if got is None:
                        continue
                    spec, HX, HZ = got
                    spec["pairing_index"] = pi
                    spec["draw_index"] = di
                    yield spec, HX, HZ


def lp_candidates(count_per_profile, profiles, n_min, n_max, seed, log):
    """Yield (spec, HX, HZ) for the ZSZ lifted-product family, one entry-weight profile at a time."""
    orders = NL.zsz_params(max(2, n_min // 5), n_max // 5, l2_max=8)
    groups = [(f"ZSZ({l1},{l2},{q})", NL.zsz(l1, l2, q)) for (l1, l2, q) in orders]
    log(f"  lifted-product: {len(groups)} ZSZ groups with 5|G| in [{n_min}, {n_max}], profiles {profiles}")
    for name in profiles:
        w, A_w, B_w = LP_PROFILES[name]
        for raw, HX, HZ in NL.sample_nonabelian_lp(
            count_per_profile, groups=groups, A_w=A_w, B_w=B_w, seed=seed + 7919 * (w + len(name)), n_max=n_max
        ):
            spec = dict(raw, family="lifted-product", constructor="nonabelian_lp.rebuild", profile=name, target_w=w)
            yield spec, HX, HZ


def needed_d(board, n, k, w):
    """Return the smallest d at which [[n,k,d]] w=w is not dominated in its unrestricted cell."""
    for d in range(2, 200):
        cand = {
            "n": n,
            "k": k,
            "d": d,
            "w": w,
            "code_type": "CSS",
            "weight_class": DIA.weight_class(w),
            "locality_class": "unrestricted",
        }
        if not frontier.dominators(cand, board):
            return d
    return None


def floor_of(spec):
    fam = spec["family"]
    if fam == "pair-partition-cpm":
        return FLOOR[fam].get(spec["template"], 7)
    return FLOOR["lifted-product"]


# --- the screen ---------------------------------------------------------------


def _screen_one(job):
    """One accelerator search; module level so the pool can pickle it."""
    idx, spec, trials, seed, depth, threads = job
    HX, HZ = rebuild(spec)
    t0 = time.time()
    r = distance_rand_witness(HX, HZ, trials=trials, seed=seed, backend="fast", threads=threads, pair_depth=depth)
    weight = None if r.weight == float("inf") else int(r.weight)
    return idx, {
        "weight": weight,
        "side": r.side if r.side in ("X", "Z") else None,
        "support": [int(q) for q in r.support] if r.side in ("X", "Z") else [],
        "trials": trials,
        "seed": seed,
        "pair_depth": depth,
        "seconds": round(time.time() - t0, 1),
    }


def rebuild(spec):
    if spec["family"] == "pair-partition-cpm":
        return PP.build(spec)
    return NL.rebuild(spec)


def run_stage(name, cands, trials, seeds, depth, workers, threads, log):
    """Search every candidate at this budget with every seed; return {idx: best result}."""
    jobs = [(i, c["spec"], trials, s, depth, threads) for i, c in enumerate(cands) for s in seeds]
    best = {}
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for n_done, (idx, found) in enumerate(pool.map(_screen_one, jobs, chunksize=1), 1):
            cur = best.get(idx)
            lighter = found["weight"] is not None and (
                cur is None or cur["weight"] is None or found["weight"] < cur["weight"]
            )
            if cur is None or lighter:
                best[idx] = dict(found, seeds=sorted(set((cur or {}).get("seeds", []) + [found["seed"]])))
            else:
                cur["seeds"] = sorted(set(cur.get("seeds", []) + [found["seed"]]))
            if n_done % 50 == 0 or n_done == len(jobs):
                log(f"  {name}: {n_done}/{len(jobs)} searches, {time.time() - t0:.0f}s")
    return best


# --- main ---------------------------------------------------------------------


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", required=True, help="durable output directory (under research/candidates/)")
    ap.add_argument("--pairings-dir", default=_HERE, help="where pairings-<template>.json live")
    ap.add_argument("--templates", default="weight-8,weight-9")
    ap.add_argument("--m-min", type=int, default=7)
    ap.add_argument("--m-max", type=int, default=60)
    ap.add_argument("--per-pairing", type=int, default=5, help="pairings per template")
    ap.add_argument("--draws", type=int, default=3, help="exponent draws per (m, pairing)")
    ap.add_argument("--lp-per-w", type=int, default=500, help="ZSZ lifted products per check weight")
    ap.add_argument("--lp-profiles", default="w6,w7", help="entry-weight profiles: " + ",".join(LP_PROFILES))
    ap.add_argument("--n-min", type=int, default=60)
    ap.add_argument("--n-max", type=int, default=600)
    ap.add_argument("--screen-trials", type=int, default=20_000)
    ap.add_argument("--mid-trials", type=int, default=200_000)
    ap.add_argument("--deep-trials", type=int, default=2_000_000)
    ap.add_argument("--pair-depth", type=int, default=32)
    ap.add_argument("--seeds", type=int, nargs="+", default=[11, 12])
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    ap.add_argument("--deep-threads", type=int, default=1)
    ap.add_argument("--gen-seed", type=int, default=6184)
    ap.add_argument("--skip-gate", action="store_true")
    ap.add_argument("--max-candidates", type=int, default=0, help="cap the enumeration (smoke tests)")
    args = ap.parse_args(argv)
    os.makedirs(args.out, exist_ok=True)
    log_path = os.path.join(args.out, "run.log")

    def log(msg):
        print(msg, flush=True)
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(msg + "\n")

    camp = load_campaign(os.path.join(_HERE, "campaign.json"))
    led = Ledger(camp)
    board = DIA.load_board()
    index = prescreen.board_index()
    t_start = time.time()

    # stage 0: enumerate, dedup inside the batch and against the board, k and connectivity
    log("stage 0: enumeration")
    templates = [t for t in args.templates.split(",") if t]
    m_values = [m for m in range(args.m_min, args.m_max + 1) if args.n_min <= 10 * m <= args.n_max]
    seen = set()
    cands = []
    counts = {"generated": 0, "dup_batch": 0, "dup_board": 0, "k0": 0, "disconnected": 0, "kept": 0}
    gens = [
        pp_candidates(templates, m_values, args.pairings_dir, args.per_pairing, args.draws, args.gen_seed, log),
        lp_candidates(
            args.lp_per_w, [x for x in args.lp_profiles.split(",") if x], args.n_min, args.n_max, args.gen_seed, log
        ),
    ]
    for gen in gens:
        for spec, HX, HZ in gen:
            counts["generated"] += 1
            ident = prescreen.identity(HX, HZ)
            if ident["fingerprint"] in seen:
                counts["dup_batch"] += 1
                continue
            seen.add(ident["fingerprint"])
            hit = prescreen.lookup(ident, index)
            if hit["exact"]:
                counts["dup_board"] += 1
                continue
            k = compute_k(HX, HZ)
            if k < 1:
                counts["k0"] += 1
                continue
            if not prescreen.block_structure(HX, HZ)["connected"]:
                counts["disconnected"] += 1
                continue
            n = int(HX.shape[1])
            w = int(max(HX.sum(axis=1).max(), HZ.sum(axis=1).max()))
            need = max(floor_of(spec), needed_d(board, n, k, w) or 2)
            cands.append(
                {
                    "spec": spec,
                    "n": n,
                    "k": k,
                    "w": w,
                    "need": need,
                    "fingerprint": ident["fingerprint"],
                    "board_wl": hit["wl"],
                }
            )
            counts["kept"] += 1
            if args.max_candidates and counts["kept"] >= args.max_candidates:
                break
        if args.max_candidates and counts["kept"] >= args.max_candidates:
            break
    log(f"  {counts}")
    with open(os.path.join(args.out, "candidates.jsonl"), "w", encoding="utf-8") as f:
        for c in cands:
            f.write(json.dumps(c) + "\n")

    # stages 1 to 3
    stages = [
        ("screen", args.screen_trials, [args.seeds[0]], 8),
        ("mid", args.mid_trials, [args.seeds[0]], args.pair_depth),
        ("deep", args.deep_trials, args.seeds, args.pair_depth),
    ]
    alive = list(range(len(cands)))
    for name, trials, seeds, depth in stages:
        log(f"stage {name}: {len(alive)} candidates x {len(seeds)} seed(s) at {trials:,} trials, depth {depth}")
        sub = [cands[i] for i in alive]
        threads = args.deep_threads if name == "deep" else 1
        best = run_stage(name, sub, trials, seeds, depth, args.workers, threads, log)
        survivors = []
        for j, c in enumerate(sub):
            res = best[j]
            c.setdefault("stages", {})[name] = res
            lightest = res["weight"]
            c["lightest"] = lightest
            if lightest is None or lightest >= c["need"]:
                survivors.append(alive[j])
        log(f"  {name}: {len(survivors)} survive (lightest >= need)")
        alive = survivors
        with open(os.path.join(args.out, f"after-{name}.jsonl"), "w", encoding="utf-8") as f:
            for c in cands:
                if "stages" in c:
                    f.write(json.dumps(c) + "\n")

    # the ledger: one experiment per screened candidate, at the deepest depth it reached
    for c in cands:
        spec = c["spec"]
        fam = spec["family"]
        params = (
            {
                "template": spec["template"],
                "m": spec["m"],
                "pairing": spec.get("pairing_index"),
                "draw": spec.get("draw_index"),
            }
            if fam == "pair-partition-cpm"
            else {"group": spec["group"], "N": spec["N"], "w": spec.get("w"), "profile": spec.get("profile")}
        )
        deepest = max(c["stages"].items(), key=lambda kv: kv[1]["trials"])
        led.start_experiment(
            "other",
            seed=deepest[1]["seed"],
            params=dict(params, family=fam, n=c["n"], k=c["k"]),
            note=f"{fam} [[{c['n']},{c['k']},?]] w={c['w']}, needs d >= {c['need']}",
        )
        led.spend(candidates_screened=1, cpu_hours=round(sum(s["seconds"] for s in c["stages"].values()) / 3600, 4))
        led.record_screen(trials=deepest[1]["trials"], d=c.get("lightest"), backend="fast", n=c["n"], k=c["k"])
        c["ledger_verdict"] = "not_run"
        led.end_experiment(empty_ok=True)

    # stage 4: package, stage, gate the deep survivors
    staging = coordination.staging_dir()
    os.makedirs(staging, exist_ok=True)
    survivors_out = []
    for i in alive:
        c = cands[i]
        spec = c["spec"]
        HX, HZ = rebuild(spec)
        deep = c["stages"]["deep"]
        wx, xwit = lightest_logical(HX, HZ, trials=20_000, seed=args.seeds[0], pair_depth=10)
        wz, zwit = lightest_logical(HZ, HX, trials=20_000, seed=args.seeds[0] + 1, pair_depth=10)
        if deep["side"] == "X" and deep["weight"] is not None and deep["weight"] < wx:
            wx, xwit = deep["weight"], deep["support"]
        if deep["side"] == "Z" and deep["weight"] is not None and deep["weight"] < wz:
            wz, zwit = deep["weight"], deep["support"]
        if wx == float("inf") or wz == float("inf"):
            log(f"  survivor [[{c['n']},{c['k']}]]: no witness on one side; not staged")
            continue
        fam = spec["family"]
        construction = (
            f"Irregular pair-partition CPM CSS code (the pair-partition commutation rule of Okada-Kasai, "
            f"arXiv:2607.14091) on a 4 x 10 {spec['template']} template over Z_{spec['m']}; exponents from a "
            f"non-degenerate pairing, no equal block columns, no block 4-cycles; "
            f"enumerated by research/campaigns/pairpartition-cpu-enum-2026-11/run.py (issue #6184)"
            if fam == "pair-partition-cpm"
            else f"Non-abelian lifted product over F_2[{spec['group']}] with 1x2 bases A={spec['A']}, B={spec['B']} "
            f"(research/kit/nonabelian_lp.py), check weight {spec.get('w')}; enumerated by "
            f"research/campaigns/pairpartition-cpu-enum-2026-11/run.py (issue #6184)"
        )
        try:
            doc = SUB.make_submission(
                HX,
                HZ,
                name=f"[[{c['n']},{c['k']},{min(wx, wz)}]] {fam} (issue #6184 CPU survivor)",
                construction=construction,
                authors=["@vprusso"],
                family=fam,
                trials=args.deep_trials,
                seed=args.seeds[0],
                witnesses=(wx, list(xwit), wz, list(zwit)),
            )
        except Exception as exc:  # noqa: BLE001 - one bad package must not end the run
            log(f"  survivor [[{c['n']},{c['k']}]]: make_submission failed: {exc}")
            continue
        d = doc["distance"]["d"]
        path = coordination.unique_path(os.path.join(staging, f"{c['n']}-{c['k']}-{d}.json"), doc)
        recipe = {
            "constructor": spec["constructor"],
            "params": {k: v for k, v in spec.items() if k not in ("constructor", "family")},
            "library": "research/campaigns/pairpartition-cpu-enum-2026-11",
        }
        try:
            SUB.save_submission(doc, path, spec=recipe)
        except coordination.PreflightFailure as exc:
            log(f"  survivor [[{c['n']},{c['k']},{d}]]: preflight refused ({exc}); kept under rejected/")
            continue
        rec = {
            "spec": spec,
            "n": c["n"],
            "k": c["k"],
            "d": d,
            "w": c["w"],
            "need": c["need"],
            "stages": c["stages"],
            "staged": os.path.relpath(path, _ROOT),
            "witness_weights": {"X": wx, "Z": wz},
        }
        if not args.skip_gate:
            verdict = coordination.gate_and_record(path)
            nov = (verdict.get("gates") or {}).get("novelty") or {}
            rec["gate"] = {
                "passed": verdict.get("passed"),
                "board_advancing": nov.get("board_advancing"),
                "dominated_by": nov.get("dominated_by"),
                "refuted": (verdict.get("gates") or {}).get("distance", {}).get("refuted"),
            }
            log(
                f"  gated [[{c['n']},{c['k']},{d}]] w={c['w']} {fam}: passed={rec['gate']['passed']} "
                f"advancing={rec['gate']['board_advancing']}"
            )
            if verdict.get("passed"):
                led.start_experiment(
                    "other",
                    seed=args.seeds[0],
                    params={"family": fam, "n": c["n"], "k": c["k"], "d": d},
                    note="deep survivor gated",
                )
                led.record_verdict("passed")
                led.record_candidate(doc, verdict)
                led.end_experiment(empty_ok=True)
        survivors_out.append(rec)
    with open(os.path.join(args.out, "survivors.json"), "w", encoding="utf-8") as f:
        json.dump(survivors_out, f, indent=1)
    manifest = {
        "defaults": {"mode": "recover", "trials": 300_000_000, "seed": 51, "pair_depth": 24, "batch": 50_000},
        "output_dir": "receipts",
        "codes": [{"code": s["staged"], "id": f"{s['n']}-{s['k']}-{s['d']}", "target": s["d"]} for s in survivors_out],
    }
    with open(os.path.join(args.out, "gpu_manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=1)
    summary = led.summary(report=f"research/campaigns/{camp.id}/REPORT.md")
    write_summary(summary, os.path.join(args.out, "summary.json"))
    log(
        f"done in {time.time() - t_start:.0f}s: {len(cands)} screened, {len(alive)} deep survivors, "
        f"{len(survivors_out)} staged"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
