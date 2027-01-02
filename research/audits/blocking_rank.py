#!/usr/bin/env python3
"""Rank the board's distance claims by what an inflated one would wrongly block.

An entry blocks every candidate it dominates, so an inflated distance on an
entry that alone closes a large region costs more than one on an entry whose
neighbours close the same region. This script orders the claims to re-measure
first by both how much they block and how high they claim:

    score = freed(E) * (d / d_GV)^4

* ``freed(E)`` is the volume that E alone blocks at distances within 10% of its
  claim: what would open if the claim fell by 10%. It counts only the sizes the
  board accepts, at E's own check weight and in E's own cell. Volume is in log2
  units of n, k and d, so that it does not favour codes with a large k.
* ``d / d_GV`` is the suspicion ratio of ``research/kit/bounds.py``.

Claims with an exact certificate, and codes under ``bounds.MIN_N`` qubits, where
the ratio is too coarse to read, are left out.

    # the audit queue
    uv run python research/audits/blocking_rank.py board [--top 25] [--json-out FILE]

    # rank the board as it stood on a date, then score that ranking on the
    # revisions that landed since
    uv run python research/audits/blocking_rank.py backtest --at 2026-11-01

The queue is an ordering for ``research/audits/leader_audit.py`` and no finding:
only a lighter witness revises an entry. The board is read from a git ref
(``--board``, default as in ``reopened.py``), and nothing is fetched.
"""

import argparse
import functools
import json
import math
import os
import random
import subprocess
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import reopened as ro  # noqa: E402

FALL = 0.10
POWER = 4
BUDGETS = (50, 100, 200, 400)

gv = functools.lru_cache(maxsize=None)(ro.bounds.gv_reference)


# --- blocked volume -------------------------------------------------------


def _merge(a1, a2, b1, b2):
    """Return the two largest values of two disjoint sets, given the two largest of each."""
    return np.maximum(a1, b1), np.maximum(np.minimum(a1, b1), np.maximum(a2, b2))


def second_cover(rows, n_max, d_max):
    """Return ``S[d, n]``: the second-largest k among the rows of size at most n and distance at least d.

    An entry E alone covers k at (n, d) exactly when ``S[d, n] < k <= E.k``: if
    another entry reached k there too, the second-largest would be at least k.
    """
    first = np.zeros((d_max + 1, n_max + 1), dtype=int)
    second = np.zeros_like(first)
    for r in rows:
        at = (r["d"], r["n"])
        first[at], second[at] = _merge(first[at], second[at], r["k"], 0)
    for n in range(1, n_max + 1):
        first[:, n], second[:, n] = _merge(first[:, n], second[:, n], first[:, n - 1], second[:, n - 1])
    for d in range(d_max - 1, -1, -1):
        first[d], second[d] = _merge(first[d], second[d], first[d + 1], second[d + 1])
    return second


def _steps(m):
    """Return the log2 width of each integer 0..m, with 0 for 0."""
    x = np.arange(m + 1)
    return np.where(x > 0, np.log2((x + 1) / np.maximum(x, 1)), 0.0)


def accepted(w, d_max, n_max):
    """Return the boolean grid ``[d, n]`` of the sizes the board accepts at check weight ``w``."""
    return np.array([[ro.qv.admissible(n, w, d) for n in range(n_max + 1)] for d in range(d_max + 1)])


def blocked(board):
    """Return, for each board row, the volume it alone blocks at each distance ``0..d``."""
    n_max, d_max = max(r["n"] for r in board), max(r["d"] for r in board)
    n_max = max(n_max, ro.qv.MAX_N)
    n_steps, d_steps = _steps(n_max), _steps(d_max)
    groups, out = {}, [None] * len(board)
    for i, r in enumerate(board):
        groups.setdefault((r["code_type"], r["w"], r["weight_class"], r["locality_class"]), []).append(i)
    for (_, w, _, _), members in groups.items():
        head = board[members[0]]
        rivals = [b for b in board if b["w"] <= w and ro.frontier.in_cell(head, b)]
        second = second_cover(rivals, n_max, d_max)
        ok = accepted(w, d_max, n_max)
        for i in members:
            n, k, d = (board[i][f] for f in "nkd")
            others = np.minimum(second[: d + 1, n:], k)
            volume = np.log2((k + 1) / (others + 1)) * n_steps[n:] * ok[: d + 1, n:]
            out[i] = volume.sum(axis=1) * d_steps[: d + 1]
    return out


def freed(by_d, d_new):
    """Return the volume that opens when a claim falls to ``d_new``."""
    return float(by_d[d_new + 1 :].sum())


def fallen(d):
    """Return the claim after a fall of ``FALL``, by at least one."""
    return max(0, min(d - 1, math.floor(d * (1 - FALL) + 1e-9)))


def ratio(r):
    return r["d"] / gv(r["n"], r["k"], r["code_type"])


# --- the ranking ----------------------------------------------------------


def exact_slugs(ref, board):
    """Return the entries whose certificate at ``ref`` proves the claimed distance."""
    blobs = []
    for line in ro.git("ls-tree", "-r", ref, "--", "certs/").splitlines():
        meta, path = line.split("\t")
        if path.count("/") == 1 and path.endswith(".json"):
            blobs.append((ro.slug_of(path), meta.split()[2]))
    claims = {b["slug"]: b["d"] for b in board}
    blobs = [(slug, oid) for slug, oid in blobs if slug in claims]
    feed = "".join(f"{oid}\n" for _, oid in blobs).encode()
    cmd = ["git", "-C", ro.ROOT, "cat-file", "--batch"]
    raw = subprocess.run(cmd, input=feed, capture_output=True, check=True).stdout
    out, at = set(), 0
    for slug, _ in blobs:
        end = raw.index(b"\n", at)
        size = int(raw[at:end].split()[2])
        cert = json.loads(raw[end + 1 : end + 1 + size])
        at = end + 1 + size + 1
        if cert.get("d_exact") and cert.get("d", claims[slug]) == claims[slug]:
            out.add(slug)
    return out


