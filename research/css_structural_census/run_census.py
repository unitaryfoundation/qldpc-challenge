#!/usr/bin/env python3
"""Run the CSS structural census on board entries, optionally with AutKit symmetry.

Examples:
    python research/css_structural_census/run_census.py 144-12-12 --limit 12
    uv run --with autkit==0.1.0 python research/css_structural_census/run_census.py \
        144-12-12 --limit 12 --automorphisms autkit

With ``--automorphisms autkit`` the generators come from
``research/kit/autkit_adapter.census_generators``; each generator is verified
against both check rowspaces before it is supplied, and AutKit stays optional.
The output is JSON: the census result plus the automorphism source record.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
for _p in (_HERE, os.path.join(_ROOT, "research")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from structural_census_core import analyze, mask  # noqa: E402


def _load_doc(root, slug):
    path = os.path.join(root, "codes", f"{slug}.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def run_one(slug, *, root=_ROOT, limit=6, cap=2_000_000, automorphisms="none", timeout_sec=60.0):
    """Run the census for one entry; returns the JSON-ready record."""
    doc = _load_doc(root, slug)
    if doc.get("code_type", "CSS") != "CSS" or "S" in (doc.get("checks") or {}):
        raise ValueError(f"{slug} is not a CSS entry")
    n = int(doc["n"])
    X, Z = ([mask(s) for s in doc["checks"][k]] for k in ("X", "Z"))
    gens = []
    sym = {"source": "none", "generator_count": 0}
    if automorphisms == "autkit":
        from kit import autkit_adapter  # noqa: PLC0415

        rec = autkit_adapter.census_generators(doc, timeout_sec=timeout_sec)
        if rec.get("status") != "ok":
            raise RuntimeError(f"AutKit automorphism search ended with status={rec.get('status')!r}")
        gens = [tuple(int(q) for q in g) for g in rec["generators"]]
        sym = {
            "source": "autkit",
            "tool": rec.get("tool"),
            "version": rec.get("version"),
            "commit": rec.get("commit"),
            "order": rec.get("order"),
            "certified": rec.get("certified"),
            "group_scope": rec.get("group_scope"),
            "generator_count": len(gens),
        }
    elif automorphisms != "none":
        raise ValueError(f"unknown automorphisms source {automorphisms!r}")
    result = analyze(n, X, Z, gens, limit=int(limit), cap=int(cap))
    return {"slug": slug, "automorphisms": sym, "census": result}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("slugs", nargs="+")
    ap.add_argument("--limit", type=int, default=6, help="maximum weight searched (default %(default)s)")
    ap.add_argument("--cap", type=int, default=2_000_000, help="node cap (default %(default)s)")
    ap.add_argument(
        "--automorphisms",
        choices=("none", "autkit"),
        default="none",
        help="automorphism source (autkit needs the optional autkit==0.1.0 package)",
    )
    ap.add_argument("--timeout", type=float, default=60.0, help="AutKit automorphism deadline in seconds")
    ap.add_argument("--root", default=_ROOT, help="repository root (default %(default)s)")
    args = ap.parse_args(argv)
    records = []
    for slug in args.slugs:
        try:
            rec = run_one(
                slug,
                root=args.root,
                limit=args.limit,
                cap=args.cap,
                automorphisms=args.automorphisms,
                timeout_sec=args.timeout,
            )
        except Exception as e:  # one-line failure per slug, no traceback echo
            print(f"{slug}: error: {type(e).__name__}: {e}", file=sys.stderr)
            return 2
        records.append(rec)
        print(json.dumps(rec), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
