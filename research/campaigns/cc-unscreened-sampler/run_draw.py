r"""Screen exactly the regions a draw selected, writing screen-*.jsonl.

This is the bridge between a coverage draw and a search. It reads a draw file
(``coverage_ledger.py draw --out``), rebuilds the parents the draw names,
enumerates only the drawn move families on each, screens the children at a
fixed trial depth, and writes one row per screened child in the shape
``coverage_ledger.record-from-screen`` folds back into the ledger — the same
row shape the campaign shard runners already write.

Search control only: it claims nothing, writes only under its own ``--out``
directory, and never touches ``codes/`` or ``verify/``. A child worth keeping
goes through the normal gate path separately.

Every drawn child is built with ``w_max`` set to the board's hard check-weight
cap (``verify`` ``MAX_CHECK_WEIGHT`` = 32), not the parent's own weight. The
parent-weight bound silently empties the families whose moves raise weight by
design (``P-REBASE``), and a child past the cap could never be admissible, so
the cap is the only bound that is both sound and non-suppressive. Pass
``--max-weight`` to bound more tightly.

Usage::

    python run_draw.py --draw night.json --board codes --out screen/ \\
        --code-calculus /path/to/code-calculus-dev \\
        --cache-dir /tmp/opencode/cc-parent-cache --trials 2000 --shards 6
"""

import argparse
import json
import os
import sys
import time
from collections import defaultdict

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))
for _p in ("verify", os.path.join("research", "kit")):
    if os.path.join(_ROOT, _p) not in sys.path:
        sys.path.insert(0, os.path.join(_ROOT, _p))
CODE_CALCULUS_RELEASE = "0.3"  # the code-calculus consumer line this script was checked against
import calculus_bridge  # noqa: E402

_ = calculus_bridge.require(CODE_CALCULUS_RELEASE)  # stops on a missing or other-line checkout

# Short move name (what an old `screen-*.jsonl` row writes) -> family id, for
# reading corpus files. A draw records the family id directly, so the run path
# does not use this map.
FAMILY_TO_MOVE = {
    "C-ADD-CHECK": "add",
    "C-DELETE-CHECK": "delete",
    "E-PEEL": "peel",
    "E-PUNCTURE": "puncture",
    "E-EXTEND": "extend",
    "E-GRAFT": "graft",
    "E-SPLIT": "split",
    "P-REBASE": "rebase",
    "C-COLUMN-CNOT": "cnot",
}

# The largest blocklength at which P-REBASE is enumerated. Measured: at n=150 it
# completes (9,660 children), at n=200 it does not terminate in a 400 s budget,
# and at n>=300 it raises MemoryError. The cause is on the code-calculus side
# (an eager m x m matrix per candidate); regions past this bound are recorded
# `deferred` and re-offered once that is fixed. Set to 0 to disable P-REBASE
# entirely, or raise it if the code-calculus defect is fixed.
P_REBASE_MAX_N = 175


def drawn_by_parent(draw_doc):
    """``{parent_slug: {family_id, ...}}`` from a draw document.

    Drawn ``family`` values are already calculus family ids
    (``C-DELETE-CHECK``, ...), which is what `one_step_children` takes. The
    short move names appear only in old corpus rows, handled by
    ``coverage_ledger`` on the record side.

    Insertion order is the draw's own order, which is cheapest-first
    (``coverage_ledger.draw(easy_first=True)``): the runner iterates this mapping
    directly so the cheap regions are screened first and the slice's wall budget
    is spent where it is most likely to finish a region.
    """
    out = defaultdict(set)
    for item in draw_doc.get("draw") or []:
        slug = item.get("parent")
        family = item.get("family")
        if slug and family:
            out[slug].add(family)
    return out


