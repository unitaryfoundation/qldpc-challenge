"""cc-cell-aware-frontier: first-experiment driver (sketch).

Two arms over the same board and CPU budget:

- baseline: ``frontier_search_run`` with its global-frontier parent selection;
- cell-aware: the same run with ``--cell-aware`` (keep the parents that lead
  their own track cell) and ``--min-confidence upper_bound``.

The first step dumps the per-entry cell/dominance/quality record through the
calculus's own ``bench_cell_aware_board`` driver, so the parents each filter
drops are visible before any search is spent.

Nothing here is a submission: the campaign records what it screened, and a
candidate is a find only when ``verify/validate_candidate.py`` says so.

Run (once ``CODE_CALCULUS_PATH`` points at a checkout at the 0.4 line)::

    CODE_CALCULUS_PATH=<checkout> \
      uv run --extra research python research/campaigns/cc-cell-aware-frontier/run.py \
      --board-root . --outdir /tmp/opencode/cc-cell-aware-frontier --run

Without ``--run`` it validates the campaign file and prints the plan.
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

# The cell the campaign.json card names, in the CLI's code_type/weight/locality
# form. A single locality class ("unrestricted") is also accepted.
THRESHOLD_CELL = "CSS/weight-8/unrestricted"


def calculus_root():
    root = CC.root
    if root and root not in sys.path:
        sys.path.insert(0, root)
    return root


def run_driver(module, argv, out_path=None):
    """Run a calculus ``machine.experiments`` driver and parse its JSON.

    A driver that takes ``--output`` writes the file; one that prints to
    stdout is captured. Confirm the driver's flags against the checkout before
    the first real run.
    """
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


def frontier_arms(codes_dir, certs_dir, outdir, rounds):
    """Return the two frontier_search_run arms, as (name, argv) pairs."""
    common = ["--board", codes_dir, "--preset", "one-step", "--rounds", str(rounds), "--seed", "0", "--advance-labels"]
    if certs_dir:
        common += ["--certs", certs_dir]
    arms = [("global", list(common))]
    arms.append(
        ("cell-aware", common + ["--cell-aware", "--threshold-cell", THRESHOLD_CELL, "--min-confidence", "upper_bound"])
    )
    return arms


def first_experiment(board_root, outdir, rounds, dry_run=True):
    campaign = load_campaign(os.path.join(HERE, "campaign.json"))
    codes_dir = os.path.join(board_root, "codes")
    certs_dir = os.path.join(board_root, "certs")
    plan = {
        "campaign": campaign.id,
        "rounds": rounds,
        "cell": campaign.direction["cell"],
        "threshold_cell": THRESHOLD_CELL,
    }
    if dry_run:
        print(json.dumps({"plan": plan, "note": "dry run: pass --run to execute"}, indent=1))
        return plan

    # Step 1: the board-level record (no search spent).
    frontier = run_driver("machine.experiments.bench_cell_aware_board", [codes_dir, "--certs", certs_dir])
    with open(os.path.join(outdir, "cell-aware-board.json"), "w") as fh:
        json.dump(frontier, fh, indent=1, default=str)
    plan["parents"] = frontier.get("parents")
    plan["distance_quality"] = frontier.get("distance_quality")

    # Step 2: the two arms at matched CPU.
    led = Ledger(campaign, manifest=os.path.join(outdir, "manifest.json"), params={"rounds": rounds})
    for name, argv in frontier_arms(codes_dir, certs_dir, outdir, rounds):
        out = os.path.join(outdir, "frontier-%s.json" % name)
        led.start_experiment(
            "bivariate-bicycle",
            seed=0,
            params={"parents": name, "config": name},
            note="one-step frontier arm",
            mode="novel_generation",
        )
        t0 = time.time()
        report = run_driver("machine.experiments.frontier_search_run", argv + ["--output", out], out_path=out)
        led.spend(
            cpu_hours=(time.time() - t0) / 3600.0,
            candidates_screened=report.get("rounds", [{}])[-1].get("evaluated", 0)
            if isinstance(report.get("rounds"), list)
            else report.get("evaluated", 0),
        )
        led.record_screen(trials=None, d=None, backend="external", tool="code-calculus")
        led.record_verdict("not_run")
        led.end_experiment()
        plan[name] = {k: report.get(k) for k in ("board_entries", "elapsed_seconds")}
        plan[name]["parent_reports"] = report.get("parent_reports")
    write_summary(led.summary(), os.path.join(outdir, "summary.json"))
    print(json.dumps(plan, indent=1, default=str))
    return plan


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--board-root", default=ROOT)
    ap.add_argument("--outdir", default="/tmp/opencode/cc-cell-aware-frontier")
    ap.add_argument("--rounds", type=int, default=8)
    ap.add_argument("--run", action="store_true", help="execute instead of planning")
    args = ap.parse_args(argv)
    os.makedirs(args.outdir, exist_ok=True)
    first_experiment(args.board_root, args.outdir, args.rounds, dry_run=not args.run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
