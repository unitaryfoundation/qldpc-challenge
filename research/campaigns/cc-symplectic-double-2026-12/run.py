r"""Runner for cc-symplectic-double-2026-12: X-SYMPLECTIC-DOUBLE off the stabilizer board.

The two cross-sort rules of code-calculus line ``stdStab-1`` are admitted and
contract-proved (``spec/OPERATIONAL_SEMANTICS.md`` section 4.101.2 of the pinned
v0.4.0 checkout); this runner drives the doubling half. It walks every
stabilizer entry on the board whose doubled child stays inside the blocklength
cap (n <= 700, or n <= 1000 at check weight <= 8 and distance <= 40) and at
check weight at most 32, applies ``X-SYMPLECTIC-DOUBLE`` through
``machine.symplectic_calculus``, transports the parent's Pauli ledger with
``SymplecticLedger.double``, and screens each child against the board with
``research/kit/frontier.py``. Every child at distance 3 or more that advances
its cell goes through the trusted gate (``research/kit/coordination.py
gate_and_record``) and is staged under ``research/candidates/`` for a human.

The transported ledger is an upper bound, not the child's distance: on this
board it reads 18 where the child's distance is 14. So each child is also read
with the kit's RIS search (``verify/heuristic_distance.py::ris_min_logical``) on
its own checks, and the tighter of the two per-side witnesses is what the
staged document claims. That claim is still an upper bound, and the gate's own
refutation (``--gate-trials``, 20,000 by default) is the only thing that decides
a find: a child whose RIS reading is loose is refuted there. Nothing this script
reads from
code-calculus is a distance claim, no file under ``verify/`` is touched, nothing
is written to ``codes/``, and nothing is committed or submitted.

    CODE_CALCULUS_PATH=<v0.4.0 checkout> python research/campaigns/cc-symplectic-double-2026-12/run.py \
        [--limit N] [--gate-cap N] [--screen-trials N] [--dry-run] [--out DIR]
"""

