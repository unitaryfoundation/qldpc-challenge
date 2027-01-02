"""cc-new-constructors: first-experiment driver (sketch).

Builds a ``FrontierSearch`` whose sources are the three post-v0.4 constructors
and whose beam is seeded with the most asymmetric two-block board parents:

- ``BalanceSource`` (``A-BALANCE``): ``d'_tau = d_tau * d_c`` for the weaker
  sector;
- ``PlotkinSource`` (``A-PLOTKIN``): ``(u | u + v)``;
- ``CoverSource`` (``A-COVER``): group covers and the deck projection.

The prediction is checked after the run: an ``A-BALANCE`` child's measured
weaker sector must be at least ``d_tau * d_c``; a child below it is a defect to
report, not a find. Confirm the source constructors and the ``FrontierSearch``
seed shape against the checkout before the first real run.
"""

import argparse
import json
import os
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

# Qubit cap for a constructor child (and so for the seed parents that fit).
MAX_N = 200


def calculus_root():
    root = CC.root
    if root and root not in sys.path:
        sys.path.insert(0, root)
    return root


def sector_asymmetry(doc):
    """``|d_X - d_Z|`` for a two-block entry, else -1."""
    dist = doc.get("distance") or {}
    dx = (dist.get("X") or {}).get("value")
    dz = (dist.get("Z") or {}).get("value")
    if isinstance(dx, int) and isinstance(dz, int):
        return abs(dx - dz)
    return -1


def load_seeds(codes_dir, top_k, max_n):
    """Return the ``top_k`` most asymmetric two-block parents a source can act on.

    A balance child is about ``2n`` (up to about ``4n`` for the longest
    classical factor), so a parent whose child cannot fit the sources'
    ``max_n`` is skipped: the board's largest asymmetric parents (``n`` in
    the hundreds, asymmetry up to 48) would make every arm propose nothing.
    Ranking is by ``|d_X - d_Z|`` among the parents that fit.
    """
    from machine.intervals import DistanceLedger  # noqa: E402
    from machine.neighbourhood_source import TWO_BLOCK_FAMILIES  # noqa: E402
    from machine.state import CodeState  # noqa: E402

    ranked = []
    for name in sorted(os.listdir(codes_dir)):
        if not name.endswith(".json"):
            continue
        with open(os.path.join(codes_dir, name)) as fh:
            doc = json.load(fh)
        if doc.get("family") not in TWO_BLOCK_FAMILIES:
            continue
        n = doc.get("n")
        if not isinstance(n, int) or n * 2 > max_n:
            continue
        ranked.append((sector_asymmetry(doc), name[:-5], doc))
    ranked.sort(reverse=True)
    seeds = []
    for _, slug, doc in ranked[:top_k]:
        state = CodeState.from_challenge(doc)
        ledger = DistanceLedger.from_challenge(state, doc)
        seeds.append({"state": state, "ledger": ledger, "label": slug})
    return seeds


def evaluated_total(report):
    """Total candidates a ``FrontierSearch`` report evaluated.

    ``FrontierSearch.report`` carries no top-level ``evaluated``; the count
    lives in each source's stats block under ``sources``.
    """
    sources = report.get("sources") or {}
    return sum(int((s or {}).get("evaluated") or 0) for s in sources.values())


def first_experiment(board_root, outdir, top_k, lengths, rounds, per_round, dry_run=True):
    campaign = load_campaign(os.path.join(HERE, "campaign.json"))
    plan = {"campaign": campaign.id, "top_k": top_k, "lengths": list(lengths), "rounds": rounds}
    if dry_run:
        print(json.dumps({"plan": plan, "note": "dry run: pass --run to execute"}, indent=1))
        return plan

    calculus_root()
    from machine.balance_source import BalanceSource  # noqa: E402
    from machine.board import board_entries  # noqa: E402
    from machine.cover_source import CoverSource  # noqa: E402
    from machine.frontier_search import FrontierSearch  # noqa: E402
    from machine.plotkin_source import PlotkinSource  # noqa: E402

    codes_dir = os.path.join(board_root, "codes")
    board = board_entries(codes_dir)
    seeds = load_seeds(codes_dir, top_k, MAX_N)
    plan["parents"] = [s["label"] for s in seeds]

    sources = [
        BalanceSource(lengths=tuple(lengths), max_n=MAX_N),
        PlotkinSource(max_n=MAX_N),
        CoverSource(max_n=MAX_N),
    ]
    search = FrontierSearch(board, sources, parents=seeds, seed=0, beam=8)

    led = Ledger(
        campaign,
        manifest=os.path.join(outdir, "manifest.json"),
        params={"top_k": top_k, "lengths": list(lengths), "rounds": rounds},
    )
    led.start_experiment(
        "balanced-product",
        seed=0,
        params={"top_k": top_k, "lengths": list(lengths)},
        note="A-BALANCE / A-PLOTKIN / A-COVER",
        mode="novel_generation",
    )
    t0 = time.time()
    report = search.run(rounds=rounds, per_round=per_round)
    led.spend(cpu_hours=(time.time() - t0) / 3600.0, candidates_screened=evaluated_total(report))
    led.record_screen(trials=None, d=None, backend="external", tool="code-calculus")
    led.record_verdict("not_run")
    led.end_experiment()
    with open(os.path.join(outdir, "constructors.json"), "w") as fh:
        json.dump({"report": report, "found": [c.get("point") for c in search.found]}, fh, indent=1, default=str)
    plan["evaluated"] = evaluated_total(report)
    plan["promising"] = len(report.get("promising") or [])
    plan["found"] = [c.get("point") for c in search.found]
    write_summary(led.summary(), os.path.join(outdir, "summary.json"))
    print(json.dumps(plan, indent=1, default=str))
    return plan


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--board-root", default=ROOT)
    ap.add_argument("--outdir", default="/tmp/opencode/cc-new-constructors")
    ap.add_argument("--top-k", type=int, default=8)
    ap.add_argument("--lengths", default="2,3,4,5")
    ap.add_argument("--rounds", type=int, default=6)
    ap.add_argument("--per-round", type=int, default=8)
    ap.add_argument("--run", action="store_true")
    args = ap.parse_args(argv)
    lengths = [int(x) for x in args.lengths.split(",") if x]
    os.makedirs(args.outdir, exist_ok=True)
    first_experiment(
        args.board_root, args.outdir, args.top_k, lengths, args.rounds, args.per_round, dry_run=not args.run
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
