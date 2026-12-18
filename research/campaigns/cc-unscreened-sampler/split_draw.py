"""Split a draw file into P disjoint shard draws (one per worker process).

Each shard keeps whole parents: a parent's regions all go to one worker, so
two workers never enumerate the same parent and the merge stays exact. Shards
are balanced by estimated screening **cost**, not region count: every parent
contributes at most one region per family, so a region-count balance treats an
n=930 parent like an n=8 one and hands the slow work to one worker while the
others idle.

Usage::

    python split_draw.py --draw night.json --out night-dir --parts 4
"""

import argparse
import json
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cost import region_seconds  # noqa: E402


def _parent_cost(items):
    """Estimated wall seconds for a parent's whole region set."""
    cost = 0.0
    for item in items:
        axes = item.get("axes") or []
        n = axes[0] if axes else None
        cost += region_seconds(n) if isinstance(n, int) else 1.0
    return cost


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--draw", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--parts", type=int, required=True)
    args = ap.parse_args(argv)

    with open(args.draw) as fh:
        doc = json.load(fh)

    os.makedirs(args.out, exist_ok=True)
    by_parent = defaultdict(list)
    for item in doc.get("draw") or []:
        by_parent[item["parent"]].append(item)

    # Greedy balance: heaviest parent first onto the lightest shard, by cost.
    # Ties keep the draw's own (cheapest-first) order, which run_draw.py then
    # preserves within each shard.
    shards = [[] for _ in range(args.parts)]
    loads = [0.0] * args.parts
    for parent, items in sorted(by_parent.items(), key=lambda kv: -_parent_cost(kv[1])):
        i = loads.index(min(loads))
        shards[i].extend(items)
        loads[i] += _parent_cost(items)

    total = 0
    for i, items in enumerate(shards):
        out = dict(doc)
        out["draw"] = items
        out["shard"] = i
        out["shards"] = args.parts
        path = os.path.join(args.out, "draw-%d.json" % i)
        with open(path, "w") as fh:
            json.dump(out, fh, indent=1, sort_keys=True)
            fh.write("\n")
        total += len(items)
        print("shard %d: %d regions, %d parents, ~%.0fs" % (i, len(items), len({x["parent"] for x in items}), loads[i]))
    print("total %d regions across %d shards" % (total, args.parts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
