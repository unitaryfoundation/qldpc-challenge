#!/usr/bin/env python3
"""Report how much each code adds to the frontier, for information only.

"Board-advancing" is yes or no: a code that extends the frontier by one point
gets the same label as one that moves it a long way. This script gives the size:

* ``adds``: the volume of (n, k, d) that the code covers and no other entry of
  its track cell does, at its own check weight and over the sizes the board
  accepts. It is ``blocking_rank.blocked`` summed over all distances, in log2
  units. It is what the board would lose without the code.
* ``beats``: how many entries of the board the code dominates.

    # the entries that landed since a date or commit, largest first
    uv run python research/audits/frontier_share.py landed --since 2026-12-20

    # named entries
    uv run python research/audits/frontier_share.py entry 144-12-12 337-43-70

    # codes that are not on the board yet
    uv run python research/audits/frontier_share.py candidate <candidate.json> ...

This ranks nothing and is no threshold. Any undominated code is worth
submitting (AGENTS.md, The motto), however little it adds. ``adds`` takes each
distance as claimed, so an inflated claim scores high: see ``blocking_rank.py``.
It also depends on what else is on the board, and falls as neighbours land.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import blocking_rank as br  # noqa: E402
import reopened as ro  # noqa: E402


def share(targets, board):
    """Return the target rows with ``adds``, ``beats`` and ``above``, in order.

    A target is measured against the board without itself. ``above`` is the
    share of the board's contributing entries that add less than it does.
    """
    everyone = [float(v.sum()) for v in br.blocked(board)]
    scale = sorted(v for v in everyone if v > 0)
    at = {b["slug"]: i for i, b in enumerate(board)}
    out = []
    for t in targets:
        i = at.get(t["slug"]) if not t.get("candidate") else None
        adds = everyone[i] if i is not None else float(br.blocked([*board, t])[-1].sum())
        others = [b for b in board if b["slug"] != t["slug"] or t.get("candidate")]
        beats = sum(ro.covers(t, b) and bool(ro.frontier.dominators(b, [t])) for b in others)
        above = sum(v < adds for v in scale) / len(scale) if scale else 0.0
        now = ro.frontier.novelty(t, others)
        out.append({**t, "adds": adds, "beats": beats, "above": above, "blocked_by": now["dominated_by"] + now["ties"]})
    return out


def landed_slugs(since, ref):
    """Return the slugs of the entries on ``ref`` that were not on the board at ``since``.

    Compared by checks, so a renamed or revised entry does not count as new.
    """
    if not ro.resolves(since):
        day = since if " " in since else f"{since} 00:00"
        since = ro.git("rev-list", "-1", "--first-parent", f"--before={day}", ref).strip()
        if not since:
            sys.exit(f"no commit on {ref} that early")
    rows = ro.Rows()
    before = {r["checks"] for r in rows.load(ro.board_blobs(since))}
    return {r["slug"] for r in rows.load(ro.board_blobs(ref)) if r["checks"] not in before}


def read_candidate(path):
    with open(path, encoding="utf-8") as f:
        return {**ro.summarize(json.load(f)), "slug": ro.slug_of(path), "candidate": True}


def show(rows, top):
    print(f"{'claim':<20}{'w':>3}  {'adds':>8}  {'above':>5}  {'beats':>5}  entry (cell)")
    for r in rows[:top]:
        claim = f"[[{r['n']},{r['k']},{r['d']}]]"
        note = f"; held by {r['blocked_by'][0]}" if r["blocked_by"] else ""
        print(
            f"{claim:<20}{r['w']:>3}  {r['adds']:>8.4f}  {r['above']:>5.0%}  {r['beats']:>5}"
            f"  {r['slug']} ({ro.cell(r)}{note})"
        )
    if len(rows) > top:
        print(f"  ... and {len(rows) - top} more (--top)")
    print("\nadds: volume no other entry covers; above: share of contributing entries that add less.")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("landed", help="entries that landed since a date or commit")
    p.add_argument("--since", required=True)
    p.add_argument("--top", type=int, default=20)
    p = sub.add_parser("entry", help="named board entries")
    p.add_argument("slugs", nargs="+")
    p = sub.add_parser("candidate", help="code files that are not on the board")
    p.add_argument("files", nargs="+")
    for p in sub.choices.values():
        p.add_argument("--board", help="git ref of the board (default: upstream/main, then origin/main)")
    args = ap.parse_args(argv)

    ref = args.board or ro.default_board()
    board = ro.Rows().load(ro.board_blobs(ref))
    print(f"board: {ref} ({ro.git('log', '-1', '--format=%h, %cs', ref).strip()}), {len(board)} entries")
    if args.cmd == "candidate":
        targets = [read_candidate(path) for path in args.files]
    else:
        wanted = set(args.slugs) if args.cmd == "entry" else landed_slugs(args.since, ref)
        targets = [b for b in board if b["slug"] in wanted]
        missing = wanted - {t["slug"] for t in targets}
        if missing:
            ap.error(f"not on {ref}: {', '.join(sorted(missing))}")
    rows = sorted(share(targets, board), key=lambda r: (-r["adds"], r["slug"]))
    if args.cmd == "landed":
        some = sum(r["adds"] > 0 for r in rows)
        print(f"landed since {args.since}: {len(rows)} codes, {some} of which cover something no other entry does")
    print()
    show(rows, getattr(args, "top", len(rows)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
