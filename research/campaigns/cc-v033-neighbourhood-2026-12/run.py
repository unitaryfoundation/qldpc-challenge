r"""Run one lane of the v0.3.3 board-seeded neighbourhood campaign.

The search is the released code-calculus v0.3.3 consumer (public tag
``v0.3.3``, 87b8067): a board-seeded one-term neighbourhood of two-block
leaders with its sound reachability prune (issue 873). Nothing this script
reads from that consumer is a distance claim. A candidate becomes a find
only after ``research/kit/coordination.py gate`` (the trusted
``validate_candidate.py`` plus the staged trial ladder) accepts the staged
document, and every staged witness is taken from the consumer's own ledger.

Search control only. No file under ``verify/`` is touched, nothing is
written to ``codes/``, and nothing is committed or submitted.

    CODE_CALCULUS_PATH=<v0.3.3 checkout> .venv/bin/python \
      research/campaigns/cc-v033-neighbourhood-2026-12/run.py \
      --seed 0 --mode frontier --rounds 8 --per-round 8
"""

import argparse
import json
import os
import sys
import time
import traceback

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))
_CAMPAIGN = os.path.join(_HERE, "campaign.json")
for _p in (os.path.join(_ROOT, "research", "kit"), os.path.join(_ROOT, "verify")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import calculus_bridge as bridge  # noqa: E402
from campaign import Ledger, load_campaign, write_summary  # noqa: E402
from coordination import (  # noqa: E402
    PreflightFailure,
    gate_and_record,
    staging_dir,
    unique_path,
)
from submit import make_submission, save_submission  # noqa: E402

CODE_CALCULUS_RELEASE = "0.3"  # the code-calculus consumer line this script was checked against (issue #7551)
import calculus_bridge  # noqa: E402

# fails fast on a missing or other-line checkout (CODE_CALCULUS_PATH names it)
CALCULUS = calculus_bridge.require(CODE_CALCULUS_RELEASE).root

from machine.board import board_entries  # noqa: E402
from machine.challenge_gate import (  # noqa: E402
    board_limits_from_checkout,
    challenge_gate_verifier,
)
from machine.frontier_search import FrontierSearch  # noqa: E402
from machine.neighbourhood_source import NeighbourhoodSource, load_parents  # noqa: E402

FAMILIES = {
    "bivariate-bicycle": "bivariate-bicycle",
    "generalized-bicycle": "generalized-bicycle",
    "2bga-coset": "2bga-coset",
    "2bga-nonabelian": "2bga-nonabelian",
}
AUTHORS = ["@mathysrennela"]
MODEL = "Hy4 flash"
BOARD_DIR = os.path.join(_ROOT, "codes")


def family_tag(parent_family):
    """Map the rebuilt parent's family onto the board's family vocabulary."""
    name = (parent_family or "").lower()
    if "bivariate" in name:
        return "bivariate-bicycle"
    if "generalized" in name or "cyclic" in name:
        return "generalized-bicycle"
    if "nonabelian" in name:
        return "2bga-nonabelian"
    if "2bga" in name or "coset" in name:
        return "2bga-coset"
    return "other"


def witness_pair(state, ledger):
    """Return the lightest validated witness on each side, in kit-matrix labels.

    ``matrices_from_state`` compacts ``state.Q`` onto ``0..n-1`` in its own
    order; the same relabeling has to be applied to the witness supports or
    the submission would claim the wrong operator.
    """
    relabel = {q: i for i, q in enumerate(state.Q)}
    out = {}
    for side in ("X", "Z"):
        found = [w for w in ledger.witnesses.get(side, ()) if w.get("support")]
        if not found:
            return None
        best = min(found, key=lambda w: len(w["support"]))
        out[side] = (len(best["support"]), [relabel[q] for q in best["support"]])
    return out


def stage_find(find, seed, gate_trials):
    """Package one promising candidate and put it through the trusted gate."""
    state, ledger = find["state"], find["ledger"]
    prov = find.get("provenance") or {}
    pair = witness_pair(state, ledger)
    if pair is None:
        return {"status": "unmeasured", "reason": "no witness on one side", "path": None}
    wx, xwit = pair["X"]
    wz, zwit = pair["Z"]
    d = min(wx, wz)
    n, k = state.n(), state.k()
    parent = prov.get("parent") or "an unnamed two-block parent"
    reach = prov.get("reach") or {}
    trials = int(reach.get("trials_per_sector") or 8000)
    doc = make_submission(
        *bridge.matrices_from_state(state),
        name="[[%d,%d,%d]] v0.3.3 one-term neighbour of %s" % (n, k, d, parent),
        construction=(
            "code-calculus v0.3.3 L-GROUP-ALGEBRA one-term neighbour of %s; "
            "the group presentation and the replacement are recorded in the "
            "campaign's report. Distance is an upper bound from a validated "
            "witness, not a proof." % parent
        ),
        authors=AUTHORS,
        family=family_tag(prov.get("parent_family")),
        confidence="upper_bound",
        witnesses=(wx, xwit, wz, zwit),
        trials=trials,
        seed=seed,
        model=MODEL,
    )
    path = unique_path(os.path.join(staging_dir(), "%d-%d-%d.json" % (n, k, d)), doc)
    save_submission(doc, path)
    verdict, vpath = gate_and_record(path, trials=gate_trials, seed=seed + 101)
    record = json.load(open(vpath, encoding="utf-8"))
    return {
        "status": "gated",
        "path": os.path.relpath(path, _ROOT),
        "verdict_path": os.path.relpath(vpath, _ROOT),
        "passed": bool(verdict.get("passed")),
        "board_advancing": bool(((verdict.get("gates") or {}).get("novelty") or {}).get("board_advancing")),
        "submittable": bool(record.get("submittable")),
        "labels": verdict.get("labels") or [],
        "deep_verify": record.get("deep_verify"),
        "n": n,
        "k": k,
        "d": d,
    }


def run_lane(args, led, report):
    """One seed and one source mode, against one board snapshot."""
    t0 = time.monotonic()
    # GAP-backed small-group tables are deliberately off: the shipped
    # abelian, dihedral, dicyclic, metacyclic and affine presentations rebuild
    # without them, and one GAP process per small-group entry would spend the
    # whole budget before the first neighbour is probed.
    parents, parent_report = load_parents(BOARD_DIR, use_gap=False, frontier_only=True)
    report["parents_rebuilt"] = len(parents)
    occ = os.path.join(_HERE, "parents-report.json")
    if not os.path.isfile(occ):
        with open(occ, "w", encoding="utf-8") as fh:
            json.dump(parent_report, fh, indent=1)

    board = board_entries(BOARD_DIR)
    source = NeighbourhoodSource(parents, board, mode=args.mode, chunk=args.chunk)
    verifier = challenge_gate_verifier(_ROOT)
    limits = board_limits_from_checkout(_ROOT)
    search = FrontierSearch(
        board,
        [source],
        beam=args.beam,
        patience=args.patience,
        seed=args.seed,
        verifier=verifier,
        board_limits=limits,
    )
    result = search.run(rounds=args.rounds, per_round=args.per_round)
    result["source_diagnostics"] = source.report()
    result["seed"] = args.seed
    result["mode"] = args.mode
    result["calculus"] = bridge.version_of(CALCULUS)
    report["search"] = result

    last = t0
    for find in search.found:
        prov = find.get("provenance") or {}
        reach = prov.get("reach") or {}
        tag = family_tag(prov.get("parent_family"))
        now = time.monotonic()
        led.start_experiment(
            tag,
            seed=args.seed,
            mode="novel_generation" if args.mode == "frontier" else "enumeration",
            params={
                "parent": prov.get("parent"),
                "move": json.dumps(prov.get("move"), default=str),
                "reach_d_star": reach.get("d_star"),
                "witness_backend": "code-calculus v0.3.3 information-set witness search",
            },
            rounds=args.rounds,
            per_round=args.per_round,
        )
        led.spend(candidates_screened=1, cpu_hours=(now - last) / 3600.0)
        last = now
        led.record_screen(
            trials=int(reach.get("trials_per_sector") or 8000),
            d=int(find["point"][2]),
            backend="numpy",
            n=int(find["point"][0]),
            k=int(find["point"][1]),
        )
        try:
            outcome = stage_find(find, args.seed, args.gate_trials)
        except (PreflightFailure, ValueError, OSError) as exc:
            outcome = {"status": "packaging-failed", "reason": "%s: %s" % (type(exc).__name__, exc)}
        except Exception as exc:  # a gate subprocess or witness transport error
            outcome = {
                "status": "error",
                "reason": "%s: %s" % (type(exc).__name__, exc),
                "traceback": traceback.format_exc(limit=4),
            }
        report.setdefault("staged", []).append(outcome)
        if outcome["status"] == "gated" and outcome["passed"]:
            led.record_verdict("passed")
            doc = json.load(open(os.path.join(_ROOT, outcome["path"]), encoding="utf-8"))
            led.record_candidate(doc, json.load(open(os.path.join(_ROOT, outcome["verdict_path"]), encoding="utf-8")))
            if not outcome["submittable"]:
                led.record_negative(
                    "gate ladder refuted a staged candidate",
                    "the deep ladder lightened [[%d,%d,%d]] below its claim; witness kept"
                    % (outcome["n"], outcome["k"], outcome["d"]),
                    family=tag,
                )
        else:
            labels = " ".join(outcome.get("labels") or [])
            kind = (
                "duplicate"
                if "duplicate" in labels.lower()
                else "dominated"
                if "domina" in labels.lower()
                else "refuted"
                if "refut" in labels.lower() or outcome["status"] == "error"
                else "not_run"
            )
            led.record_negative(
                outcome["status"],
                outcome.get("reason") or labels or "the gate did not accept this neighbour",
                family=tag,
                params={"parent": prov.get("parent"), "move": prov.get("move")},
            )
            led.record_verdict(kind)
        led.end_experiment()
    # The per-experiment slices end at the last experiment's start, so spend
    # only what is left; adding the whole lane here would double-count.
    led.spend(cpu_hours=(time.monotonic() - last) / 3600.0)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--mode", choices=("frontier", "same-d"), required=True)
    parser.add_argument("--rounds", type=int, default=8)
    parser.add_argument("--per-round", type=int, default=8)
    parser.add_argument("--beam", type=int, default=12)
    parser.add_argument("--patience", type=int, default=3)
    parser.add_argument("--chunk", type=int, default=64)
    parser.add_argument("--gate-trials", type=int, default=200000)
    args = parser.parse_args(argv)

    camp = load_campaign(_CAMPAIGN)
    led = Ledger(
        camp,
        journal=os.path.join(_HERE, "journal-%s-%d.jsonl" % (args.mode, args.seed)),
        params={
            "seed": args.seed,
            "mode": args.mode,
            "rounds": args.rounds,
            "per_round": args.per_round,
            "chunk": args.chunk,
            "gate_trials": args.gate_trials,
            "calculus": CALCULUS,
            "gap_tables": False,
        },
    )
    report = {"seed": args.seed, "mode": args.mode, "started_at": led.started_at}
    try:
        run_lane(args, led, report)
    except Exception as exc:
        led.errors.append({"what": "lane failed", "detail": "%s: %s" % (type(exc).__name__, exc)})
        report["error"] = traceback.format_exc(limit=6)
    report["spent"] = dict(led.spent)
    report["spend_mode"] = "slices+tail"
    base = "report-%s-%d" % (args.mode, args.seed)
    with open(os.path.join(_HERE, base + ".json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=1, default=str)
    summary = led.summary(report=base + ".json")
    write_summary(summary, os.path.join(_HERE, "summary-%s-%d.json" % (args.mode, args.seed)))
    with open(os.path.join(_HERE, "manifest-%s-%d.json" % (args.mode, args.seed)), "w", encoding="utf-8") as fh:
        json.dump(led.manifest(), fh, indent=1, default=str)
    print(
        "%s seed %d: %d finds, %d staged, %d errors, spent %s"
        % (
            args.mode,
            args.seed,
            len(report.get("search", {}).get("promising", [])),
            len(report.get("staged", [])),
            len(led.errors),
            led.spent,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