def family_statuses(families, started, partial):
    """Per-family marker status for one parent: ``(family, status)`` pairs.

    ``families`` is the set drawn for this parent, ``started`` the families that
    actually yielded a child, and ``partial`` whether the run was cut short.

    Families are enumerated sequentially in ``sorted(families)`` order, so a
    family is *exhausted* once any later-ordered family has begun:

    - ``run``     — enumerated to the end (its children are on disk);
    - ``partial`` — was still enumerating when the run stopped, so its children
      are only some of them and the region must be re-offered;
    - ``unrun``   — never reached at all.

    Only ``run`` counts as screened. Kept as a pure function because the
    "which family is mid-flight" question is the whole correctness of stop/start.
    """
    order = {fam: i for i, fam in enumerate(sorted(families))}
    started = {fam for fam in started if fam in order}
    # A run that was not cut short enumerated every family to the end, whether
    # or not each yielded a child. Only a cut-short run needs the ordering test.
    if not partial:
        return [(family, "run") for family in sorted(families)]
    last_rank = max((order[fam] for fam in started), default=-1)
    out = []
    for family in sorted(families):
        rank = order[family]
        if rank < last_rank:
            # A later family began, so this one finished enumerating.
            status = "run"
        elif family in started:
            # The one still enumerating when the run stopped.
            status = "partial"
        else:
            # Never reached: enumeration stopped before it.
            status = "unrun"
        out.append((family, status))
    return out


def _import_stack(code_calculus, board):
    if code_calculus and code_calculus not in sys.path:
        sys.path.insert(0, code_calculus)
    import machine.parent_cache as pc
    import numpy as np
    from machine import one_step

    kit = os.path.join(os.path.dirname(os.path.abspath(board)), "research", "kit")
    if kit not in sys.path:
        sys.path.insert(0, kit)
    import surrogate

    # surrogate needs the verify package next to it.
    verify = os.path.join(os.path.dirname(os.path.abspath(board)), "verify")
    if verify not in sys.path:
        sys.path.insert(0, verify)
    return np, pc, one_step, surrogate


def board_max_blocklength(board):
    """Return the board's own blocklength limit, read from the trusted stack.

    ``verify/qldpc_verify.py:MAX_N`` is the largest ``n`` the gate will consider
    at all, so a parent past it can never yield an admissible code. This campaign
    sweeps the *whole* board, so the default must be this and not a smaller,
    convenience bound: capping below it silently drops every heavier parent, and
    the board has many (2,642 of 5,926 entries have n > 200).

    Read from the trusted file rather than hardcoded, so a move to the limit
    cannot leave this behind. Falls back to the module default.
    """
    verify = os.path.join(os.path.dirname(os.path.abspath(board)), "verify")
    if verify not in sys.path:
        sys.path.insert(0, verify)
    try:
        import qldpc_verify

        return int(qldpc_verify.MAX_N)
    except Exception:  # pragma: no cover - the trusted file is always present
        return 1000


def board_max_check_weight(board):
    """Return the board's hard cap on a check's weight, read from the trusted stack.

    ``verify/qldpc_verify.py:MAX_CHECK_WEIGHT`` is the limit the gate refuses a
    submission past ("max check weight N exceeds limit 32"), so a child heavier
    than it can never become an admissible code. Bounding enumeration by it
    rather than by the parent's own weight is what lets a weight-raising family
    (``P-REBASE``: w_first off, weight_reducing_only off) enumerate its children
    at all, without ever building a child the gate would reject outright.

    Read from the trusted file rather than hardcoded, so a move to the limit
    cannot leave this bound behind. Falls back to the module default if the
    file cannot be imported.
    """
    verify = os.path.join(os.path.dirname(os.path.abspath(board)), "verify")
    if verify not in sys.path:
        sys.path.insert(0, verify)
    try:
        import qldpc_verify

        return int(qldpc_verify.MAX_CHECK_WEIGHT)
    except Exception:  # pragma: no cover - the trusted file is always present
        return 32


