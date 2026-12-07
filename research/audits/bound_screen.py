#!/usr/bin/env python3
"""Hold claimed distances against counting bounds: a triage queue for re-measurement.

The rule and its levels are ``research/kit/bounds.py``'s (refuted, implausible,
suspect, ok); this script applies them to the board, to candidate files, and to
the board's own history of distance revisions, which is where the thresholds
come from. It runs no distance search and needs no accelerator: every number
comes from ``n``, ``k``, the claimed ``d`` and the code type.

    # rank the board's entries by how far the claim sits above the GV reference
    uv run python research/audits/bound_screen.py board [--min-status suspect] [--out FILE]

    # screen candidates before spending a search on them; exit 1 if any is
    # refuted or implausible
    uv run python research/audits/bound_screen.py check <candidate.json> ...

    # how the levels would have read the claims the board later revised
    uv run python research/audits/bound_screen.py backtest [--out FILE]

The ``board`` queue is an ordering for ``research/audits/leader_audit.py``, not a
finding: a suspect entry is one to re-measure first, and only a lighter witness
revises it (research/audits/README.md, Filing a distance revision).
"""

import argparse
import datetime
import glob
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "research", "kit"))

import bounds  # noqa: E402

REVISION = re.compile(r"Distance revision: \[\[(\d+),(\d+),(\d+)\]\] -> \[\[(\d+),(\d+),(\d+)\]\]")
_RANK = {s: i for i, s in enumerate(bounds.STATUSES)}


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def board_paths(root=ROOT):
    """Return the board's committed entries: ``codes/*.json`` tracked by git, or all of them outside a checkout."""
    try:
        out = subprocess.run(
            ["git", "-C", root, "ls-files", "codes/*.json"], capture_output=True, text=True, check=True
        ).stdout.split()
        if out:
            return [os.path.join(root, p) for p in out]
    except (OSError, subprocess.CalledProcessError):
        pass
    return sorted(glob.glob(os.path.join(root, "codes", "*.json")))


def screen_paths(paths, root=ROOT):
    """Return one row per readable code document with a distance: the bound record plus its path and family."""
    rows = []
    for p in paths:
        try:
            doc = _load(p)
        except (OSError, ValueError):
            continue
        rec = bounds.screen_doc(doc)
        if rec is None:
            continue
        rec["path"] = os.path.relpath(p, root)
        rec["family"] = doc.get("family")
        rows.append(rec)
    return rows


def ranked(rows, min_status="suspect"):
    """Return the rows at ``min_status`` or worse, most serious first, then by ratio."""
    cut = _RANK[min_status]
    keep = [r for r in rows if _RANK[r["status"]] <= cut]
    return sorted(keep, key=lambda r: (_RANK[r["status"]], -r["gv_ratio"], r["path"]))


def revisions(root=ROOT):
    """Return ``(n, k, d_old, d_new)`` for every distinct distance revision in the git history."""
    log = subprocess.run(["git", "-C", root, "log", "--format=%s"], capture_output=True, text=True, check=True).stdout
    seen = set()
    for m in REVISION.finditer(log):
        n, k, d0, n1, k1, d1 = map(int, m.groups())
        if (n, k) == (n1, k1):
            seen.add((n, k, d0, d1))
    return sorted(seen)


def backtest(root=ROOT):
    """Return how the levels read each revised claim before and after revision, and the board's base rate.

    A revision's code type is the standing entry's at the same ``(n, k)``; a pair
    the board no longer holds is read as CSS.
    """
    rows = screen_paths(board_paths(root), root)
    types = {(r["n"], r["k"]): r["code_type"] for r in rows}
    out = []
    for n, k, d0, d1 in revisions(root):
        ct = types.get((n, k), "CSS")
        before, after = bounds.screen(n, k, d0, ct), bounds.screen(n, k, d1, ct)
        out.append(
            {
                "n": n,
                "k": k,
                "d_claimed": d0,
                "d_revised": d1,
                "code_type": ct,
                "ratio_claimed": before["gv_ratio"],
                "ratio_revised": after["gv_ratio"],
                "status_claimed": before["status"],
                "status_revised": after["status"],
            }
        )
    judged = [r for r in rows if r["judged"]]

    def tally(items, key):
        return {s: sum(1 for r in items if r[key] == s) for s in bounds.STATUSES}

    return {
        "schema": "qldpc-bound-backtest/1",
        "recorded": datetime.date.today().isoformat(),
        "thresholds": {
            "min_n": bounds.MIN_N,
            "suspect_ratio": bounds.SUSPECT_RATIO,
            "implausible_ratio": bounds.IMPLAUSIBLE_RATIO,
        },
        "revisions": len(out),
        "claimed": tally(out, "status_claimed"),
        "revised": tally(out, "status_revised"),
        "board_judged": len(judged),
        "board": tally(judged, "status"),
        "rows": sorted(out, key=lambda r: -r["ratio_claimed"]),
    }


def _write(obj, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1)
        f.write("\n")


_KEEP = ("path", "n", "k", "d", "code_type", "family", "gv_d", "gv_ratio", "hamming_max_d", "status")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="bound_screen", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("board", help="rank the board's entries by the counting screen")
    b.add_argument("--min-status", choices=bounds.STATUSES, default="suspect")
    b.add_argument("--out", default=None, help="write the queue here as JSON")
    c = sub.add_parser("check", help="screen candidate files; exit 1 if any is refuted or implausible")
    c.add_argument("paths", nargs="+")
    c.add_argument("--json", action="store_true")
    t = sub.add_parser("backtest", help="read the board's distance revisions through the screen")
    t.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    if args.cmd == "board":
        rows = screen_paths(board_paths())
        queue = ranked(rows, args.min_status)
        for r in queue:
            print(f"{r['status']:<12} {r['gv_ratio']:>6.3f}x  [[{r['n']},{r['k']},{r['d']}]]  {r['path']}")
        print(f"\n{len(queue)} of {len(rows)} entries at {args.min_status} or worse")
        if args.out:
            _write(
                {
                    "schema": "qldpc-bound-screen/1",
                    "recorded": datetime.date.today().isoformat(),
                    "min_status": args.min_status,
                    "screened": len(rows),
                    "queue": [{k: r[k] for k in _KEEP} for r in queue],
                },
                args.out,
            )
        return 0

    if args.cmd == "check":
        rows = screen_paths(args.paths, root=os.getcwd())
        bad = [r for r in rows if r["status"] in ("refuted", "implausible")]
        if args.json:
            print(json.dumps(rows, indent=1))
        else:
            for r in rows:
                print(f"{r['status']:<12} {r['path']}: {bounds.describe(r)}")
        return 1 if bad else 0

    report = backtest()
    print(f"{report['revisions']} distance revisions in the history")
    print(f"  claimed values: {report['claimed']}")
    print(f"  revised values: {report['revised']}")
    print(f"board, {report['board_judged']} non-exact entries at n >= {bounds.MIN_N}: {report['board']}")
    if args.out:
        _write(report, args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