def rank(board, exact=()):
    """Return the claims worth re-measuring, highest score first, with the parts of the score."""
    out = []
    for r, by_d in zip(board, blocked(board), strict=True):
        if r["n"] < ro.bounds.MIN_N or r["slug"] in exact:
            continue
        opened, high = freed(by_d, fallen(r["d"])), ratio(r)
        out.append({**r, "d_fallen": fallen(r["d"]), "freed": opened, "ratio": high, "score": opened * high**POWER})
        out[-1]["by_d"] = by_d
    out.sort(key=lambda r: (-r["score"], -r["ratio"], r["slug"]))
    return out


def cmd_board(args):
    ref = args.board or ro.default_board()
    board = ro.Rows().load(ro.board_blobs(ref))
    exact = exact_slugs(ref, board)
    ranked = rank(board, exact)
    commit = ro.git("log", "-1", "--format=%h, %cs", ref).strip()
    live = [r for r in ranked if r["score"] > 0]
    print(f"board: {ref} ({commit}), {len(board)} entries, {len(exact)} of them certified exact")
    print(f"ranked: {len(ranked)} uncertified claims at n >= {ro.bounds.MIN_N}; {len(live)} block something alone\n")
    total = sum(r["score"] for r in live) or 1
    print(f"{'#':>4}  {'claim':<20}{'w':>3}  {'freed':>7}  {'d/d_GV':>6}  {'score':>7}  {'cum':>4}  entry (cell)")
    running = 0
    for i, r in enumerate(live[: args.top], 1):
        running += r["score"]
        claim = f"[[{r['n']},{r['k']},{r['d']}]]"
        print(
            f"{i:>4}  {claim:<20}{r['w']:>3}  {r['freed']:>7.4f}  {r['ratio']:>6.2f}  {r['score']:>7.4f}"
            f"  {running / total:>4.0%}  {r['slug']} ({ro.cell(r)})"
        )
    if args.json_out:
        keep = [{f: v for f, v in r.items() if f not in ("by_d", "checks")} for r in live]
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump({"schema": "qldpc-blocking-rank/1", "board": commit, "rows": keep}, f, indent=1)
            f.write("\n")


# --- the backtest ---------------------------------------------------------


def orderings(ranked):
    """Return the rankings the backtest compares, as ``{name: key}`` with larger first."""
    rng = random.Random(0)
    return {
        "score": lambda r: r["score"],
        "ratio alone": lambda r: r["ratio"],
        "freed alone": lambda r: r["freed"],
        "largest d": lambda r: r["d"],
        "largest n": lambda r: r["n"],
        "random": lambda r: rng.random(),
    }


def cmd_backtest(args):
    ref = args.board or ro.default_board()
    then = ro.git("rev-list", "-1", "--first-parent", f"--before={args.at} 00:00", ref).strip()
    if not then:
        sys.exit(f"no commit on {ref} before {args.at}")
    rows = ro.Rows()
    old = rows.load(ro.board_blobs(then))
    ranked = rank(old, exact_slugs(then, old))
    lowest = {}
    for r in rows.load(ro.board_blobs(ref)) + rows.load(ro.replaced_blobs(then, ref)):
        lowest[r["checks"]] = min(r["d"], lowest.get(r["checks"], r["d"]))
    truth = {
        r["slug"]: freed(r["by_d"], lowest[r["checks"]]) for r in ranked if lowest.get(r["checks"], r["d"]) < r["d"]
    }
    total = sum(truth.values())
    print(f"board on {args.at}: {then[:9]}, {len(ranked)} uncertified claims at n >= {ro.bounds.MIN_N}")
    print(f"revised down since: {len(truth)}, of which {sum(v > 0 for v in truth.values())} blocked something alone\n")
    if not total:
        return
    print(f"{'ranking':<13}" + "".join(f"{'top ' + str(m):>16}" for m in BUDGETS))
    for name, key in orderings(ranked).items():
        order = sorted(ranked, key=key, reverse=True)
        cells = []
        for m in BUDGETS:
            hits = [r["slug"] for r in order[:m] if r["slug"] in truth]
            cells.append(f"{len(hits):>4} rev, {sum(truth[s] for s in hits) / total:>4.0%}")
        print(f"{name:<13}" + "".join(f"{c:>16}" for c in cells))
    print("\nrev: revised claims in the top m; %: their share of the volume the revisions opened.")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("board", help="the audit queue")
    b.add_argument("--top", type=int, default=25)
    b.add_argument("--json-out", help="write every ranked claim here")
    b.set_defaults(run=cmd_board)
    t = sub.add_parser("backtest", help="score the ranking on later revisions")
    t.add_argument("--at", required=True, metavar="YYYY-MM-DD")
    t.set_defaults(run=cmd_backtest)
    for p in (b, t):
        p.add_argument("--board", help="git ref of the board (default: upstream/main, then origin/main)")
    args = ap.parse_args(argv)
    args.run(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
