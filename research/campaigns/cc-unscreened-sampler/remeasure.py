r"""Stage 2: re-measure breadth survivors at the gate's own deep depth.

A survivor from the breadth screen is a hypothesis, not a distance: it means "no
validated logical below the bar in a few thousand trials". Stage 2 takes each
survivor shape, rebuilds the child from its parent, and re-screens it at the
depth the trusted gate itself would use for a deep claim, so a hypothesis either
dies or earns a real look.

The depth is **not** a constant. It is ``verify/gate_changed._budget(n, deep=True)``
-- ``trials = 25000 + 120 * n`` -- read from the trusted file through
``screen_child.gate_deep_trials`` so it cannot drift from the gate. A flat
50,000 was 3x too shallow for the n=1000 parents and needlessly deep for n=8,
which is exactly the kind of mismatch that lets an inflated claim through.

Usage::

    python remeasure.py --survivors sweep-state/survivors.jsonl \\
        --board codes --out sweep-state/remeasure.jsonl \\
        --code-calculus /path/to/code-calculus-dev

Writes one row per re-measured shape. Nothing is claimed, nothing is committed,
and a shape that dies at depth is recorded as pruned with its witness.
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


def _import_stack(code_calculus, board):
    if code_calculus and code_calculus not in sys.path:
        sys.path.insert(0, code_calculus)
    import numpy as np
    from machine import one_step

    kit = os.path.join(os.path.dirname(os.path.abspath(board)), "research", "kit")
    if kit not in sys.path:
        sys.path.insert(0, kit)
    verify = os.path.join(os.path.dirname(os.path.abspath(board)), "verify")
    if verify not in sys.path:
        sys.path.insert(0, verify)
    os.environ.setdefault("QLDPC_BOARD", os.path.abspath(board))
    import surrogate

    return np, one_step, surrogate


def survivor_shapes(path):
    """Return the distinct ``(parent, n, k, w)`` shapes in a survivor file.

    Several children of one parent can share a shape; the re-measure only needs
    one child per shape, because the shape is what the bar and the depth depend
    on.
    """
    shapes = {}
    with open(path) as fh:
        for raw in fh:
            line = raw.strip()
            if not line:
                continue
            row = json.loads(line)
            if not (row.get("survivor") or row.get("verdict") == "survivor"):
                continue
            key = (row.get("parent"), row.get("n"), row.get("k"), row.get("w"))
            shapes.setdefault(key, row)
    return shapes


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--survivors", required=True)
    ap.add_argument("--board", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--code-calculus", default=os.environ.get("CODE_CALCULUS"))
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--threads", type=int, default=1)
    ap.add_argument("--max-weight", type=int, default=None)
    ap.add_argument("--max-n", type=int, default=None)
    ap.add_argument("--board-cache", default=None)
    args = ap.parse_args(argv)

    np, one_step, surrogate = _import_stack(args.code_calculus, args.board)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import run_draw
    import screen_child as screen
    from machine.onestep_source import load_onestep_parents

    shapes = survivor_shapes(args.survivors)
    by_parent = defaultdict(list)
    for (slug, n, k, w), row in shapes.items():
        by_parent[slug].append((n, k, w, row))
    print("survivor shapes: %d across %d parents" % (len(shapes), len(by_parent)), file=sys.stderr, flush=True)

    board_cache = args.board_cache or os.path.join(os.path.dirname(os.path.abspath(args.out)), ".board-entries.json")
    board_entries = screen.load_board_entries(args.board, cache_path=board_cache)
    bridge = screen._bridge(args.board)

    max_n = args.max_n or run_draw.board_max_blocklength(args.board)
    w_max = args.max_weight if args.max_weight is not None else run_draw.board_max_check_weight(args.board)

    parents, _report = load_onestep_parents(
        args.board, max_n=max_n, slugs=tuple(sorted(by_parent)), frontier_only=False
    )
    by_slug = {p.get("slug"): p for p in parents}

    out = open(args.out, "w")
    rows = alive = 0
    t0 = time.perf_counter()
    for slug in sorted(by_parent):
        parent = by_slug.get(slug)
        if parent is None:
            for n, k, w, row in by_parent[slug]:
                out.write(
                    json.dumps(
                        {"parent": slug, "n": n, "k": k, "w": w, "status": "parent_unrebuilt", "rechecked": False}
                    )
                    + "\n"
                )
            continue
        wants = {(n, k, w) for n, k, w, _ in by_parent[slug]}
        # Enumerate the parent's children (all families at once is order-
        # independent here; we match on the shape, not the family) and keep the
        # first child of each wanted shape.
        found = {}
        families = tuple(sorted({r.get("move") for _, _, _, r in by_parent[slug] if r.get("move")}))
        for proposal in one_step.one_step_children(
            parent["state"],
            parent.get("ledger"),
            families=families,
            w_max=w_max,
            presentation=parent.get("presentation"),
            include_refused=False,
        ):
            child = proposal.child
            key = (child.n(), child.k(), child.w())
            if key in wants and key not in found:
                found[key] = child
            if len(found) == len(wants):
                break
        for n, k, w, row in by_parent[slug]:
            child = found.get((n, k, w))
            if child is None:
                out.write(
                    json.dumps(
                        {
                            "parent": slug,
                            "n": n,
                            "k": k,
                            "w": w,
                            "status": "child_not_rebuilt",
                            "rechecked": False,
                            "breadth_trials": row.get("trials"),
                        }
                    )
                    + "\n"
                )
                continue
            deep = screen.gate_deep_trials(n)
            verdict = screen.screen_child(
                bridge, child, board_entries=board_entries, trials=deep, seed=args.seed, threads=args.threads
            )
            status = verdict["status"]
            alive += status == "survivor"
            rows += 1
            out.write(
                json.dumps(
                    {
                        "parent": slug,
                        "n": n,
                        "k": k,
                        "w": w,
                        "status": status,
                        "depth": deep,
                        "gate_formula": "25000+120*n",
                        "breadth_trials": row.get("trials"),
                        "breadth_bar": row.get("bar"),
                        "deep_bar": verdict.get("bar"),
                        "d_upper": verdict.get("d_upper"),
                        "witness": verdict.get("witness"),
                        "rechecked": True,
                    }
                )
                + "\n"
            )
            out.flush()
            print(
                "  %-14s n=%-4d k=%-3d w=%-3d depth=%-7d %s" % (slug, n, k, w, deep, status),
                file=sys.stderr,
                flush=True,
            )
    out.close()
    print(
        json.dumps({"shapes": rows, "still_alive": alive, "wall_seconds": round(time.perf_counter() - t0, 1)}),
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
