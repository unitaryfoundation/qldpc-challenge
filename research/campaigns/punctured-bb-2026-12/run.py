"""Punctured-BB campaign runner, from arXiv:2612.11514's construction.

Lane A is rate > 3/7 with target d = w; lane B is the undominated d = w points
below.

    uv run --extra research python research/campaigns/punctured-bb-2026-12/run.py \
        --lane A --draws 1200 --trials 2000 --seed 0

Screening: widening RIS ladder per candidate with the accelerator, min_d =
check weight w (the structural cap: a switched-off stabilizer is a weight-w
logical, so a screened reading below w is a true refutation). Survivors are
packaged with the kit and gated with the real ladder. Unattended run: nothing
is written to codes/, no commits, no PRs.
"""

import argparse
import json
import os
import random
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))
for _p in (os.path.join(_ROOT, "research", "kit"), os.path.join(_ROOT, "verify")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from campaign import Ledger, load_campaign, write_summary  # noqa: E402
from coordination import gate_and_record, staging_dir, unique_path  # noqa: E402
from css import compute_k  # noqa: E402
from punctured_bb import (  # noqa: E402
    build_punctured_bb,
    contiguous,
    coverage_ok,
    switched_off_witnesses,
    symmetric,
)
from rebuild import rebuild as rb  # noqa: E402
from search import screen  # noqa: E402
from submit import make_submission, save_submission  # noqa: E402

AUTHORS = ["@MathysRennela"]
MODEL = "GLM-5.3-Flash"

# (w, [(l, J, (m_lo, m_hi)), ...]). Lane A: J/l < 4/7 so the rate can clear
# 3/7; the paper found no d = w instance there. Lane B: the rate band
# 0.3-0.43 where the paper's own picks hold the cells, plus the weight-14
# band it skipped entirely.
LANE_A = {
    16: [
        (12, 6, (17, 25)),
        (14, 7, (17, 23)),
        (16, 8, (15, 21)),
        (15, 6, (15, 21)),
        (13, 6, (15, 23)),
        (12, 5, (19, 25)),
        (10, 5, (21, 29)),
        (9, 4, (27, 35)),
    ],
    18: [
        (12, 6, (15, 23)),
        (14, 7, (15, 21)),
        (16, 8, (13, 19)),
        (15, 6, (15, 21)),
        (13, 6, (15, 25)),
        (10, 5, (21, 33)),
        (9, 4, (27, 35)),
    ],
}
LANE_B = {
    10: [
        (9, 6, (13, 27)),
        (12, 8, (11, 23)),
        (15, 10, (9, 21)),
        (10, 6, (13, 25)),
        (8, 5, (15, 29)),
        (6, 4, (13, 25)),
        (10, 7, (15, 25)),
    ],
    12: [
        (9, 6, (13, 27)),
        (12, 8, (11, 23)),
        (15, 10, (9, 21)),
        (8, 5, (15, 29)),
        (6, 4, (15, 29)),
        (10, 6, (13, 25)),
        (12, 7, (13, 23)),
        (14, 8, (11, 23)),
    ],
    14: [
        (9, 6, (13, 25)),
        (12, 8, (11, 23)),
        (8, 5, (15, 27)),
        (10, 6, (13, 25)),
        (14, 9, (11, 23)),
        (6, 4, (15, 29)),
        (15, 10, (9, 21)),
    ],
    16: [
        (9, 6, (13, 25)),
        (12, 8, (11, 23)),
        (10, 6, (13, 23)),
        (12, 7, (13, 21)),
        (8, 5, (15, 25)),
        (15, 10, (9, 19)),
    ],
    18: [(9, 6, (13, 23)), (12, 8, (11, 21)), (10, 6, (13, 21)), (12, 7, (13, 19)), (8, 5, (15, 23))],
}


def draw_terms(rng, half, l, m):  # noqa: E741
    return [list(t) for t in rng.sample([(a, b) for a in range(l) for b in range(m)], half)]


def kept_pattern(rng, l, J):  # noqa: E741
    """Contiguous rows, or a symmetric pattern when l and J allow one."""
    if l % 2 == 0 and J % 2 == 0 and J >= 2 and rng.random() < 0.35:
        return symmetric(l, J, 2), "symmetric-p2"
    return contiguous(l, J), "contiguous"


def generator(lane, seed, w):
    rng = random.Random(seed * 1000 + w)
    grid = LANE_A if lane == "A" else LANE_B
    while True:
        l, J, (m_lo, m_hi) = rng.choice(grid[w])  # noqa: E741
        m = rng.randint(m_lo, m_hi)
        half = w // 2
        A_terms = draw_terms(rng, half, l, m)
        B_terms = draw_terms(rng, half, l, m)
        rows, pattern = kept_pattern(rng, l, J)
        if not coverage_ok(l, m, A_terms, B_terms, rows):
            continue
        try:
            HX, HZ = build_punctured_bb(l, m, A_terms, B_terms, rows)
        except ValueError:
            continue
        k = compute_k(HX, HZ)
        # Independent kept rows keep the d <= w cap argument exact
        # (every switched-off stabilizer is then a genuine weight-w logical).
        if k != 2 * (l - J) * m:
            continue
        params = {"l": l, "m": m, "A_terms": A_terms, "B_terms": B_terms, "kept_rows": rows}
        spec = {"family": "bivariate-bicycle", "constructor": "punctured_bb.build_punctured_bb", "params": params}
        yield spec, HX, HZ, {"w": w, "l": l, "J": J, "m": m, "pattern": pattern}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lane", required=True, choices=["A", "B"])
    ap.add_argument("--draws", type=int, default=1200)
    ap.add_argument("--trials", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--deadline-hours", type=float, default=6.0)
    ap.add_argument("--max-gate", type=int, default=6)
    args = ap.parse_args()
    deadline = time.time() + args.deadline_hours * 3600

    camp = load_campaign(os.path.join(_HERE, "campaign.json"))
    shelf = staging_dir()
    led = Ledger(
        camp,
        journal=os.path.join(shelf, "ledger.jsonl"),
        manifest=os.path.join(_HERE, "manifest.json"),
        params={
            "lane": args.lane,
            "draws": args.draws,
            "trials": args.trials,
            "seed": args.seed,
            "workers": args.workers,
        },
    )
    print(f"campaign {camp.id} lane {args.lane}: journal {os.path.relpath(led.journal, _ROOT)}")

    grid = LANE_A if args.lane == "A" else LANE_B
    survivors = []
    for w in sorted(grid):
        if time.time() > deadline:
            break
        led.start_experiment(
            "bivariate-bicycle",
            seed=args.seed,
            mode="novel_generation",
            params={"lane": args.lane, "w": w},
            note=f"lane {args.lane}, check weight {w}, min_d={w} (structural cap)",
        )
        audit = {}
        wanted = args.draws // len(grid)
        gen = generator(args.lane, args.seed, w)
        records = screen(
            ((spec, HX, HZ) for spec, HX, HZ, _ in (next(gen) for _ in range(wanted))),
            min_k=20,
            min_d=w,
            trials=args.trials,
            seed=args.seed + w,
            backend="fast",
            workers=args.workers,
            board="flag",
            dominated="drop",
            audit=audit,
            max_seconds=max(300, int((deadline - time.time()) * 0.5)),
        )
        spent = audit.get("candidates", wanted)
        led.spend(candidates_screened=spent)
        best = max((r["d"] for r in records), default=0)
        led.record_screen(trials=args.trials, d=best, backend="fast", n=None)
        print(
            f"  w={w}: screened {spent}, survivors {len(records)}, "
            f"best reading d<={best}, audit {json.dumps({k2: v2 for k2, v2 in audit.items() if k2 != 'trials_spent'})}"
        )
        for rec in records:
            rec["_w"] = w
        survivors.extend(records)
        led.record_verdict("not_run" if not records else "held")
        led.end_experiment()

    # Package and gate the survivors, best (most axes gained) first.
    from frontier import novelty
    from search import board_points

    rows = board_points()
    ranked = []
    for rec in survivors:
        cand = {
            "n": rec["n"],
            "k": rec["k"],
            "d": min(rec["d"], rec["_w"]),
            "w": rec["_w"],
            "code_type": "CSS",
            "weight_class": "weight-9plus",
            "locality_class": "unrestricted",
        }
        nov = novelty(cand, rows)
        ranked.append((len(nov["advances_by"]), rec["n"], rec, nov))
    ranked.sort(key=lambda t: (-t[0], t[1]))

    for _, _, rec, nov in ranked[: args.max_gate]:
        if time.time() > deadline:
            break
        spec = rec["spec"]
        HX, HZ = rb(spec["constructor"], spec["params"])
        n, k, w = rec["n"], rec["k"], rec["_w"]
        d = min(rec["d"], w)
        params = spec["params"]
        kept = params["kept_rows"]
        pattern = (
            "contiguous rows 0..%d" % (len(kept) - 1)
            if kept == list(range(len(kept)))
            else "symmetric pattern %s" % kept
        )
        xwit, zwit = switched_off_witnesses(
            params["l"], params["m"], params["A_terms"], params["B_terms"], kept, HX, HZ
        )
        if not (xwit and zwit):
            print(f"  skip [[{n},{k},{d}]] w={w}: no structural witness on a side")
            continue
        built_w = max(int(HX.sum(axis=1).max()), int(HZ.sum(axis=1).max()))
        print(f"  gate prep [[{n},{k},{d}]] rec_w={w} built_w={built_w} xwit={len(xwit)} zwit={len(zwit)}")
        if built_w != w or len(xwit) != w or len(zwit) != w:
            print("  skip: weight mismatch between record and rebuild")
            continue
        led.start_experiment(
            "bivariate-bicycle",
            seed=args.seed,
            mode="novel_generation",
            params={
                "lane": args.lane,
                "w": w,
                "gated": True,
                **{k2: v2 for k2, v2 in params.items() if k2 != "kept_rows"},
            },
            note=f"gate run for survivor [[{n},{k},{d}]] w={w}",
        )
        led.record_screen(trials=args.trials, d=rec["d"], backend="fast", n=n, k=k)
        doc = make_submission(
            HX,
            HZ,
            name=f"[[{n},{k},{d}]] punctured BB (arXiv:2612.11514 family), lane {args.lane}",
            construction=(
                "Punctured bivariate bicycle on Z_%d x Z_%d: A, B random %d-term "
                "pairs, %s; k = %d, cap d <= w = %d witnessed by switched-off "
                "stabilizers on both sides." % (params["l"], params["m"], len(params["A_terms"]), pattern, k, w)
            ),
            authors=AUTHORS,
            family="bivariate-bicycle",
            confidence="upper_bound",
            model=MODEL,
            witnesses=(w, xwit, w, zwit),
        )
        path = unique_path(os.path.join(shelf, f"{n}-{k}-{d}.json"), doc)
        save_submission(doc, path, spec=spec)
        verdict, _vpath = gate_and_record(path, restage_on_tighten=True)
        # The record on disk carries deep_verify and submittable (the gate's
        # passed and the ladder's verdict together); the returned verdict is
        # the gate's own. On a tighten, restage_on_tighten stages the
        # corrected candidate with the ladder's witness and re-checks its
        # novelty (issue #7441).
        record = json.load(open(_vpath))
        if record.get("submittable"):
            advancing = (verdict.get("gates", {}).get("novelty", {}) or {}).get("board_advancing")
            print(
                f"  gate [[{n},{k},{d}]] w={w}: passed=True board_advancing={advancing} "
                f"-> {os.path.relpath(path, _ROOT)}"
            )
            led.record_verdict("passed")
            led.record_candidate(doc, verdict)
        else:
            dv = record.get("deep_verify") or {}
            if dv.get("restaged_path"):
                print(
                    f"  ladder tightened [[{n},{k},{d}]] -> d<={dv.get('corrected_d')}; "
                    f"kit restaged at {os.path.relpath(dv['restaged_path'], _ROOT)}"
                )
                led.record_negative(
                    "ladder tightened the distance claim",
                    f"[[{n},{k},{d}]] w={w}: a weight-{(dv.get('witness') or {}).get('weight')} "
                    f"{(dv.get('witness') or {}).get('side')}-logical corrects the claim to "
                    f"d<={dv.get('corrected_d')}; re-staged with the witness embedded",
                )
                led.record_verdict("refuted")
                led.end_experiment()
                doc = json.load(open(dv["restaged_path"]))
                d = int(dv["corrected_d"])
                led.start_experiment(
                    "bivariate-bicycle",
                    seed=args.seed,
                    mode="novel_generation",
                    params={
                        "lane": args.lane,
                        "w": w,
                        "gated": True,
                        "restage": True,
                        **{k2: v2 for k2, v2 in params.items() if k2 != "kept_rows"},
                    },
                    note=f"re-staged at corrected d={d} with the ladder's witness",
                )
                led.record_screen(trials=args.trials, d=d, backend="fast", n=n, k=k)
                t_verdict = json.load(open(dv["restaged_verdict_path"]))
                advancing = dv.get("restaged_board_advancing")
                print(f"  gate [[{n},{k},{d}]] w={w}: restage board_advancing={advancing}")
                led.record_verdict("passed")
                led.record_candidate(doc, t_verdict)
            else:
                labels = "; ".join(verdict.get("labels") or [])
                print(f"  gate [[{n},{k},{d}]] w={w}: not submittable ({labels or 'ladder tightened'})")
                led.record_verdict("duplicate" if "duplicate" in labels.lower() else "refuted")
                led.record_negative("gate rejected", labels or json.dumps(dv)[:400])
        led.end_experiment()

    fired = led.stop_reason()
    print(f"stopped by: {fired}" if fired else "no stopping condition fired")
    summary = led.summary()
    write_summary(summary, os.path.join(_HERE, "summary.json"))
    print(f"summary -> research/campaigns/{camp.id}/summary.json")
    return summary


if __name__ == "__main__":
    main()
