"""Recompute targets.json from the board in this checkout: uncertified CSS frontier entries.

An entry is a target when it is a CSS code, no exact certificate holds for it on the site's
reading (``tier != "exact"``), and no other board entry dominates it in its track cell
(``research/kit/frontier.novelty``, the rule the gate and the packaging paths use). Loading
the board the way the site does re-verifies every entry: about half an hour on
one core the first time. Verified entries are cached, so an interrupted run resumes.

    uv run --frozen --extra research python research/campaigns/board-deep-refute-gpu-2026-12/make_targets.py
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path[:0] = [os.path.join(ROOT, "site"), os.path.join(ROOT, "research", "kit"), os.path.join(ROOT, "verify")]

import build  # noqa: E402
from frontier import novelty  # noqa: E402


def write_targets(out, path):
    """Write the header fields, then one target per line: a diff then shows one line per entry."""
    head = {k: v for k, v in out.items() if k != "targets"}
    lines = [json.dumps(t, separators=(",", ":")) for t in out["targets"]]
    header = json.dumps(head, indent=1)[: -len("\n}")]
    with open(path, "w") as f:
        f.write(header + ',\n "targets": [\n  ' + ",\n  ".join(lines) + "\n ]\n}\n")


def main():
    rows = build.load_entries()
    targets = []
    for r in rows:
        if r["code_type"] != "CSS" or r["tier"] == "exact":
            continue
        if novelty(r, [x for x in rows if x is not r])["dominated_by"]:
            continue
        targets.append(
            {
                "slug": r["slug"],
                "n": r["n"],
                "k": r["k"],
                "d": r["d"],
                "d_X": r["d_X"],
                "d_Z": r["d_Z"],
                "d_lower": r["d_lb"],
                "w": r["w"],
                "family": r["family"],
                "cell": f"{r['locality_class']}~{r['weight_class']}",
                "rung_C": r["n"] >= 400 or r["d"] >= 20,
            }
        )
    targets.sort(key=lambda t: (-t["n"], -t["d"], t["slug"]))
    out = {
        "board_rule": "CSS entries on the Pareto frontier of their track cell (research/kit/frontier.py), "
        "no exact certificate, ordered by n then d descending",
        "count": len(targets),
        "rung_C_count": sum(t["rung_C"] for t in targets),
        "targets": targets,
    }
    write_targets(out, os.path.join(HERE, "targets.json"))
    print(f"targets.json: {out['count']} targets, {out['rung_C_count']} in rung C's base set")


if __name__ == "__main__":
    main()