import argparse
import json
import multiprocessing as mp
import os
import sys
import time
import traceback

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))
for _p in (os.path.join(_ROOT, "research", "kit"), os.path.join(_ROOT, "verify")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import calculus_bridge as bridge  # noqa: E402
from campaign import Ledger, load_campaign, write_manifest, write_summary  # noqa: E402
from coordination import PreflightFailure, gate_and_record, staging_dir, unique_path  # noqa: E402
from frontier import novelty, weight_class  # noqa: E402
from search import board_points  # noqa: E402

CODE_CALCULUS_RELEASE = "0.4"  # the code-calculus consumer line this script was checked against (issue #7551)
import calculus_bridge  # noqa: E402

# fails fast on a missing or other-line checkout (CODE_CALCULUS_PATH names it)
CALCULUS = calculus_bridge.require(CODE_CALCULUS_RELEASE)

import heuristic_distance as hd  # noqa: E402
from machine.challenge_gate import candidate_document  # noqa: E402
from machine.symplectic_calculus import SymplecticLedger, SymplecticState  # noqa: E402

CAMPAIGN_ID = "cc-symplectic-double-2026-12"
MODEL = "Hy 4 Flash"
HARNESS = "opencode"
AUTHORS = ["@mathysrennela"]
FAMILY = "other"
CODES = os.path.join(_ROOT, "codes")
BOARD_COMMIT = "65feb98c03097b4deeceb1e57f4860793ec5a03c"
MAX_CHILD_WEIGHT = 32
MAX_CHILD_N = 1000
BASE_MAX_N = 700
EXT_MAX_WEIGHT = 8
EXT_MAX_D = 40
MIN_GATE_D = 3
DEFAULT_SCREEN_TRIALS = 4000
DEFAULT_GATE_TRIALS = 20000
TOOL = "code-calculus v0.4.0 machine.symplectic_calculus X-SYMPLECTIC-DOUBLE + verify/heuristic_distance.py RIS"


def check_weight(doc):
    """Return the heaviest check of a challenge document, counted as the board counts it."""
    checks = doc.get("checks") or {}
    if doc.get("code_type") == "stabilizer":
        return max((len(set(g.get("X", [])) | set(g.get("Z", []))) for g in checks.get("S", [])), default=0)
    return max((len(s) for key in ("X", "Z") for s in checks.get(key, [])), default=0)


def candidate_row(doc, w):
    """Return the row ``frontier.novelty`` compares, from a packaged child document."""
    return {
        "n": int(doc["n"]),
        "k": int(doc["k"]),
        "d": int(doc["distance"]["d"]),
        "w": int(w),
        "code_type": doc.get("code_type", "CSS"),
        "weight_class": weight_class(int(w)),
        "locality_class": "unrestricted",
    }


def checks_matrix(rows, n):
    """Return the GF(2) matrix of a challenge check list, one row per check."""
    A = np.zeros((len(rows), n), dtype=np.int8)
    for i, row in enumerate(rows):
        for q in row:
            A[i, q] = 1
    return A


def tighten_css(child, trials, seed):
    """Return ``child`` with its transported distance claim tightened by a RIS screen.

    ``candidate_document`` writes the lightest witness the transported parent
    ledger holds. That is an upper bound on each side but often a loose one, so
    the child's own checks are read with ``ris_min_logical`` and the lighter
    witness is kept. Both readings are upper bounds; the gate refutes a claim
    that either left loose. A side RIS reads nothing on is left as transported.
    """
    n = int(child["n"])
    checks = child["checks"]
    mats = {"X": checks_matrix(checks["X"], n), "Z": checks_matrix(checks["Z"], n)}
    distance = dict(child["distance"])
    for side, other in (("X", "Z"), ("Z", "X")):
        found, witness = hd.ris_min_logical(mats[side], mats[other], trials, seed + (side == "Z"))
        if found is not None and int(found) < int(distance[side]["value"]):
            distance[side] = {
                "value": int(found),
                "confidence": "upper_bound",
                "witness": sorted(int(q) for q in np.nonzero(witness)[0]),
            }
    distance["d"] = min(int(distance["X"]["value"]), int(distance["Z"]["value"]))
    return dict(child, distance=distance)


def load_parents(codes_dir, max_child_weight, max_child_n):
    """Stabilizer entries whose doubled child stays inside the declared box."""
    out = []
    for name in sorted(os.listdir(codes_dir)):
        if not name.endswith(".json"):
            continue
        with open(os.path.join(codes_dir, name), encoding="utf-8") as fh:
            doc = json.load(fh)
        if doc.get("code_type") != "stabilizer" or "checks" not in doc:
            continue
        if "P" not in (doc.get("distance") or {}):
            continue
        w = check_weight(doc)
        child_n, child_w = 2 * int(doc["n"]), 2 * w
        if child_w > max_child_weight or child_n > max_child_n:
            continue
        if child_n > BASE_MAX_N and child_w > EXT_MAX_WEIGHT:
            continue
        out.append((name[: -len(".json")], doc, w))
    return out


def admissible(n, w, d):
    """Return whether ``(n, w, d)`` sits inside the verifier's blocklength contract."""
    if n <= BASE_MAX_N:
        return True
    return n <= MAX_CHILD_N and w <= EXT_MAX_WEIGHT and d <= EXT_MAX_D


def apply_double(doc, trials, seed):
    """Return ``(child_document, child_weight)`` for one stabilizer parent, or raise."""
    state = SymplecticState.from_challenge(doc)
    ledger = SymplecticLedger.from_challenge(state, doc)
    css = state.double()
    child_ledger = ledger.double(state, css)
    n, k = css.n(), css.k()
    child = candidate_document(
        css,
        child_ledger,
        name="[[%d,%d]] X-SYMPLECTIC-DOUBLE of a stabilizer board entry" % (n, k),
        construction=(
            "code-calculus v0.4.0 X-SYMPLECTIC-DOUBLE (spec/OPERATIONAL_SEMANTICS.md section 2, "
            "*Cross-sort rules*) of the stabilizer board entry codes/%s.json. The parent's Pauli "
            "witness is transported by SymplecticLedger.double; the child's own checks are then "
            "read with verify/heuristic_distance.py::ris_min_logical, and the distance is the "
            "lighter per-side upper bound, not a proof." % doc.get("_slug", "parent")
        ),
        date="2026-12-21",
        authors=AUTHORS,
    )
    child["provenance"]["derived_from"] = {"entry": "codes/%s.json" % doc.get("_slug"), "operation": "double"}
    child = tighten_css(child, trials, seed)
    return child, check_weight(child)


_WORKER = {}


def _init_worker(board):
    """Load the board once per pool worker (spawn re-imports this module)."""
    _WORKER["board"] = board


def screen_one(task):
    """Double one parent, tighten and score its child. Top-level so a pool can call it."""
    slug, parent, w, trials, seed = task
    doc = dict(parent, _slug=slug)
    try:
        child, w2 = apply_double(doc, trials, seed)
    except Exception as exc:  # noqa: BLE001 - a refused transition is a recorded row, never a crash
        return {"kind": "error", "parent": slug, "error": "%s: %s" % (type(exc).__name__, exc)}
    if not admissible(int(child["n"]), w2, int(child["distance"]["d"])):
        return {"kind": "box", "parent": slug}
    row = candidate_row(child, w2)
    nov = novelty(row, _WORKER["board"])
    row.update(
        parent=slug,
        parent_n=int(doc["n"]),
        parent_k=int(doc["k"]),
        parent_d=int(doc["distance"]["P"]["value"]),
        parent_w=int(w),
        advancing=bool(nov["board_advancing"]),
        advances_by=list(nov["advances_by"]),
        dominated_by=list(nov["dominated_by"]),
        ties=list(nov["ties"]),
    )
    return {"kind": "ok", "parent": slug, "row": row, "child": child}


def stage_document(child, slug, staging):
    """Write a child document under the staging tree with its provenance filled in."""
    child = dict(child)
    child["family"] = FAMILY
    prov = dict(child.get("provenance") or {})
    prov["model"] = MODEL
    prov["harness"] = HARNESS
    prov["authors"] = list(AUTHORS)
    prov["construction"] = prov.get("construction", "") + " Parent: codes/%s.json at board %s." % (
        slug,
        BOARD_COMMIT[:12],
    )
    child["provenance"] = prov
    n, k, d = int(child["n"]), int(child["k"]), int(child["distance"]["d"])
    path = unique_path(os.path.join(staging, "%d-%d-%d.json" % (n, k, d)), child)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(child, fh, indent=1)
        fh.write("\n")
    return path


def gate_one(path, seed, trials, led, *, slug, n, k, d):
    """Gate one staged child, record it on the ledger, and return its outcome."""
    try:
        verdict, vpath = gate_and_record(path, trials=trials, seed=seed)
    except PreflightFailure as exc:
        led.record_verdict("refuted")
        led.record_negative(
            "preflight refused a doubled child",
            "%s: %s" % (os.path.basename(path), str(exc)[:300]),
            family=FAMILY,
            params={"parent": slug, "n": n, "k": k, "d": d},
        )
        return {"status": "preflight_failed", "passed": False, "advance": False, "path": path}
    labels = "; ".join(verdict.get("labels") or [])
    nov = (verdict.get("gates") or {}).get("novelty") or {}
    advance = bool(verdict.get("passed")) and bool(nov.get("board_advancing"))
    if verdict.get("passed"):
        led.record_candidate(json.load(open(path, encoding="utf-8")), verdict, advanced_frontier=advance)
    led.record_verdict("passed" if advance else "dominated" if verdict.get("passed") else "refuted")
    return {
        "status": "gated",
        "passed": bool(verdict.get("passed")),
        "advance": advance,
        "board_advancing": bool(nov.get("board_advancing")),
        "dominated_by": list(nov.get("dominated_by") or []),
        "dedup": dict((verdict.get("gates") or {}).get("dedup") or {}),
        "labels": labels,
        "verdict_path": os.path.relpath(vpath, _ROOT),
        "path": path,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--campaign", default=os.path.join(_HERE, "campaign.json"))
    ap.add_argument("--codes-dir", default=CODES, help="the board the screen compares against")
    ap.add_argument("--out", default=_HERE, help="where summary.json, manifest.json and report.json go")
    ap.add_argument("--limit", type=int, default=0, help="most parents to process (0: all)")
    ap.add_argument("--gate-cap", type=int, default=0, help="most advancing children to gate (0: all)")
    ap.add_argument("--screen-trials", type=int, default=DEFAULT_SCREEN_TRIALS, help="RIS trials per child side")
    ap.add_argument("--workers", type=int, default=1, help="screening processes (1: in-process)")
    ap.add_argument("--gate-trials", type=int, default=DEFAULT_GATE_TRIALS)
    ap.add_argument("--seed", type=int, default=26122101)
    ap.add_argument("--dry-run", action="store_true", help="screen only; stage and gate nothing")
    args = ap.parse_args(argv)
    t0 = time.monotonic()

    camp = load_campaign(args.campaign)
    board = board_points(args.codes_dir)
    parents = load_parents(args.codes_dir, MAX_CHILD_WEIGHT, MAX_CHILD_N)
    if args.limit:
        parents = parents[: args.limit]
    staging = staging_dir()
    led = Ledger(
        camp,
        journal=os.path.join(staging, "ledger.jsonl"),
        params={
            "transition": "X-SYMPLECTIC-DOUBLE",
            "board_commit": BOARD_COMMIT,
            "screen_trials": args.screen_trials,
            "gate_trials": args.gate_trials,
            "limit": args.limit,
            "dry_run": args.dry_run,
            "calculus": bridge.version_of(CALCULUS.root),
        },
    )
    print(
        "%d stabilizer parents (doubled child inside the cap, check weight <= %d)" % (len(parents), MAX_CHILD_WEIGHT),
        flush=True,
    )

    rows, candidates, refused = [], [], []
    led.start_experiment(
        FAMILY,
        seed=args.seed,
        mode="enumeration",
        params={"transition": "X-SYMPLECTIC-DOUBLE", "parents": len(parents), "board_commit": BOARD_COMMIT},
        note="one pass of X-SYMPLECTIC-DOUBLE over the in-scope stabilizer board",
    )
    tasks = [(slug, parent, w, args.screen_trials, args.seed + i) for i, (slug, parent, w) in enumerate(parents)]
    pool = None
    if args.workers > 1:
        pool = mp.get_context("spawn").Pool(args.workers, initializer=_init_worker, initargs=(board,))
        results = pool.imap(screen_one, tasks, chunksize=1)
    else:
        _init_worker(board)
        results = map(screen_one, tasks)
    try:
        for n_done, res in enumerate(results, 1):
            if res["kind"] == "ok":
                row, child = res["row"], res["child"]
                rows.append(row)
                if row["advancing"] and row["d"] >= MIN_GATE_D:
                    candidates.append((res["parent"], child, row))
            elif res["kind"] == "box":
                refused.append({"parent": res["parent"], "error": "doubled child is outside the blocklength cap"})
            else:
                refused.append({"parent": res["parent"], "error": res["error"]})
            if n_done % 100 == 0 or n_done == len(tasks):
                print("  ... %d/%d parents, %d children" % (n_done, len(tasks), len(rows)), flush=True)
    finally:
        if pool is not None:
            pool.close()
            pool.join()
    children = [r for r in rows]
    advancing = [r for r in children if r["advancing"]]
    new_points = [r for r in advancing if not r["ties"]]
    low_d = [r for r in advancing if r["d"] < MIN_GATE_D]
    led.spend(candidates_screened=len(children))
    if children:
        best = max(children, key=lambda r: r["k"] * r["d"] ** 2 / r["n"])
        led.record_screen(
            trials=args.screen_trials, backend="external", tool=TOOL, d=best["d"], n=best["n"], k=best["k"]
        )
    led.record_negative(
        "X-SYMPLECTIC-DOUBLE of the stabilizer board at board %s" % BOARD_COMMIT[:12],
        "%d parents, %d children, %d board-advancing, %d advancing below d=%d (not gated), "
        "%d dominated, %d refused by the transition or the document build"
        % (
            len(parents),
            len(children),
            len(advancing),
            len(low_d),
            MIN_GATE_D,
            len(children) - len(advancing),
            len(refused),
        ),
        assumptions=[
            "code-calculus v0.4.0 X-SYMPLECTIC-DOUBLE, admitted on line stdStab-1",
            "board %s, the stabilizer entries whose double stays inside the blocklength cap and at check weight <= %d"
            % (BOARD_COMMIT, MAX_CHILD_WEIGHT),
            "child distance is the lighter of the transported witness and a %d-trial RIS screen per side"
            % args.screen_trials,
            "screened with research/kit/frontier.py::novelty; a screened advance is not a find",
        ],
        revisit_if="a stabilizer entry whose double lands at distance 3 or more in a cell no entry dominates",
    )
    led.record_verdict("not_run")
    led.end_experiment(empty_ok=True)

    finds, gated = [], 0
    if not args.dry_run:
        candidates.sort(key=lambda c: -(c[2]["k"] * c[2]["d"] ** 2 / c[2]["n"]))
        for i, (slug, child, row) in enumerate(candidates):
            if args.gate_cap and gated >= args.gate_cap:
                break
            path = stage_document(child, slug, staging)
            led.start_experiment(
                FAMILY,
                seed=args.seed + 1 + i,
                mode="enumeration",
                params={
                    "parent": slug,
                    "transition": "X-SYMPLECTIC-DOUBLE",
                    "n": row["n"],
                    "k": row["k"],
                    "d": row["d"],
                },
                note="X-SYMPLECTIC-DOUBLE child of codes/%s.json" % slug,
            )
            led.spend(candidates_screened=1)
            led.record_screen(
                trials=args.screen_trials, backend="external", tool=TOOL, d=row["d"], n=row["n"], k=row["k"]
            )
            try:
                outcome = gate_one(
                    path, args.seed + 1 + i, args.gate_trials, led, slug=slug, n=row["n"], k=row["k"], d=row["d"]
                )
            except Exception as exc:  # noqa: BLE001 - a gate crash is recorded, never silently dropped
                led.record_error("gate of %s" % os.path.basename(path), "%s: %s" % (type(exc).__name__, exc))
                outcome = {"status": "error", "reason": traceback.format_exc(limit=3)}
            led.end_experiment(empty_ok=True)
            gated += 1
            if outcome.get("status") == "gated":
                row["gate"] = {
                    k: outcome[k] for k in ("passed", "advance", "board_advancing", "dominated_by", "dedup", "labels")
                }
                if outcome.get("advance"):
                    finds.append(dict(row, staged=os.path.relpath(path, _ROOT)))
                print(
                    "  gate %s [[%d,%d,%d]]: passed=%s advancing=%s"
                    % (slug, row["n"], row["k"], row["d"], outcome.get("passed"), outcome.get("board_advancing")),
                    flush=True,
                )
            else:
                row["gate"] = {"status": outcome.get("status"), "reason": str(outcome.get("reason"))[:200]}
                print("  gate %s: %s" % (slug, outcome.get("status")), flush=True)

    report = {
        "campaign": CAMPAIGN_ID,
        "board_commit": BOARD_COMMIT,
        "calculus": bridge.version_of(CALCULUS.root),
        "screen_trials": args.screen_trials,
        "parents": len(parents),
        "children": len(children),
        "advancing": len(advancing),
        "advancing_at_d3": len(advancing) - len(low_d),
        "new_points": len(new_points),
        "new_point_rows": new_points,
        "dominated": len(children) - len(advancing),
        "low_d_advancing": low_d,
        "refused": refused,
        "gated": gated,
        "finds": finds,
        "seconds": round(time.monotonic() - t0, 1),
        "rows": rows,
        "staging": os.path.relpath(staging, _ROOT),
    }
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "report.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=1)
        fh.write("\n")
    summary = led.summary(status="completed", report="report.json")
    write_summary(summary, os.path.join(args.out, "summary.json"))
    write_manifest(led.manifest(), os.path.join(args.out, "manifest.json"))
    print(
        "%d parents, %d children, %d advancing (%d at a new point), %d at d>=%d, gated %d, "
        "%d gate-passing board-advancing (%s)"
        % (
            len(parents),
            len(children),
            len(advancing),
            len(new_points),
            len(advancing) - len(low_d),
            MIN_GATE_D,
            gated,
            len(finds),
            report["seconds"],
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
