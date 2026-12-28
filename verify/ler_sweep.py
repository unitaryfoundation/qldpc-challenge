"""Re-measure every circuit.ler claim on the board, in shards that account for each other.

verify_all.py re-measures the claims one after another, up to 120 s per basis
and about 200 s per claim on a hosted runner. That does not share a job with
the rest of the sweep: the weekly run of 2026-12-14 had 138 claims, about 7.7
hours of them, in a job capped at 130 minutes, and every weekly run that got
as far as this tier from 2026-11-09 on was cut off inside it. So the runs
that must measure every claim (the weekly one, a manual dispatch, a push for
which no covered commit is known) measure them here, as parallel jobs of
verify.yml, and pass verify_all.py --ler-elsewhere, which does everything else.

    ler_sweep.py --shard I/K --report R.json [--max-minutes M]
    ler_sweep.py --summarize 'reports/*.json' --expect K

The check is ler_verify.verify_ler, called as verify_all.py calls it: same
mode, same budget, one claim at a time, so a claim never shares the CPUs with
another one. One thing is added: a claim that ran out of its 120 s before it
could be judged is measured once more with SECOND_TRY_SECONDS. A claim that
was judged and disagrees fails at once, whatever its other basis did.

Shard I takes claims I, I+K, I+2K, ... of the board in path order. It opens
no new claim after --max-minutes, names the ones it did not reach, and fails.
The summary does not trust the shards to have divided the board correctly: it
lists the claims of its own checkout and fails unless every one of them was
measured exactly once, on this commit, and replicated.
"""

import argparse
import collections
import glob
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ler_verify import verify_ler
from verify_all import parse_shard

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The share of its budget a shard may use before the summary asks for another
# shard: the board can grow by half in a month.
HEADROOM = 0.6
# Seconds per basis for a claim the gate's budget could not judge. 88-6-6 needs
# about 1,700 shots on its X basis, at about a second each on one core.
SECOND_TRY_SECONDS = 900.0


def board_claims(root):
    """Return the slugs whose entry carries a circuit.ler claim, in path order.

    The condition is verify_all.py's. An entry that cannot be read raises: a
    claim that cannot be seen must not look like a claim that is not there.
    """
    slugs = []
    for path in sorted(glob.glob(os.path.join(root, "codes", "*.json"))):
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        if (doc.get("circuit") or {}).get("ler"):
            slugs.append(os.path.splitext(os.path.basename(path))[0])
    return slugs


def head_commit(root):
    """Return the commit checked out at `root`."""
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True
    ).stdout.strip()


def only_ran_out_of_time(report):
    """Return True when every failed check of ``report`` is a basis no point of which could be judged.

    False when any point disagrees with its claim, or when anything else failed.
    """
    computed = report.get("computed") or {}
    points = [p for side in computed.values() for p in side["points"].values()]
    if any(p["status"] not in ("verified", "deferred") for p in points):
        return False
    failed = [c for c in report["checks"] if not c["ok"]]
    return bool(failed) and all(
        "_ler_replicated" in c["check"]
        and any(p["status"] == "deferred" for p in computed.get(c["check"][0], {"points": {}})["points"].values())
        for c in failed
    )


def measure(root, slug):
    """Return the record of one claim: whether it replicated, and what failed if not."""
    started = time.monotonic()
    second_try = False
    try:
        with open(os.path.join(root, "codes", slug + ".json"), encoding="utf-8") as f:
            doc = json.load(f)
        circuits = os.path.join(root, "circuits", slug)
        report = verify_ler(doc, circuits)
        if report["ok"] is not True and only_ran_out_of_time(report):
            second_try = True
            print(f"      {slug}  out of time; measuring again with {SECOND_TRY_SECONDS:.0f} s per basis", flush=True)
            report = verify_ler(doc, circuits, budget=SECOND_TRY_SECONDS)
        ok = report["ok"] is True
        failed = [f"{c['check']}: {c['detail']}" for c in report["checks"] if not c["ok"]]
    except Exception as e:  # noqa: BLE001 -- a check that did not finish is a failure of this claim
        ok, failed = False, [f"{type(e).__name__}: {e}"]
    seconds = round(time.monotonic() - started, 1)
    return {"slug": slug, "ok": ok, "failed": failed, "seconds": seconds, "second_try": second_try}


