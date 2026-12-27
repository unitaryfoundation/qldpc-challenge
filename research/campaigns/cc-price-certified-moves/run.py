"""cc-price-certified-moves: first-experiment driver.

Soundness first, search second. Three experiments, each recorded in the run
ledger:

- ``priced_conformance_harness``: the §2c price providers against the exact
  ledger over the calculus's own cases; every interval violation is a defect to
  report, never a find.
- ``bench_witness_guided_add --json``: the witness-guided ``C-ADD-CHECK`` moves
  against the blind moves, per parent.
- ``price_board_parents``: the four §2c cells priced on the smallest board
  parents, each computed price transported through the ledger cell and audited
  against ``machine.oracle``'s exact distances. An overstated price is a defect
  to report, never a find.

The board-parent arm proposes moves with the calculus's own planner
(``machine.planner.plan`` over ``local_price_provider.CELL_FAMILIES``) and
prices each survivor with the matching provider; it never re-implements a move
or a distance.
"""

import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
for _p in (os.path.join(ROOT, "research", "kit"),):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from campaign import Ledger, load_campaign, write_summary  # noqa: E402

CODE_CALCULUS_RELEASE = "0.4"  # the code-calculus consumer line this script was checked against (issue #7551)
import calculus_bridge  # noqa: E402

CC = calculus_bridge.require(CODE_CALCULUS_RELEASE)  # fails fast on a missing or other-line checkout

# The four priced cells and their provider entry points (machine.local_price_provider).
CELL_PROVIDERS = {
    "gauging": "gauging_prices(parent_state, sector, support, *, solver=...)",
    "peel": "peel_prices(parent_state, qubit, sector, row_id, *, solver=...)",
    "puncture": "puncture_prices(parent_state, qubit, *, solver=...)",
    "split": "split_block_intervals(parent_state, block, cut_row_ids, *, solver=...)",
}

# The price field each provider's computed verdict carries, which the ledger
# cell's hypothesis takes as its key (mirrors
# ``machine.local_price_provider._CELL_HYPOTHESIS_KEY``). A rename upstream
# raises ``KeyError`` here rather than silently dropping the price.
CELL_HYPOTHESIS = {
    "E-PUNCTURE": "puncture_price",
    "E-PEEL": "peel_price",
    "C-ADD-CHECK": "sector_gauging",
    "E-SPLIT": "split_block_intervals",
}


def calculus_root():
    root = CC.root
    if root and root not in sys.path:
        sys.path.insert(0, root)
    return root


