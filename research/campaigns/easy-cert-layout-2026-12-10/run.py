#!/usr/bin/env python3
"""Runner for easy-cert-layout-2026-12-10.

Phase A certifies the selected band (research/certs/certify_sweep.py run,
tropidist+sat, three parallel slug chunks), phase B lays out the same band
(research/local2d/layout_sweep.py run, two parallel chunks, staged under
research/out/layout_sweep). Nothing is filed into certs/ or codes/: this is
an unattended staging run; a human reviews the staged artefacts and files
them via the weekly workflows if they accept them.

Run from the repository root:

    export PATH="$HOME/kissat/build:$HOME/drat-trim:$PATH"
    export PATH="$HOME/.local/bin:$PATH"
    uv run --extra research python research/campaigns/easy-cert-layout-2026-12-10/run.py
"""

import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path[:0] = [os.path.join(ROOT, "research", "kit")]

from campaign import Ledger, load_campaign, write_summary  # noqa: E402

CAMP = os.path.join(HERE, "campaign.json")
OUT = os.path.join(HERE, "out")
CERT_OUT = os.path.join(OUT, "certs")
LAY_OUT = os.path.join(OUT, "layouts")
TLIM = 120  # seconds per solve
ENTRY_SECONDS = 120  # wall clock per entry in the layout sweep
CHUNKS_CERT = 3
CHUNKS_LAYOUT = 2
BAND = json.load(open(os.path.join(OUT, "band_slugs.json")))


def chunk(lst, n):
    k, m = divmod(len(lst), n)
    return [lst[i * k + min(i, m) : (i + 1) * k + min(i + 1, m)] for i in range(n)]


def run_chunks(cmd_template, slugs, n, log_dir, tag):
    """Run one sweep command over n parallel slug chunks; return per-chunk procs."""
    os.makedirs(log_dir, exist_ok=True)
    procs = []
    for i, part in enumerate(chunk(slugs, n)):
        if not part:
            continue
        argv = cmd_template.format(
            slugs=" ".join(part),
            attempts=os.path.join(log_dir, f"attempts_{tag}_{i}.jsonl"),
            outdir=os.path.join(log_dir, f"out_{tag}_{i}"),
        )
        log = open(os.path.join(log_dir, f"{tag}_{i}.log"), "w")
        p = subprocess.Popen(argv, shell=True, stdout=log, stderr=subprocess.STDOUT, cwd=ROOT)
        procs.append((i, len(part), p, log))
    return procs


