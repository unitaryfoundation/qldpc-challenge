"""cc-structured-fork-lanes: first-experiment driver (sketch).

Three search-control measurements, no exact distance spent:

1. ``bench_parent_fork``: the parent-reload CPU of ``load_parents_pool`` +
   ``fork_lanes`` against the per-lane reload, and that the forked lanes see the
   same parent set and the same report digest.
2. ``frontier_search_run --recipes``: that a replay recipe is attached to each
   promising find (``machine.recipe``), so a staged survivor can be rebuilt.
3. ``dedup_rate``: ``one_step_children`` with and without
   ``dedup_children=True``, and with ``start_at`` resuming from a cursor, so the
   duplicate-children rate the native-lanes RETRO named is measured.

The structure sidecar (``UnarySource(carry_structure=True)``,
``structure_sidecar.torus_presentation``, ``restrict_symmetry``) is the
follow-up; it has no CLI flag, so it is driven directly.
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


def dedup_rate(codes_dir, max_n, lanes):
    """Count one-step proposals with and without child dedup, on a small parent."""
    calculus_root()
    from machine.intervals import DistanceLedger  # noqa: E402
    from machine.neighbourhood_source import load_parents  # noqa: E402
    from machine.one_step import families_for_lane, one_step_children  # noqa: E402
    from machine.state import CodeState  # noqa: E402

    # ``lanes`` names ``LANE_PRESETS`` entries; ``one_step_children`` wants
    # taxonomy IDs, so resolve them to the registry-ordered family tuple.
    families = families_for_lane(*lanes)

    parents, _ = load_parents(codes_dir, frontier_only=True, max_n=max_n)
    if not parents:
        return {"parents": 0}
    parent = parents[0]
    state = parent["state"] if isinstance(parent, dict) and "state" in parent else CodeState.from_challenge(parent)
    ledger = parent.get("ledger") if isinstance(parent, dict) else None
    if ledger is None:
        ledger = DistanceLedger.for_constructed(state)
    out = {"parent": parent.get("slug") if isinstance(parent, dict) else None}
    for label, kwargs in (
        ("plain", {}),
        ("dedup", {"dedup_children": True}),
        ("dedup+seen", {"dedup_children": True, "seen_children": {}}),
    ):
        counts = {}
        proposals = list(one_step_children(state, ledger, families=families, counts=counts, **kwargs))
        out[label] = {"proposed": len(proposals), "counts": dict(counts)}
    return out


def first_experiment(board_root, outdir, max_n, rounds, dry_run=True):
    campaign = load_campaign(os.path.join(HERE, "campaign.json"))
    codes_dir = os.path.join(board_root, "codes")
    cache_dir = os.path.join(outdir, "parent-cache")
    plan = {"campaign": campaign.id, "max_n": max_n, "rounds": rounds}
    if dry_run:
        print(json.dumps({"plan": plan, "note": "dry run: pass --run to execute"}, indent=1))
        return plan

    os.makedirs(cache_dir, exist_ok=True)
    led = Ledger(campaign, manifest=os.path.join(outdir, "manifest.json"), params={"max_n": max_n, "rounds": rounds})

    # Step 1: parent-reload CPU, plain vs forked pool.
    led.start_experiment(
        "bivariate-bicycle", seed=0, note="parent fork", params={"config": "parent-fork"}, mode="novel_generation"
    )
    t0 = time.time()
    fork = run_driver("machine.experiments.bench_parent_fork", [codes_dir, "--frontier-only", "--cache-dir", cache_dir])
    led.spend(cpu_hours=(time.time() - t0) / 3600.0, candidates_screened=fork.get("parents"))
    led.record_screen(trials=None, d=None, backend="external", tool="code-calculus")
    led.record_verdict("not_run")
    led.end_experiment()
    plan["parent_fork"] = {
        k: fork.get(k)
        for k in ("parents", "agree", "lane_startup_s", "total_load_s", "fork_lanes_report_identical_to_pool")
    }

    # Step 2: replay recipes on the promising finds.
    out = os.path.join(outdir, "frontier-recipes.json")
    led.start_experiment(
        "bivariate-bicycle", seed=0, note="replay recipes", params={"config": "recipes"}, mode="novel_generation"
    )
    t0 = time.time()
    recipes = run_driver(
        "machine.experiments.frontier_search_run",
        [
            "--board",
            codes_dir,
            "--preset",
            "one-step",
            "--rounds",
            str(rounds),
            "--seed",
            "0",
            "--parent-cache",
            cache_dir,
            "--recipes",
            "--output",
            out,
        ],
        out_path=out,
    )
    led.spend(cpu_hours=(time.time() - t0) / 3600.0)
    led.record_screen(trials=None, d=None, backend="external", tool="code-calculus")
    led.record_verdict("not_run")
    led.end_experiment()
    plan["recipes"] = {"board_entries": recipes.get("board_entries"), "elapsed_seconds": recipes.get("elapsed_seconds")}

    # Step 3: the child dedup rate on one small parent.
    plan["dedup"] = dedup_rate(codes_dir, max_n, ("peel_graft", "add"))

    write_summary(led.summary(), os.path.join(outdir, "summary.json"))
    print(json.dumps(plan, indent=1, default=str))
    return plan


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--board-root", default=ROOT)
    ap.add_argument("--outdir", default="/tmp/opencode/cc-structured-fork-lanes")
    ap.add_argument("--max-n", type=int, default=60)
    ap.add_argument("--rounds", type=int, default=6)
    ap.add_argument("--run", action="store_true")
    args = ap.parse_args(argv)
    os.makedirs(args.outdir, exist_ok=True)
    first_experiment(args.board_root, args.outdir, args.max_n, args.rounds, dry_run=not args.run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