def run_driver(module, argv, out_path=None):
    root = calculus_root()
    env = dict(os.environ)
    env["PYTHONPATH"] = root + os.pathsep + env.get("PYTHONPATH", "")
    cmd = [sys.executable, "-m", module, *argv]
    proc = subprocess.run(cmd, cwd=root, env=env, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError("%s failed (%d): %s" % (module, proc.returncode, proc.stderr[-2000:]))
    text = proc.stdout
    if out_path and os.path.isfile(out_path):
        with open(out_path) as fh:
            text = fh.read()
    # Drivers may print a human line after their JSON (e.g. "report written
    # to ..."), so decode the first JSON object rather than the whole stdout.
    start = text.find("{")
    if start < 0:
        raise RuntimeError("%s produced no JSON object: %r" % (module, text[:200]))
    obj, _ = json.JSONDecoder().raw_decode(text[start:])
    return obj


def price_board_parents(board_root, outdir, max_n, *, solver="auto", decision_budget=None, time_limit=None):
    """Price the four §2c cells on the smallest board parents, oracle-audited.

    For every frontier board parent whose ``n`` is at most both the provider
    ceiling and `machine.oracle`'s, propose the priced-cell moves
    (`machine.planner.plan` over `local_price_provider.CELL_FAMILIES`) and price
    each survivor with the matching provider. For a computed price, transport it
    through the ledger cell and compare the child's certified interval with the
    exact distances of the parent and the child:

    - ``certifies_raise``: the price's lower endpoint exceeds the parent's exact
      distance, so the price alone proves ``d(child) > d(parent)``;
    - ``overstated``: the price's lower endpoint exceeds the child's exact
      distance — a provider or transport defect to report, never a find;
    - ``actually_raises``: the oracle says ``d(child) > d(parent)``.

    Every provider refusal (``status`` ``"unavailable"``) and every ledger
    refusal of a computed price is recorded with its reason. Returns the report
    and writes it to ``<outdir>/board-parents.json``.
    """
    calculus_root()
    from machine.intervals import DistanceLedger
    from machine.local_price_provider import (
        CELL_FAMILIES,
        LOCAL_PRICE_N_CEILING,
        gauging_prices,
        peel_prices,
        puncture_prices,
        split_block_intervals,
    )
    from machine.neighbourhood_source import load_parents
    from machine.oracle import ORACLE_N_CEILING, exact_distances
    from machine.planner import plan
    from machine.priced_calculus import NoDerivation
    from machine.state import Malformed

    options = {"solver": solver}
    if decision_budget is not None:
        options["decision_budget"] = decision_budget
    if time_limit is not None:
        options["time_limit"] = time_limit

    def price_cell(state, op):
        """Return the provider verdict for one move, dispatched by family."""
        family = op["op"]
        if family == "E-PUNCTURE":
            return puncture_prices(state, op["qubit"], **options)
        if family == "E-PEEL":
            return peel_prices(state, op["qubit"], op["sector"], op["row_id"], **options)
        if family == "C-ADD-CHECK":
            return gauging_prices(state, op["sector"], list(op["support"]), **options)
        if family == "E-SPLIT":
            return split_block_intervals(state, list(op["block"]), list(op["cut_ids"]), **options)
        raise ValueError("not a priced cell family: %r" % (family,))

    codes_dir = os.path.join(board_root, "codes")
    parents, _report = load_parents(codes_dir, frontier_only=True, max_n=max_n)
    ceiling = min(LOCAL_PRICE_N_CEILING, ORACLE_N_CEILING)
    out = {
        "n_ceiling": ceiling,
        "board_max_n": max_n,
        "solver": solver,
        "parents_loaded": len(parents),
        "parents_audited": 0,
        "parents_above_ceiling": [],
        "candidates_priced": 0,
        "by_family": {},
        "raise_records": [],
        "defect_records": [],
    }
    for parent in parents:
        state = parent["state"]
        slug = parent["slug"]
        if state.n() > ceiling:
            out["parents_above_ceiling"].append({"slug": slug, "n": state.n()})
            continue
        out["parents_audited"] += 1
        d_parent = exact_distances(state)["d"]
        parent_ledger = DistanceLedger.for_constructed(state)
        candidates = plan(state, parent_ledger, families=list(CELL_FAMILIES), reduce_display=False)
        for cand in candidates:
            op = cand["operation"]
            family = op.get("op")
            if family not in CELL_FAMILIES:
                continue
            tally = out["by_family"].setdefault(
                family,
                {
                    "proposed": 0,
                    "computed": 0,
                    "refused": 0,
                    "refusal_reasons": {},
                    "ledger_refused": 0,
                    "certifies_raise": 0,
                    "actually_raises": 0,
                    "overstated": 0,
                },
            )
            tally["proposed"] += 1
            verdict = price_cell(state, op)
            if verdict.get("status") != "computed":
                tally["refused"] += 1
                reason = str(verdict.get("reason", "provider refused"))
                tally["refusal_reasons"][reason] = tally["refusal_reasons"].get(reason, 0) + 1
                continue
            tally["computed"] += 1
            out["candidates_priced"] += 1
            key = CELL_HYPOTHESIS[family]
            hypothesis = {key: verdict[key]}
            child = cand["state"]
            try:
                child_ledger = parent_ledger.propagate(op, child, hypothesis=hypothesis, parent_state=state)
            except (NoDerivation, Malformed) as refusal:
                tally["ledger_refused"] += 1
                out["defect_records"].append(
                    {
                        "kind": "ledger_refused",
                        "parent": slug,
                        "family": family,
                        "reason": str(refusal),
                        "price": {k: v for k, v in verdict[key].items() if k != "evidence"},
                    }
                )
                continue
            d_child = exact_distances(child)["d"]
            lower = child_ledger.full.lower
            record = {
                "parent": slug,
                "family": family,
                "n": state.n(),
                "k_parent": state.k(),
                "k_child": child.k(),
                "d_parent": d_parent,
                "d_child": d_child,
                "certified_lower": lower,
                "certified_upper": child_ledger.full.upper,
            }
            if lower is not None and d_child is not None and lower > d_child:
                tally["overstated"] += 1
                out["defect_records"].append({**record, "kind": "overstated"})
            if lower is not None and d_parent is not None and lower > d_parent:
                tally["certifies_raise"] += 1
                out["raise_records"].append({**record, "kind": "certifies_raise"})
            if d_child is not None and d_parent is not None and d_child > d_parent:
                tally["actually_raises"] += 1
    path = os.path.join(outdir, "board-parents.json")
    with open(path, "w") as fh:
        json.dump(out, fh, indent=1, default=str)
    return out


def first_experiment(
    board_root,
    outdir,
    max_n,
    *,
    dry_run=True,
    solver="auto",
    price_decision_budget=None,
    price_time_limit=5.0,
):
    board_root = os.path.abspath(board_root)
    outdir = os.path.abspath(outdir)
    campaign = load_campaign(os.path.join(HERE, "campaign.json"))
    plan = {
        "campaign": campaign.id,
        "cells": list(CELL_PROVIDERS),
        "cell_providers": CELL_PROVIDERS,
        "board_max_n": max_n,
    }
    if dry_run:
        print(json.dumps({"plan": plan, "note": "dry run: pass --run to execute"}, indent=1))
        return plan

    led = Ledger(
        campaign,
        manifest=os.path.join(outdir, "manifest.json"),
        params={"max_n": max_n},
        board_root=board_root,
    )

    # Step 1: the provider/ledger conformance harness.
    led.start_experiment(
        "other",
        seed=0,
        note="priced conformance harness",
        params={"config": "priced-conformance"},
        mode="novel_generation",
    )
    t0 = time.time()
    conformance = run_driver("machine.experiments.priced_conformance_harness", [])
    led.spend(cpu_hours=(time.time() - t0) / 3600.0, candidates_screened=conformance.get("cases_attempted"))
    led.record_screen(trials=None, d=None, backend="external", tool="code-calculus")
    led.record_verdict("not_run")
    led.end_experiment()
    with open(os.path.join(outdir, "priced-conformance.json"), "w") as fh:
        json.dump(conformance, fh, indent=1, default=str)
    plan["conformance"] = {
        k: conformance.get(k) for k in ("cases_attempted", "total_violations", "admitted_operations_never_transited")
    }

    # Step 2: the witness-guided add against the blind moves.
    led.start_experiment(
        "other",
        seed=0,
        note="witness-guided C-ADD-CHECK",
        params={"config": "witness-guided-add"},
        mode="novel_generation",
    )
    t0 = time.time()
    guided = run_driver("machine.experiments.bench_witness_guided_add", ["--json"])
    led.spend(cpu_hours=(time.time() - t0) / 3600.0, candidates_screened=guided.get("blind_proposed"))
    led.record_screen(trials=None, d=None, backend="external", tool="code-calculus")
    led.record_verdict("not_run")
    led.end_experiment()
    plan["witness_guided_add"] = guided

    # Step 3: the four §2c cells priced on the smallest board parents, each
    # computed price audited against the exact oracle.
    led.start_experiment(
        "other",
        seed=0,
        note="board-parent priced cells",
        params={"max_n": max_n, "solver": solver, "time_limit": price_time_limit},
        mode="novel_generation",
    )
    t0 = time.time()
    board_parents = price_board_parents(
        board_root,
        outdir,
        max_n,
        solver=solver,
        decision_budget=price_decision_budget,
        time_limit=price_time_limit,
    )
    led.spend(
        cpu_hours=(time.time() - t0) / 3600.0,
        candidates_screened=board_parents.get("candidates_priced"),
    )
    led.record_screen(trials=None, d=None, backend="external", tool="code-calculus")
    led.record_verdict("not_run")
    led.end_experiment()
    plan["board_parents"] = board_parents

    write_summary(led.summary(), os.path.join(outdir, "summary.json"))
    print(json.dumps(plan, indent=1, default=str))
    return plan


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--board-root", default=ROOT)
    ap.add_argument("--outdir", default="/tmp/opencode/cc-price-certified-moves")
    ap.add_argument("--max-n", type=int, default=24)
    ap.add_argument("--solver", default="auto")
    ap.add_argument("--price-decision-budget", type=int, default=None)
    ap.add_argument("--price-time-limit", type=float, default=5.0)
    ap.add_argument("--run", action="store_true")
    args = ap.parse_args(argv)
    os.makedirs(args.outdir, exist_ok=True)
    first_experiment(
        args.board_root,
        args.outdir,
        args.max_n,
        dry_run=not args.run,
        solver=args.solver,
        price_decision_budget=args.price_decision_budget,
        price_time_limit=args.price_time_limit,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