def main():
    os.makedirs(OUT, exist_ok=True)
    camp = load_campaign(CAMP)
    led = Ledger(
        camp,
        journal=os.path.join(OUT, "ledger.jsonl"),
        manifest=os.path.join(OUT, "manifest.json"),
        params={
            "tlim": TLIM,
            "entry_seconds": ENTRY_SECONDS,
            "cert_processes": CHUNKS_CERT,
            "layout_processes": CHUNKS_LAYOUT,
            "band_size": len(BAND),
        },
    )

    # ---- Phase A: certification --------------------------------------
    exp = led.start_experiment(
        "other",
        seed=None,
        note=f"certification of the {len(BAND)}-entry band (queue band A records,"
        " layoutless, no certificate), tropidist+sat",
        mode="novel_generation",
        params={"backend": "tropidist+sat", "tlim": TLIM, "ladder": None, "processes": CHUNKS_CERT, "slugs": BAND},
    )
    t0 = time.monotonic()
    tpl = (
        f"uv run --extra research python research/certs/certify_sweep.py run"
        f" --slugs {{slugs}} --tlim {TLIM} --backend tropidist+sat"
        f" --tropidist {os.path.expanduser('~')}/tropidist"
        f" --job-seconds 3000 --attempts {{attempts}} --out-dir {{outdir}}"
    )
    procs = run_chunks(tpl, BAND, CHUNKS_CERT, CERT_OUT, "cert")
    rows = []
    for i, size, p, log in procs:
        p.wait()
        log.close()
        af = os.path.join(CERT_OUT, f"attempts_cert_{i}.jsonl")
        if os.path.exists(af):
            rows += [json.loads(row) for row in open(af)]
    wall = (time.monotonic() - t0) / 3600
    outcomes = {}
    for r in rows:
        outcomes[r.get("outcome")] = outcomes.get(r.get("outcome"), 0) + 1
    led.spend(cpu_hours=wall * CHUNKS_CERT, candidates_screened=len(rows), walltime_hours=wall)
    led.record_screen(trials=max(1, len(rows)), backend="tropidist+sat")
    if rows:
        exp["note"] += f"; outcomes {json.dumps(outcomes, sort_keys=True)}"
    else:
        led.record_error(
            "certification sweep produced no attempts",
            "all chunks exited without writing attempt rows; see out/certs/*.log",
        )
    led.end_experiment()
    print("cert outcomes:", outcomes)

    # ---- Phase B: layouts ---------------------------------------------
    # Skip entries the certification phase refuted (a lighter logical found):
    # a refuted entry's layout is still placeable, but its board row changes.
    refuted = {r["slug"] for r in rows if r.get("outcome") == "refuted"}
    lay_slugs = [s for s in BAND if s not in refuted]
    exp = led.start_experiment(
        "other",
        seed=None,
        note=f"2D layout sweep over the {len(lay_slugs)}-entry band"
        " (research/local2d/layout_sweep.py, cheap stages first)",
        mode="novel_generation",
        params={
            "entry_seconds": ENTRY_SECONDS,
            "processes": CHUNKS_LAYOUT,
            "stages": "scan fold hinge tri",
            "slugs": lay_slugs,
        },
    )
    t0 = time.monotonic()
    tpl = (
        f"uv run --extra research python research/local2d/layout_sweep.py run"
        f" --slugs {{slugs}} --entry-seconds {ENTRY_SECONDS} --credit @MathysRennela"
        f" --job-seconds 3000 --attempts {{attempts}} --out-dir {{outdir}}"
    )
    procs = run_chunks(tpl, lay_slugs, CHUNKS_LAYOUT, LAY_OUT, "lay")
    lrows = []
    for i, size, p, log in procs:
        p.wait()
        log.close()
        af = os.path.join(LAY_OUT, f"attempts_lay_{i}.jsonl")
        if os.path.exists(af):
            lrows += [json.loads(row) for row in open(af)]
    wall = (time.monotonic() - t0) / 3600
    lout = {}
    accepted = []
    for r in lrows:
        lout[r.get("outcome")] = lout.get(r.get("outcome"), 0) + 1
        if r.get("outcome") == "accepted":
            accepted.append(r["slug"])
    led.spend(cpu_hours=wall * CHUNKS_LAYOUT, candidates_screened=len(lrows), walltime_hours=wall)
    led.record_screen(trials=max(1, len(lrows)), backend="structural")
    if lrows:
        exp["note"] += f"; outcomes {json.dumps(lout, sort_keys=True)}; accepted {accepted}"
    else:
        led.record_error(
            "layout sweep produced no attempts",
            "both chunks exited without writing attempt rows; see out/layouts/*.log",
        )
    led.end_experiment()
    print("layout outcomes:", lout)

    # ---- Negatives -----------------------------------------------------
    misses = [r for r in lrows if r.get("outcome") == "miss"]
    if misses:
        led.record_negative(
            f"{len(misses)} of {len(lrows)} band entries not placed at {ENTRY_SECONDS} s per entry",
            "the same cheap stages (torus scan, fold, hinge) that placed the rest ran their wall clock"
            " out on these; slugs in out/layouts/attempt rows",
            assumptions=[
                "band: queue band A records, layoutless, n <= 300, d <= 12",
                f"{ENTRY_SECONDS} s per entry, stages scan/fold/hinge/tri",
                "2 CPU workers on a 6-core laptop",
            ],
            revisit_if="a longer per-entry budget, or the tri stage seeded differently",
        )
    timeouts = [r for r in rows if r.get("outcome") == "timeout"]
    errors = [r for r in rows if r.get("outcome") == "error"]
    if errors:
        led.record_error(
            f"{len(errors)} certification attempts errored",
            "; ".join(f"{r['slug']}: {(r.get('note') or '')[:120]}" for r in errors[:5]),
        )
    if timeouts:
        led.record_negative(
            f"{len(timeouts)} of {len(rows)} band entries not certified at {TLIM} s per solve",
            "tropidist+sat ran its per-solve cap out; the queue's band A median is 0.1 s/side,"
            " so these are the band's own outliers",
            assumptions=[
                "band: queue band A records, layoutless, n <= 300, d <= 12",
                f"tlim {TLIM} s per solve, no ladder",
                "3 CPU workers on a 6-core laptop",
            ],
            revisit_if="a larger tlim, or the SAT ladder at partial depths",
        )

    write_summary(led.summary(), os.path.join(HERE, "summary.json"))
    print("summary written")


if __name__ == "__main__":
    main()