def run_shard(root, shard, report_path, max_minutes=None):
    """Measure one shard's claims and write its report; exit 0 only if all replicated."""
    i, k = parse_shard(shard)
    mine = board_claims(root)[i::k]
    rep = {
        "shard": shard,
        "commit": head_commit(root),
        "max_minutes": max_minutes,
        "results": [],
        "unreached": list(mine),
    }

    def write():
        with open(report_path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(rep, f, indent=1)
        os.replace(report_path + ".tmp", report_path)

    print(f"shard {shard}: {len(mine)} claims", flush=True)
    write()
    started = time.monotonic()
    for slug in mine:
        if max_minutes is not None and time.monotonic() - started >= 60 * max_minutes:
            print(f"stopped at the {max_minutes:g}-minute budget; not reached: {', '.join(rep['unreached'])}")
            break
        res = measure(root, slug)
        rep["results"].append(res)
        rep["unreached"].remove(slug)
        # Written after every claim, so that a job killed from outside still
        # shows the summary how far it got.
        write()
        print(
            f"{'PASS' if res['ok'] else 'FAIL'}  {slug}  {res['seconds']:.0f} s"
            + ("" if res["ok"] else "  -> " + "; ".join(res["failed"])),
            flush=True,
        )
    return 0 if not rep["unreached"] and all(r["ok"] for r in rep["results"]) else 1


def summarize(root, pattern, expect):
    """Compare the shard reports with the board and return 0 only if they cover it."""
    claims = board_claims(root)
    commit = head_commit(root)
    reports = []
    for path in sorted(glob.glob(pattern)):
        with open(path, encoding="utf-8") as f:
            reports.append(json.load(f))
    problems, notes = [], []
    want = [f"{i}/{expect}" for i in range(expect)]
    got = [r["shard"] for r in reports]
    if sorted(got) != sorted(want):
        problems.append(f"expected one report from each of {expect} shards, got: {', '.join(sorted(got)) or 'none'}")
    lines = ["| shard | measured | failed | not reached | minutes |", "|---|---|---|---|---|"]
    for r in sorted(reports, key=lambda r: r["shard"]):
        bad = [x for x in r["results"] if x["ok"] is not True]
        minutes = sum(x["seconds"] for x in r["results"]) / 60
        lines.append(f"| {r['shard']} | {len(r['results'])} | {len(bad)} | {len(r['unreached'])} | {minutes:.0f} |")
        if r["commit"] != commit:
            problems.append(f"shard {r['shard']} measured commit {r['commit']}, not {commit}")
        problems += [f"{x['slug']} did not replicate: {'; '.join(x['failed'])}" for x in bad]
        if r["max_minutes"] and minutes > HEADROOM * r["max_minutes"]:
            notes.append(
                f"shard {r['shard']} used {minutes:.0f} of its {r['max_minutes']:g} minutes; "
                "add a shard to ler-sweep in verify.yml before it runs out"
            )
    seen = collections.Counter(x["slug"] for r in reports for x in r["results"])
    missing = [s for s in claims if not seen[s]]
    if missing:
        problems.append(f"{len(missing)} of {len(claims)} claims not measured: {', '.join(missing)}")
    twice = sorted(s for s, n in seen.items() if n > 1)
    if twice:
        problems.append(f"measured more than once: {', '.join(twice)}")
    unknown = sorted(set(seen) - set(claims))
    if unknown:
        problems.append(f"measured but not a claim on this commit: {', '.join(unknown)}")
    lines.append("")
    lines += [f"- {p}" for p in problems]
    slow = sorted(x["slug"] for r in reports for x in r["results"] if x.get("second_try"))
    if slow:
        lines.append(f"- needed a second try with {SECOND_TRY_SECONDS:.0f} s per basis: {', '.join(slow)}")
    if not problems:
        lines.append(f"All {len(claims)} circuit.ler claims were measured once at {commit} and replicated.")
    text = "\n".join(lines)
    print(text)
    for note in notes:
        print(f"::warning title=The LER sweep is running out of room::{note}")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write("## LER sweep\n\n" + "\n".join([text, *notes]) + "\n")
    return 1 if problems else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", default=ROOT, help="tree holding codes/ and circuits/ (default: this checkout)")
    ap.add_argument("--shard", metavar="I/K", help="measure claims I, I+K, I+2K, ... of the board in path order")
    ap.add_argument("--report", metavar="PATH", help="where a shard writes its report")
    ap.add_argument("--max-minutes", type=float, metavar="M", help="open no new claim after this long, and fail")
    ap.add_argument("--summarize", metavar="GLOB", help="check the shard reports against the board")
    ap.add_argument("--expect", type=int, metavar="K", help="how many shards there were")
    args = ap.parse_args(argv)
    if (args.shard is None) == (args.summarize is None):
        ap.error("pass one of --shard and --summarize")
    if args.shard is not None:
        try:
            parse_shard(args.shard)
        except ValueError as e:
            ap.error(str(e))
        if not args.report:
            ap.error("--shard needs --report")
        return run_shard(args.root, args.shard, args.report, args.max_minutes)
    if not args.expect or args.expect < 1:
        ap.error("--summarize needs --expect K")
    return summarize(args.root, args.summarize, args.expect)


if __name__ == "__main__":
    sys.exit(main())
