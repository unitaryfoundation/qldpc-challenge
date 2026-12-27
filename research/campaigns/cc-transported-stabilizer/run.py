"""cc-transported-stabilizer: first-experiment driver (sketch).

Runs the calculus's own ``stabilizer_frontier_run`` four times over the
stabilizer board and the CSS crossing seeds, turning one fast path on each time:

- baseline: the default run (CSS-image screen on, no transported validation);
- ``--validate-transported``: a doubled or halved child is confirmed by
  validating the emitted logical, skipping the witness search;
- ``--no-css-images``: the local-Clifford-CSS screen stays on but the CSS-image
  routing is dropped, so the cost of the screen alone is visible;
- ``--recipes``: a replay recipe is attached to each promising find.

The pure-type Pauli search (``machine.pauli_search.pure_type_witnesses``) is
what the stabilizer sort uses for X/Y/Z logicals; the report separates the
logicals it finds by type. The transported bound is an upper bound, so a
promising child is still confirmed.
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


def evaluated_total(report):
    """Total candidates a ``FrontierSearch`` report evaluated.

    ``FrontierSearch.report`` carries no top-level ``evaluated``; the count
    lives in each source's stats block under ``sources``.
    """
    sources = report.get("sources") or {}
    return sum(int((s or {}).get("evaluated") or 0) for s in sources.values())


def configs(codes_dir, outdir, rounds, stabilizer_parents):
    common = ["--board", codes_dir, "--rounds", str(rounds), "--seed", "0"]
    if stabilizer_parents:
        common += ["--stabilizer-parents", stabilizer_parents]
    return [
        ("baseline", common),
        ("transported", common + ["--validate-transported"]),
        ("screen-only", common + ["--no-css-images"]),
        ("recipes", common + ["--validate-transported", "--recipes"]),
    ]


def first_experiment(board_root, outdir, rounds, stabilizer_parents, dry_run=True):
    campaign = load_campaign(os.path.join(HERE, "campaign.json"))
    codes_dir = os.path.join(board_root, "codes")
    plan = {"campaign": campaign.id, "rounds": rounds, "stabilizer_parents": stabilizer_parents}
    if dry_run:
        print(json.dumps({"plan": plan, "note": "dry run: pass --run to execute"}, indent=1))
        return plan

    led = Ledger(campaign, manifest=os.path.join(outdir, "manifest.json"), params={"rounds": rounds})
    for name, argv in configs(codes_dir, outdir, rounds, stabilizer_parents):
        out = os.path.join(outdir, "stabilizer-%s.json" % name)
        led.start_experiment(
            "cyclic-stabilizer",
            seed=0,
            params={"config": name},
            note="stabilizer frontier arm",
            mode="novel_generation",
        )
        t0 = time.time()
        report = run_driver("machine.experiments.stabilizer_frontier_run", argv + ["--report", out], out_path=out)
        led.spend(cpu_hours=(time.time() - t0) / 3600.0, candidates_screened=evaluated_total(report))
        led.record_screen(trials=None, d=None, backend="external", tool="code-calculus")
        led.record_verdict("not_run")
        led.end_experiment()
        plan[name] = {
            "evaluated": evaluated_total(report),
            "promising": len(report.get("promising") or []),
            "transported_validated": (report.get("validate_transported") or {}).get("validated"),
            "exact_check": report.get("exact_check"),
        }
    write_summary(led.summary(), os.path.join(outdir, "summary.json"))
    print(json.dumps(plan, indent=1, default=str))
    return plan


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--board-root", default=ROOT)
    ap.add_argument("--outdir", default="/tmp/opencode/cc-transported-stabilizer")
    ap.add_argument("--rounds", type=int, default=8)
    ap.add_argument("--stabilizer-parents", default="", help="comma-separated stabilizer board slugs")
    ap.add_argument("--run", action="store_true")
    args = ap.parse_args(argv)
    os.makedirs(args.outdir, exist_ok=True)
    first_experiment(args.board_root, args.outdir, args.rounds, args.stabilizer_parents, dry_run=not args.run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
