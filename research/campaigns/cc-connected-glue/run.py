"""cc-connected-glue: first-experiment driver (sketch).

Two steps:

1. ``bench_connected_glue`` runs the calculus's connectivity-aware ``E-GLUE``
   seam system on a few board factor pairs and reports, per pair, the seams
   under the default (connected) rule versus the opt-in ``require_connected``
   filter, the children avoided, and whether the two agree. Agreement is the
   soundness check against the hand-rolled filter in ``cc-residuals``.
2. ``frontier_search_run --sources E-GLUE`` sweeps the connected seams, with
   ``--glue-lower-bounds`` off and on, at matched CPU.

A seam is a child, not a find: the gate decides what is a code.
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


def first_experiment(board_root, outdir, pairs, max_size, rounds, dry_run=True):
    campaign = load_campaign(os.path.join(HERE, "campaign.json"))
    codes_dir = os.path.join(board_root, "codes")
    plan = {"campaign": campaign.id, "pairs": pairs, "max_size": max_size, "rounds": rounds}
    if dry_run:
        print(json.dumps({"plan": plan, "note": "dry run: pass --run to execute"}, indent=1))
        return plan

    led = Ledger(
        campaign, manifest=os.path.join(outdir, "manifest.json"), params={"pairs": pairs, "max_size": max_size}
    )

    # Step 1: the connectivity soundness diff on explicit factor pairs.
    argv = [codes_dir]
    for left, right in pairs:
        argv += ["--pair", left, right]
    argv += ["--max-size", str(max_size)]
    led.start_experiment(
        "other",
        seed=0,
        note="connected E-GLUE seams",
        params={"pairs": pairs, "max_size": max_size},
        mode="novel_generation",
    )
    t0 = time.time()
    seams = run_driver("machine.experiments.bench_connected_glue", argv)
    led.spend(cpu_hours=(time.time() - t0) / 3600.0, candidates_screened=seams.get("totals", {}).get("connected_seams"))
    led.record_screen(trials=None, d=None, backend="external", tool="code-calculus")
    led.record_verdict("not_run")
    led.end_experiment()
    plan["seams"] = seams.get("totals")
    plan["all_opt_in_match"] = seams.get("all_opt_in_match")

    # Step 2: the E-GLUE sweep, with and without lower-bound carrying.
    for name, extra in (("e-glue", []), ("e-glue+lower", ["--glue-lower-bounds"])):
        out = os.path.join(outdir, "frontier-%s.json" % name)
        led.start_experiment(
            "other", seed=0, params={"config": name}, note="E-GLUE frontier arm", mode="novel_generation"
        )
        t0 = time.time()
        report = run_driver(
            "machine.experiments.frontier_search_run",
            ["--board", codes_dir, "--sources", "E-GLUE", "--rounds", str(rounds), "--seed", "0", "--output", out]
            + extra,
            out_path=out,
        )
        led.spend(cpu_hours=(time.time() - t0) / 3600.0)
        led.record_screen(trials=None, d=None, backend="external", tool="code-calculus")
        led.record_verdict("not_run")
        led.end_experiment()
        # The arm's own numbers live in the report's per-source stats; keep
        # them (the parent report is only present on the parent-cache path).
        sources = report.get("sources") or {}
        plan[name] = {
            "board_entries": report.get("board_entries"),
            "elapsed_seconds": report.get("elapsed_seconds"),
            "parent_reports": report.get("parent_reports"),
            "sources": {
                k: {
                    kk: v.get(kk)
                    for kk in ("proposed", "evaluated", "promising", "below_min_distance", "dominated", "stop_reason")
                }
                for k, v in sources.items()
            },
        }

    write_summary(led.summary(), os.path.join(outdir, "summary.json"))
    print(json.dumps(plan, indent=1, default=str))
    return plan


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--board-root", default=ROOT)
    ap.add_argument("--outdir", default="/tmp/opencode/cc-connected-glue")
    ap.add_argument("--pair", nargs=2, action="append", metavar=("LEFT", "RIGHT"), help="a factor pair; repeatable")
    ap.add_argument("--max-size", type=int, default=3)
    ap.add_argument("--rounds", type=int, default=6)
    ap.add_argument("--run", action="store_true")
    args = ap.parse_args(argv)
    pairs = [tuple(p) for p in (args.pair or [])]
    os.makedirs(args.outdir, exist_ok=True)
    first_experiment(args.board_root, args.outdir, pairs, args.max_size, args.rounds, dry_run=not args.run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