def _masks_from_state(state, sector, n):
    """Build the ``(rows × n)`` GF(2) matrix of one sector of a `CodeState`."""
    import numpy as np

    rows = state.sector_rows(sector)
    M = np.zeros((len(rows), n), dtype=np.uint8)
    for i, row in enumerate(rows):
        for q in range(n):
            if row.mask >> q & 1:
                M[i, q] = 1
    return M


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--draw", required=True)
    ap.add_argument("--board", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--code-calculus", default=os.environ.get("CODE_CALCULUS"))
    ap.add_argument("--cache-dir", default=None)
    ap.add_argument("--trials", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--shards", type=int, default=1)
    ap.add_argument("--seconds", type=float, default=None)
    ap.add_argument(
        "--max-weight",
        type=int,
        default=None,
        help="drop children heavier than this (default: the board's "
        "hard check-weight cap, verify MAX_CHECK_WEIGHT = 32, so "
        "children past it could never pass the gate; pass an "
        "explicit value to bound more tightly)",
    )
    ap.add_argument(
        "--max-n",
        type=int,
        default=None,
        help="the largest blocklength to consider a parent (default: "
        "the board's own limit, verify MAX_N = 1000, so the whole "
        "board is in scope; pass a smaller value to focus)",
    )
    ap.add_argument(
        "--tag",
        default="",
        help="prefix for output files (one per worker, so parallel workers do not overwrite each other)",
    )
    ap.add_argument("--threads", type=int, default=1, help="threads per accelerator call inside the screen")
    ap.add_argument(
        "--board-cache",
        default=None,
        help="where to cache the board's entries (default: "
        "<out>/.board-entries.json); reused while codes/ is "
        "unchanged",
    )
    ap.add_argument(
        "--screen-mode",
        choices=("trusted", "prune-only"),
        default="trusted",
        help="trusted: bar = board bar and the child's own weight, "
        "every hit validated (default). prune-only: skip the "
        "board bar and use the child's weight alone",
    )
    ap.add_argument(
        "--stop-file",
        default=None,
        help="if this path exists, stop after the current child and "
        "mark the in-flight family partial (so it is redrawn)",
    )
    args = ap.parse_args(argv)

    np, pc, one_step, surrogate = _import_stack(args.code_calculus, args.board)
    from machine.onestep_source import load_onestep_parents

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import screen_child as screen

    # One board read per night (cached), not one per child: the trusted reader
    # fingerprints every entry and takes minutes on a 5,800-entry board.
    os.makedirs(args.out, exist_ok=True)
    board_cache = args.board_cache or os.path.join(args.out, ".board-entries.json")
    board_entries = screen.load_board_entries(args.board, cache_path=board_cache)
    bridge = screen._bridge(args.board)
    if args.screen_mode == "prune-only":
        board_entries = []  # board_d_min over an empty board is 2

    with open(args.draw) as fh:
        wanted = drawn_by_parent(json.load(fh))

    os.makedirs(args.out, exist_ok=True)
    # The one-step path loads parents with an ImportReport presentation and a
    # checks_sha256, which `one_step_children` needs; `load_parents_cached`
    # (the neighbourhood path) stores a plain dict presentation instead.
    parents, _report = load_onestep_parents(
        args.board,
        max_n=(args.max_n or board_max_blocklength(args.board)),
        slugs=tuple(sorted(wanted)),
        frontier_only=False,
    )
    by_slug = {p.get("slug"): p for p in parents if p.get("slug") in wanted}

    streams = [
        open(os.path.join(args.out, "%sscreen-%d.jsonl" % (args.tag, i)), "w") for i in range(max(1, args.shards))
    ]
    markers = open(os.path.join(args.out, "%sregions.jsonl" % args.tag), "w")
    t0 = time.perf_counter()
    rows = 0
    shard = 0
    missing = sorted(set(wanted) - set(by_slug))
    timed_out = False
    stop_file = args.stop_file

    for slug, families in wanted.items():
        if timed_out or (stop_file and os.path.exists(stop_file)):
            # A run that stopped early still records every region it did not
            # reach as `unrun`, so a killed run does not lose the draw and the
            # region stays drawable.
            for family in sorted(families):
                markers.write(json.dumps({"parent": slug, "family": family, "children": 0, "status": "unrun"}) + "\n")
            continue
        parent = by_slug.get(slug)
        if parent is None:
            for family in sorted(families):
                markers.write(
                    json.dumps({"parent": slug, "family": family, "children": 0, "status": "parent_unrebuilt"}) + "\n"
                )
            continue
        # P-REBASE's enumeration is not bounded in the path the sweep uses: at
        # n >= P_REBASE_MAX_N it does not terminate in a slice budget and at
        # n >= 300 it raises MemoryError (code-calculus planner._rebase_candidates
        # eagerly builds an m x m matrix per candidate; commit 538c4821 added a
        # lazy bounded path the sweep's enumerate_moves route does not take). A
        # whole slice would die on it, so those regions are recorded `deferred`
        # -- excluded from `complete`, hence re-offered by a later draw once the
        # code-calculus defect is fixed -- rather than drawn, run, and killed.
        defer_families = {f for f in families if f == "P-REBASE" and (parent.get("point") or (0,))[0] > P_REBASE_MAX_N}
        if defer_families:
            for family in sorted(defer_families):
                markers.write(
                    json.dumps({"parent": slug, "family": family, "children": 0, "status": "deferred"}) + "\n"
                )
            remaining = {f for f in families if f not in defer_families}
            if not remaining:
                continue
        per_family = defaultdict(int)
        per_family_sha = {}
        counts = {}
        partial = False
        parent_t0 = time.perf_counter()
        if args.max_weight is not None:
            w_max = args.max_weight
        else:
            # The board's hard check-weight cap, not the parent's weight: a
            # weight-raising family (P-REBASE) enumerates nothing under
            # `w_max = parent_weight`, and a child over the cap could never be
            # admissible anyway.
            w_max = board_max_check_weight(args.board)
        children = one_step.one_step_children(
            parent["state"],
            parent.get("ledger"),
            families=tuple(sorted(families)),
            w_max=w_max,
            presentation=parent.get("presentation"),
            include_refused=False,
            counts=counts,
        )
        for proposal in children:
            child = proposal.child
            operation = proposal.operation
            move = operation.get("op") if isinstance(operation, dict) else operation
            # The screen uses the trusted stop_below semantics (board bar +
            # the child's own weight) and validates every hit; a "survivor"
            # here means no validated logical below the bar in this many
            # trials -- a hypothesis, never a distance.
            verdict = screen.screen_child(
                bridge, child, board_entries=board_entries, trials=args.trials, seed=args.seed, threads=args.threads
            )
            status = verdict["status"]
            survivor = status == "survivor"
            found = verdict.get("d_upper")
            per_family[move] += 1
            per_family_sha[move] = proposal.parent_sha256
            row = {
                "parent": slug,
                "parent_sha": proposal.parent_sha256,
                "move": move,
                "n": child.n(),
                "k": child.k(),
                "w": child.w(),
                "trials": args.trials,
                "seed": args.seed,
                "found": found,
                "side": (verdict.get("witness") or {}).get("side"),
                "pruned": not survivor,
                "verdict": status,
                "bar": verdict.get("bar"),
                "reason": verdict.get("reason"),
                "margin": (None if found is None else verdict["bar"] - found),
                "survivor": bool(survivor),
            }
            streams[shard % len(streams)].write(json.dumps(row) + "\n")
            shard += 1
            rows += 1
            if args.seconds and (time.perf_counter() - t0) > args.seconds:
                print("time budget reached after %d rows" % rows, file=sys.stderr)
                timed_out = True
                partial = True
                break
            if stop_file and os.path.exists(stop_file):
                print("stop file seen after %d rows" % rows, file=sys.stderr)
                timed_out = True
                partial = True
                break
        # One marker per drawn (parent, family). Families are enumerated
        # sequentially in the order passed to `one_step_children`, which here is
        # `sorted(families)`, so a family is *exhausted* once any later-ordered
        # family has begun. Only the one family that was still enumerating when
        # we stopped is `partial`; everything before it is `run` (finished) and
        # everything after it is `unrun` (never reached). Neither `partial` nor
        # `unrun` counts as screened, so the next draw re-offers them -- a
        # stopped run loses no region.
        for family, fam_status in family_statuses(families, per_family_sha, partial):
            markers.write(
                json.dumps(
                    {
                        "parent": slug,
                        "parent_sha": per_family_sha.get(family),
                        "family": family,
                        "children": per_family.get(family, 0),
                        "seconds": round(time.perf_counter() - parent_t0, 3),
                        "status": fam_status,
                    }
                )
                + "\n"
            )
        markers.flush()
        if args.seconds and (time.perf_counter() - t0) > args.seconds:
            timed_out = True
        if stop_file and os.path.exists(stop_file):
            timed_out = True

    for stream in streams:
        stream.close()
    markers.close()
    out = {
        "draw": args.draw,
        "rows": rows,
        "parents_run": len(by_slug),
        "parents_missing": missing,
        "timed_out": timed_out,
        "wall_seconds": round(time.perf_counter() - t0, 1),
        "trials": args.trials,
        "seed": args.seed,
    }
    # Tag-scoped: several shards write into the same --out directory, so a fixed
    # name would have each worker overwrite the last one's summary.
    with open(os.path.join(args.out, "%srun.json" % args.tag), "w") as fh:
        json.dump(out, fh, indent=1)
    print(json.dumps(out), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
