"""cc-certified-seed-lanes: first-experiment driver (sketch).

Three calculus drivers, one per feature the campaign exploits:

- certificate seeding: ``frontier_search_run`` with ``--certs DIR
  --cert-lower-bounds --board-pin SHA`` versus the same run without them;
- lower-bound routing: ``bench_remeasures_avoided``, which runs the same
  ``FrontierSearch`` twice, once with ``skip_confirm_when_certified=True``, and
  reports the ``remeasures_avoided`` block and the ``FactorSource(read_cells=True)``
  cell routing;
- staged confirmation: ``bench_staged_confirm``, which confirms rung by rung on
  the gate's ladder.

A configuration that changes a verdict is a seeding bug, not a find. The
default ``skip_audit="first-per-input"`` still fully confirms the first
candidate resting on each input, so a false bound is caught.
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


def board_pin(board_root):
    """Return the board commit to record in each certificate's source."""
    proc = subprocess.run(["git", "-C", board_root, "rev-parse", "HEAD"], capture_output=True, text=True, check=False)
    return proc.stdout.strip() or None


def cert_seeding_arms(codes_dir, certs_dir, pin, outdir, rounds):
    common = ["--board", codes_dir, "--preset", "one-step", "--rounds", str(rounds), "--seed", "0"]
    arms = [("flat", list(common))]
    certs = ["--certs", certs_dir, "--cert-lower-bounds"]
    if pin:
        certs += ["--board-pin", pin]
    arms.append(("certs", common + certs))
    # --confirm-depths are trial-count rungs (a truncated gate ladder), not depths.
    staged = ["--confirm", "staged", "--confirm-depths", "2000,20000,200000"]
    arms.append(("staged", common + staged))
    arms.append(("certs+staged", common + certs + staged))
    return arms


def first_experiment(board_root, outdir, gate_root, rounds, dry_run=True):
    campaign = load_campaign(os.path.join(HERE, "campaign.json"))
    codes_dir = os.path.join(board_root, "codes")
    certs_dir = os.path.join(board_root, "certs")
    plan = {"campaign": campaign.id, "rounds": rounds, "board_pin": board_pin(board_root)}
    if dry_run:
        print(json.dumps({"plan": plan, "note": "dry run: pass --run to execute"}, indent=1))
        return plan

    led = Ledger(
        campaign,
        manifest=os.path.join(outdir, "manifest.json"),
        params={"rounds": rounds, "board_pin": plan["board_pin"]},
    )

    # Arm 1: certificate seeding and staged confirmation on the frontier run.
    for name, argv in cert_seeding_arms(codes_dir, certs_dir, plan["board_pin"], outdir, rounds):
        out = os.path.join(outdir, "frontier-%s.json" % name)
        led.start_experiment(
            "bivariate-bicycle",
            seed=0,
            params={"config": name},
            note="certificate-seeding arm",
            mode="novel_generation",
        )
        t0 = time.time()
        report = run_driver("machine.experiments.frontier_search_run", argv + ["--output", out], out_path=out)
        led.spend(cpu_hours=(time.time() - t0) / 3600.0)
        led.record_screen(trials=None, d=None, backend="external", tool="code-calculus")
        led.record_verdict("not_run")
        led.end_experiment()
        plan[name] = {
            "certificate_seeding": report.get("certificate_seeding"),
            "board_entries": report.get("board_entries"),
            "elapsed_seconds": report.get("elapsed_seconds"),
        }

    # Arm 2: lower-bound routing (skip_confirm_when_certified + read_cells).
    led.start_experiment(
        "bivariate-bicycle",
        seed=0,
        note="lower-bound routing",
        params={"config": "remeasures-avoided"},
        mode="novel_generation",
    )
    t0 = time.time()
    routed = run_driver(
        "machine.experiments.bench_remeasures_avoided",
        ["--board", board_root, "--out", os.path.join(outdir, "remeasures-avoided.json")],
        out_path=os.path.join(outdir, "remeasures-avoided.json"),
    )
    led.spend(cpu_hours=(time.time() - t0) / 3600.0)
    led.record_screen(trials=None, d=None, backend="external", tool="code-calculus")
    led.record_verdict("not_run")
    led.end_experiment()
    plan["remeasures_avoided"] = routed

    # Arm 3: staged confirmation benchmarked against the flat ladder.
    if gate_root:
        led.start_experiment(
            "bivariate-bicycle",
            seed=0,
            note="staged confirmation",
            params={"config": "staged-confirm"},
            mode="novel_generation",
        )
        t0 = time.time()
        staged = run_driver(
            "machine.experiments.bench_staged_confirm",
            [codes_dir, "--gate", gate_root, "--output", os.path.join(outdir, "staged-confirm.json")],
            out_path=os.path.join(outdir, "staged-confirm.json"),
        )
        led.spend(cpu_hours=(time.time() - t0) / 3600.0)
        led.record_screen(trials=None, d=None, backend="external", tool="code-calculus")
        led.record_verdict("not_run")
        led.end_experiment()
        plan["staged_confirm"] = staged
    else:
        plan["staged_confirm"] = "skipped: pass --gate-root to run it"

    write_summary(led.summary(), os.path.join(outdir, "summary.json"))
    print(json.dumps(plan, indent=1, default=str))
    return plan


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--board-root", default=ROOT)
    ap.add_argument("--gate-root", default=None, help="qldpc-challenge checkout for the staged-confirm gate")
    ap.add_argument("--outdir", default="/tmp/opencode/cc-certified-seed-lanes")
    ap.add_argument("--rounds", type=int, default=8)
    ap.add_argument("--run", action="store_true")
    args = ap.parse_args(argv)
    os.makedirs(args.outdir, exist_ok=True)
    first_experiment(args.board_root, args.outdir, args.gate_root, args.rounds, dry_run=not args.run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
