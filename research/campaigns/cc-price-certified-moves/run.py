"""cc-price-certified-moves: first-experiment driver (sketch).

Soundness first, search second. The first experiment runs the calculus's own
conformance harnesses for the priced cells and the witness-guided add, and
records their verdicts:

- ``priced_conformance_harness``: the §2c price providers against the exact
  ledger over the calculus's own cases; every interval violation is a defect to
  report, never a find.
- ``bench_witness_guided_add --json``: the witness-guided ``C-ADD-CHECK`` moves
  against the blind moves, per parent.

The follow-up (``price_board_parents``) applies the providers to the smallest
board parents and oracle-checks each certified strict improvement. It is left
as a stub with the correct provider signatures: confirm them, and how a move's
``sector``/``support`` are read off a parent, against the checkout before
running it.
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
    "puncture": "puncture_prices(...)",
    "split": "split_block_intervals(...)",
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


def price_board_parents(board_root, max_n):
    """TODO: price the four cells on the smallest board parents, oracle-checked.

    Sketch of the intended calls (confirm signatures and the move's sector/
    support against the checkout)::

        from machine.board import load_parents
        from machine.local_price_provider import gauging_prices, peel_prices
        parents, report = load_parents(os.path.join(board_root, "codes"),
                                       frontier_only=True, max_n=max_n)
        for parent in parents:
            state = parent["state"]          # a CodeState
            ...                              # read the move's sector/support
            gauging_prices(state, sector, support, solver="auto")

    Each certified strict improvement is then checked against
    ``machine.oracle``'s exact distance. A price that undercuts the oracle is a
    defect to report, not a find.
    """
    raise NotImplementedError("reconcile the provider call shape first")


def first_experiment(board_root, outdir, max_n, dry_run=True):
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

    led = Ledger(campaign, manifest=os.path.join(outdir, "manifest.json"), params={"max_n": max_n})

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

    # Step 3: the board-parent pricing, once the call shape is reconciled.
    try:
        plan["board_parents"] = price_board_parents(board_root, max_n)
    except NotImplementedError as exc:
        plan["board_parents"] = {"status": "stub", "reason": str(exc)}

    write_summary(led.summary(), os.path.join(outdir, "summary.json"))
    print(json.dumps(plan, indent=1, default=str))
    return plan


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--board-root", default=ROOT)
    ap.add_argument("--outdir", default="/tmp/opencode/cc-price-certified-moves")
    ap.add_argument("--max-n", type=int, default=24)
    ap.add_argument("--run", action="store_true")
    args = ap.parse_args(argv)
    os.makedirs(args.outdir, exist_ok=True)
    first_experiment(args.board_root, args.outdir, args.max_n, dry_run=not args.run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
