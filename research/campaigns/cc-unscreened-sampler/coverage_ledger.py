r"""A cross-night coverage ledger for parent-neighbourhood screening.

The repository records which *codes* were screened (``./qldpc screened`` reads
the campaign summaries: 7,957 rows, keyed by the produced code's family and
construction parameters). It does **not** record which *parents* were drilled:
a one-step or neighbourhood lane consumes board entries as parents, and no
committed artifact names the parent a child came from in a form a later run can
query. So every campaign re-drills the same well-known parents, and a
``--since`` slice adds a recency bias on top (62% of one day's 289 new entries
were two families).

This module is the missing record. It keeps a JSON ledger of every
``(parent_identity, move_family)`` region a run has *screened*, and offers a
uniform random draw from the regions that are still unscreened. It is a
sampler and a bookkeeping device only:

* It never claims a code, never touches ``verify/`` and never writes to
  ``codes/``. It decides which parents a night's search spends budget on.
* ``parent_identity`` is the same ``[slug, digest]`` pair
  ``machine.neighbourhood_source._parent_identity`` uses (slug plus a digest of
  the point and presentation), so a ledger entry survives a board revision that
  changes an entry in place only when the presentation actually agrees.
* The move-family axis is necessary because screening a parent with
  ``C-DELETE-CHECK`` says nothing about whether ``E-GRAFT`` was tried on it.

Ledger file (JSON, written atomically)::

    {
      "format": "qldpc/coverage-ledger",
      "version": 1,
      "regions": {
        "<parent_digest>|<family>": {
          "parent": "<slug>", "identity": ["<slug>", "<digest>"],
          "family": "<move family>", "cells": [...],
          "runs": [{"campaign": "...", "date": "...", "children": N,
                    "verdicts": {"passed": 0, "refuted": 0, ...}}],
          "last_screened": "<iso>"
        }, ...
      },
      "nights": [{"campaign": "...", "date": "...", "drawn": N,
                  "seed": N, "budget": {...}}, ...]
    }

Usage::

    python coverage_ledger.py draw  --ledger L --board BOARD/codes \\
        --families C-DELETE-CHECK,E-GRAFT --size 200 --seed 20261217 \\
        --out draw-20261217.json

    python coverage_ledger.py record --ledger L --campaign <id> \\
        --input screened-regions.json

    python coverage_ledger.py status --ledger L
"""

import argparse
import json
import os
import random
import sys
import tempfile
from datetime import datetime, timezone

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))
for _p in ("verify", os.path.join("research", "kit")):
    if os.path.join(_ROOT, _p) not in sys.path:
        sys.path.insert(0, os.path.join(_ROOT, _p))
CODE_CALCULUS_RELEASE = "0.3"  # the code-calculus consumer line this script was checked against
import calculus_bridge  # noqa: E402

_ = calculus_bridge.require(CODE_CALCULUS_RELEASE)  # stops on a missing or other-line checkout

LEDGER_FORMAT = "qldpc/coverage-ledger"
LEDGER_VERSION = 1

DEFAULT_FAMILIES = (
    "C-ADD-CHECK",
    "C-DELETE-CHECK",
    "E-PEEL",
    "E-PUNCTURE",
    "E-EXTEND",
    "E-GRAFT",
    "E-SPLIT",
    "P-REBASE",
    "C-COLUMN-CNOT",
)

# The short move names the campaign shard runners write (`screen-*.jsonl`)
# mapped onto the registered one-step families (`machine.move_families`). A
# name absent here is skipped rather than guessed, so a new move is ledgered
# only once it is named.
MOVE_TO_FAMILY = {
    "delete": "C-DELETE-CHECK",
    "peel": "E-PEEL",
    "puncture": "E-PUNCTURE",
    "add": "C-ADD-CHECK",
    "graft": "E-GRAFT",
    "extend": "E-EXTEND",
    "split": "E-SPLIT",
    "rebase": "P-REBASE",
    "cnot": "C-COLUMN-CNOT",
}


def _now():
    return datetime.now(timezone.utc).isoformat()


def region_key(identity, family):
    """Return the ledger key of one ``(parent, move family)`` region.

    Keyed on **slug plus family**. The digest is deliberately *not* part of the
    key, because two different digests for the same parent are in circulation:
    ``_parent_identity`` returns a 16-hex digest of point+presentation (the draw
    path), while the corpus and ``run_draw.py`` carry ``_state_sha256`` (64
    hex). Keys built from either never match each other, so a draw would never
    see a screened region and the free pool would never shrink. The digest is
    still recorded on the region record for audit.

    ``identity`` is ``[slug, digest]`` as before; only the slug is used.
    """
    slug = identity[0]
    return "%s|%s" % (family, slug)


def region_key_matches(ledger, slug, family):
    """Report whether ``(slug, family)`` is already screened in ``ledger``."""
    return (family, slug) in screened_regions(ledger)


def load_ledger(path):
    """Load the ledger at ``path``, or an empty one when the file does not exist."""
    if not path or not os.path.exists(path):
        return {"format": LEDGER_FORMAT, "version": LEDGER_VERSION, "regions": {}, "nights": []}
    with open(path) as fh:
        doc = json.load(fh)
    if doc.get("format") != LEDGER_FORMAT:
        raise ValueError("not a coverage ledger: %r" % (doc.get("format"),))
    if doc.get("version") != LEDGER_VERSION:
        raise ValueError("unsupported ledger version %r" % (doc.get("version"),))
    doc.setdefault("regions", {})
    doc.setdefault("nights", [])
    return doc


def save_ledger(doc, path):
    """Write the ledger atomically, so a kill leaves the old one intact."""
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(doc, fh, indent=1, sort_keys=True)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def screened_regions(ledger, families=None):
    """Return the ``(family, slug)`` pairs already **completely** screened.

    A region recorded ``partial`` (a parent killed mid-flight) or ``timeout`` is
    deliberately excluded, so the next draw re-offers it. Digest-free on purpose:
    see ``region_key``. Returned as a set of pairs so the draw's membership test
    is O(1) per region.
    """
    fam = set(families) if families else None
    out = set()
    for region in ledger["regions"].values():
        family = region.get("family")
        slug = region.get("parent")
        if family is None or slug is None:
            continue
        if not region.get("complete", True):
            continue
        if fam is None or family in fam:
            out.add((family, slug))
    return out


def draw(ledger, parents, families=DEFAULT_FAMILIES, size=200, seed=None, easy_first=True):
    """Draw a uniform random sample of unscreened ``(parent, family)`` regions.

    ``parents`` is an iterable of ``(identity, meta)``, where ``identity`` is
    ``[slug, digest]`` and ``meta`` is whatever the caller wants carried into
    the draw file (axes, family, cell, ...). Returns ``(chosen, report)``.

    The draw is uniform over *regions*, not over parents: a parent with fewer
    families already screened is proportionally more likely to be drawn, which
    is what keeps coverage even across nights. A parent whose every family is
    screened contributes no region and cannot be drawn again.

    ``easy_first`` orders the draw by estimated cost (blocklength ``n`` first,
    then the family) so that a campaign spanning the whole board, where the
    n=1000 parents are far slower than the n<50 ones, clears the cheap regions
    out of the way first. The shuffle still randomises *within* a cost band, so
    the draw is not a fixed walk over the board and two nights at the same seed
    do not collide. Set ``easy_first=False`` for a uniform shuffle over regions.
    """
    already = screened_regions(ledger, families=families)
    candidates = []
    per_parent_all_screened = 0
    for identity, meta in parents:
        free = [f for f in families if (f, identity[0]) not in already]
        if not free:
            per_parent_all_screened += 1
            continue
        for family in free:
            candidates.append((region_key(identity, family), identity, family, meta))

    rng = random.Random(seed)
    rng.shuffle(candidates)
    if easy_first and candidates:
        # (n, family) is the cost key: n is the whole time, and for a fixed n a
        # family's enumeration cost is roughly constant, so the tie-break keeps
        # the bands deterministic while the shuffle above fixed the order inside.
        def cost(item):
            axes = (item[3] or {}).get("axes") or ()
            n = axes[0] if axes else 0
            return (int(n) if isinstance(n, int) else 0, item[2])

        candidates.sort(key=cost)
    chosen = candidates[:size] if size is not None else candidates

    report = {
        "board_parents": len(candidates) and None,  # filled by caller if wanted
        "regions_free": len(candidates),
        "parents_fully_screened": per_parent_all_screened,
        "drawn": len(chosen),
        "families": list(families),
        "seed": seed,
        "easy_first": bool(easy_first),
    }
    return chosen, report


def region_from_screen_rows(rows, move_to_family=None):
    """Fold ``screen-*.jsonl`` rows into per-region bookkeeping.

    Each row is one screened *child*: ``parent`` (slug), ``move``, ``pruned``,
    ``margin``, plus whatever the runner records. The same shape is written by
    the campaign shard runners (e.g. ``cc-residuals-2026-12-16``'s
    ``weight9full_shard.py``), so a night's ledger update reads the runner's
    own output and needs no change to the runner.

    Returns ``{region_key: {...}}`` with the parent, family, children screened
    and a verdict tally derived from ``pruned``/``margin``/``survivor``.
    """
    mapping = move_to_family or MOVE_TO_FAMILY
    known = set(DEFAULT_FAMILIES)
    regions = {}
    for row in rows:
        slug = row.get("parent")
        move = row.get("move")
        if not slug or not move:
            continue
        # A row may carry either the short move name (the campaign shard
        # runners' `screen-*.jsonl`) or the family id itself (run_draw.py).
        family = mapping.get(move, move if move in known else None)
        if family is None:
            continue
        identity = row.get("identity") or [slug, row.get("parent_sha") or "unknown"]
        key = region_key(identity, family)
        region = regions.setdefault(
            key,
            {
                "key": key,
                "parent": slug,
                "identity": identity,
                "family": family,
                "cells": [],
                "children": 0,
                "verdicts": {"screened": 0, "pruned": 0, "survivor": 0, "inadmissible": 0},
            },
        )
        region["children"] += 1
        region["verdicts"]["screened"] += 1
        # Prefer the screen's own verdict. Older rows (and the corpus) carry only
        # `pruned`/`survivor`, so fall back to those.
        verdict = row.get("verdict")
        if verdict in ("pruned", "survivor", "inadmissible"):
            region["verdicts"][verdict] += 1
        else:
            if row.get("pruned"):
                region["verdicts"]["pruned"] += 1
            if row.get("survivor"):
                region["verdicts"]["survivor"] += 1
            # Corpus rows carry only `found`/`margin`; the published numbers use
            # `margin_gt0`, so keep counting it for that shape only.
            region["verdicts"].setdefault("margin_gt0", 0)
            margin = row.get("margin")
            if isinstance(margin, (int, float)) and margin > 0:
                region["verdicts"]["margin_gt0"] += 1
        loc = row.get("locality")
        code_type = row.get("code_type")
        if loc and code_type:
            cell = [code_type, row.get("weight_class") or row.get("w"), loc]
            if cell not in region["cells"]:
                region["cells"].append(cell)
    return regions


def regions_from_screen_files(paths, move_to_family=None):
    """`region_from_screen_rows` over many ``screen-*.jsonl`` files.

    A malformed line is skipped, not fatal: a killed shard can leave a partial
    final line, and the ledger should still record what did screen.
    """
    rows = []
    for path in paths:
        try:
            with open(path) as fh:
                for raw in fh:
                    line = raw.strip()
                    if not line:
                        continue
                    try:
                        rows.append(json.loads(line))
                    except ValueError:
                        continue
        except OSError:
            continue
    return region_from_screen_rows(rows, move_to_family=move_to_family)


def regions_from_markers(paths):
    """Regions from ``regions.jsonl`` markers (one per drawn region).

    A marker is ``{"parent","family","children","status"}`` written by the
    runner per drawn region, so a region that enumerated **no** child is still
    recorded as screened (with zero children) and is not drawn again. This is
    what makes the ledger's coverage exact rather than "screened only where a
    child happened to exist".

    The family is read straight from the marker: this is the runner's own
    family label, already canonical, so it needs no move-name mapping.
    """
    regions = {}
    for path in paths:
        try:
            with open(path) as fh:
                for raw in fh:
                    line = raw.strip()
                    if not line:
                        continue
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    slug = row.get("parent")
                    family = row.get("family")
                    if not slug or not family:
                        continue
                    status = row.get("status")
                    # Only a finished region counts as screened. A parent killed
                    # mid-flight writes `partial` (or `unrun`), and its region
                    # must stay drawable rather than being recorded as
                    # "screened with 0 children" and skipped forever.
                    done = status in (None, "run", "complete")
                    key = region_key([slug, row.get("parent_sha") or "unknown"], family)
                    regions[key] = {
                        "key": key,
                        "parent": slug,
                        "identity": [slug, row.get("parent_sha") or "unknown"],
                        "family": family,
                        "cells": [],
                        "children": row.get("children", 0),
                        "seconds": row.get("seconds"),
                        "verdicts": {"screened": row.get("children", 0)},
                        "status": status,
                        "complete": done,
                    }
        except OSError:
            continue
    return regions


def record_regions(ledger, campaign, regions, date=None, seed=None, budget=None, note=None):
    """Record a mapping of region_key -> region as one night in the ledger."""
    date = date or _now()
    for key, region in regions.items():
        entry = ledger["regions"].get(key)
        if entry is None:
            entry = {
                "parent": region.get("parent"),
                "identity": region.get("identity"),
                "family": region["family"],
                "cells": region.get("cells") or [],
                "runs": [],
            }
            ledger["regions"][key] = entry
        else:
            for cell in region.get("cells") or []:
                if cell not in entry["cells"]:
                    entry["cells"].append(cell)
        entry["runs"].append(
            {
                "campaign": campaign,
                "date": date,
                "children": region.get("children"),
                "verdicts": region.get("verdicts") or {},
            }
        )
        entry["last_screened"] = date
        # `complete` decides whether the next draw re-offers this region: a
        # partial or timed-out region stays drawable. Absent means complete, so
        # older ledgers keep their meaning.
        entry["complete"] = bool(region.get("complete", True))
        if region.get("status") is not None:
            entry["status"] = region.get("status")
    ledger["nights"].append(
        {"campaign": campaign, "date": date, "drawn": len(regions), "seed": seed, "budget": budget or {}, "note": note}
    )
    return ledger


def record_night(ledger, campaign, drawn, date=None, budget=None, seed=None):
    """Record a night's draw as screened regions, and log the night.

    ``drawn`` is a list of ``{"key","parent","identity","family","children",
    "verdicts"}``. Only the bookkeeping is stored: no code, no claim.
    """
    regions = {}
    for item in drawn:
        regions[item["key"]] = {
            "parent": item.get("parent"),
            "identity": item.get("identity"),
            "family": item["family"],
            "cells": ([item["cell"]] if item.get("cell") else (item.get("cells") or [])),
            "children": item.get("children"),
            "verdicts": item.get("verdicts") or {},
        }
    return record_regions(ledger, campaign, regions, date=date, seed=seed, budget=budget)


# -- board parents -------------------------------------------------------------


def board_parents(
    board_dir, *, max_n=None, families=None, use_gap=False, cache_dir=None, limit=None, code_calculus=None
):
    """Return the rebuilt parents of a board ``codes/`` directory as ``(identity, meta)``.

    Uses code-calculus's own ``load_parents_cached`` (the same selection the
    runner uses), so a ledger key matches what a search actually consumes.
    ``identity`` is ``_parent_identity``; ``meta`` carries the axes, family and
    cell for the draw file.

    ``code_calculus`` is the path to a code-calculus checkout to import
    ``machine`` from (default: ``$CODE_CALCULUS`` or already importable).
    """
    root = code_calculus or os.environ.get("CODE_CALCULUS")
    if root and root not in sys.path:
        sys.path.insert(0, root)
    import machine.neighbourhood_source as ns  # noqa: E402
    import machine.parent_cache as pc  # noqa: E402

    kwargs = {"use_gap": use_gap}
    if max_n is not None:
        kwargs["max_n"] = max_n
    if families is not None:
        kwargs["families"] = families
    if limit is not None:
        kwargs["limit"] = limit
    parents, report = pc.load_parents_cached(board_dir, cache_dir=cache_dir, **kwargs)
    out = []
    for parent in parents:
        identity = ns._parent_identity(parent)
        cell = parent.get("cell")
        out.append(
            (
                identity,
                {
                    "slug": parent.get("slug"),
                    "axes": list(parent.get("point") or ()),
                    "family": parent.get("family"),
                    "cell": list(cell) if isinstance(cell, (list, tuple)) else cell,
                },
            )
        )
    return out, report


# -- command line --------------------------------------------------------------


def _cmd_draw(args):
    ledger = load_ledger(args.ledger)
    parents, report = board_parents(
        args.board,
        max_n=args.max_n,
        families=args.parent_families,
        use_gap=not args.no_gap,
        cache_dir=args.cache_dir,
        code_calculus=args.code_calculus,
    )
    families = [f.strip() for f in args.families.split(",") if f.strip()]
    size = None if args.all else args.size
    chosen, draw_report = draw(
        ledger, parents, families=families, size=size, seed=args.seed, easy_first=not args.no_easy_first
    )
    draw_report["board_parents"] = len(parents)
    draw_report["parent_report_ok"] = bool(report)
    doc = {
        "format": "qldpc/unscreened-draw",
        "version": 1,
        "date": _now(),
        "seed": args.seed,
        "families": families,
        "size": args.size,
        "report": draw_report,
        "draw": [
            {
                "key": key,
                "parent": meta.get("slug"),
                "identity": identity,
                "axes": meta.get("axes"),
                "parent_family": meta.get("family"),
                "cell": meta.get("cell"),
                "family": family,
            }
            for key, identity, family, meta in chosen
        ],
    }
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
        with open(args.out, "w") as fh:
            json.dump(doc, fh, indent=1, sort_keys=True)
            fh.write("\n")
        print("wrote %d regions to %s" % (len(chosen), args.out), file=sys.stderr)
    else:
        json.dump(doc, sys.stdout, indent=1, sort_keys=True)
        sys.stdout.write("\n")
    return 0


def _cmd_record(args):
    ledger = load_ledger(args.ledger)
    with open(args.input) as fh:
        doc = json.load(fh)
    drawn = []
    for item in doc.get("draw") or doc.get("regions") or []:
        drawn.append(
            {
                "key": item["key"],
                "parent": item.get("parent"),
                "identity": item.get("identity"),
                "family": item["family"],
                "cells": ([item["cell"]] if item.get("cell") else []),
                "children": item.get("children"),
                "verdicts": item.get("verdicts"),
            }
        )
    record_night(ledger, args.campaign, drawn, budget=None, seed=doc.get("seed"))
    save_ledger(ledger, args.ledger)
    print("recorded %d regions into %s" % (len(drawn), args.ledger), file=sys.stderr)
    return 0


def _cmd_record_screen(args):
    """Fold a run's own ``screen-*.jsonl`` output into the ledger.

    This is the runner hook: point it at the files a night's search wrote and
    the regions it actually screened are recorded, with no change to the
    runner. Accepts globs (quoted) or explicit paths. A ``regions.jsonl``
    marker file beside them (written by ``run_draw.py``) adds the regions that
    enumerated no child, so coverage is exact.
    """
    import glob as _glob

    ledger = load_ledger(args.ledger)
    paths = []
    marker_paths = []
    for pattern in args.input:
        matched = _glob.glob(pattern) or [pattern]
        for path in matched:
            # A regions.jsonl is a marker file, not a child-row file. Workers
            # tag their files (``w0-regions.jsonl``), so match on the suffix.
            (marker_paths if os.path.basename(path).endswith("regions.jsonl") else paths).append(path)
    if not paths and not marker_paths:
        print("no screen files matched", file=sys.stderr)
        return 2
    # A pattern that matched nothing is almost always a wrong path, and
    # swallowing it silently records zero regions while claiming success.
    # Say which pattern was empty and fail, so a night is never lost quietly.
    empty = [p for p in args.input if not _glob.glob(p)]
    if empty and not args.allow_empty:
        print("no files matched these patterns: %s" % ", ".join(empty), file=sys.stderr)
        return 2
    readable = [p for p in paths if os.path.exists(p)]
    if paths and not readable:
        print("matched %d path(s) but none is readable: %s" % (len(paths), ", ".join(paths[:3])), file=sys.stderr)
        return 2
    regions = regions_from_screen_files(paths)
    for key, marker in regions_from_markers(marker_paths).items():
        if key in regions:
            # The marker knows the true child count for the region; the
            # child-rows only know the ones that produced a row. Keep the
            # marker's count so a region is not double-counted.
            regions[key]["children"] = marker.get("children", 0)
            regions[key]["verdicts"]["screened"] = marker.get("children", 0)
            regions[key]["status"] = marker.get("status")
            regions[key]["identity"] = marker.get("identity")
        else:
            regions[key] = marker
    ledger = record_regions(ledger, args.campaign, regions, seed=args.seed, note=args.note)
    save_ledger(ledger, args.ledger)
    totals = {}
    for region in regions.values():
        for k, v in region["verdicts"].items():
            totals[k] = totals.get(k, 0) + v
    for k in ("screened", "pruned", "survivor", "inadmissible", "margin_gt0"):
        totals.setdefault(k, 0)
    print(
        "recorded %d regions from %d screen + %d marker file(s) into %s; "
        "totals=%s" % (len(regions), len(paths), len(marker_paths), args.ledger, dict(sorted(totals.items()))),
        file=sys.stderr,
    )
    return 0


def _cmd_status(args):
    ledger = load_ledger(args.ledger)
    regions = ledger["regions"]
    by_family = {}
    for region in regions.values():
        by_family[region.get("family")] = by_family.get(region.get("family"), 0) + 1
    out = {
        "ledger": args.ledger,
        "regions_screened": len(regions),
        "distinct_parents": len({(r.get("identity") or [None, None])[0] or r.get("parent") for r in regions.values()}),
        "by_family": dict(sorted(by_family.items())),
        "nights": len(ledger["nights"]),
        "last_night": ledger["nights"][-1] if ledger["nights"] else None,
    }
    json.dump(out, sys.stdout, indent=1, sort_keys=True)
    sys.stdout.write("\n")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("draw", help="draw an unscreened region sample")
    d.add_argument("--ledger", required=True)
    d.add_argument("--board", required=True, help="a codes/ directory")
    d.add_argument("--cache-dir", default=None, help="parent cache (default $CODE_CALCULUS_PARENT_CACHE)")
    d.add_argument("--code-calculus", default=None, help="path to a code-calculus checkout (default $CODE_CALCULUS)")
    d.add_argument("--families", default=",".join(DEFAULT_FAMILIES))
    d.add_argument("--parent-families", default=None, help="restrict the parent set to these construction families")
    d.add_argument(
        "--max-n",
        type=int,
        default=None,
        help="largest blocklength to consider (default: the board's "
        "own limit, verify MAX_N = 1000, i.e. the whole board; "
        "0 means no bound at all)",
    )
    d.add_argument("--no-gap", action="store_true")
    d.add_argument(
        "--no-easy-first", action="store_true", help="draw in uniform random order instead of cheapest-first"
    )
    d.add_argument("--size", type=int, default=200)
    d.add_argument("--all", action="store_true", help="draw the whole free pool instead of --size regions")
    d.add_argument("--seed", type=int, default=None)
    d.add_argument("--out", default=None)
    d.set_defaults(func=_cmd_draw)

    r = sub.add_parser("record", help="record a night's screened regions")
    r.add_argument("--ledger", required=True)
    r.add_argument("--campaign", required=True)
    r.add_argument("--input", required=True)
    r.set_defaults(func=_cmd_record)

    rs = sub.add_parser("record-from-screen", help="fold a run's screen-*.jsonl output into the ledger")
    rs.add_argument("--ledger", required=True)
    rs.add_argument("--campaign", required=True)
    rs.add_argument("--input", nargs="+", required=True, help="screen-*.jsonl paths or globs")
    rs.add_argument("--seed", type=int, default=None)
    rs.add_argument("--note", default=None)
    rs.add_argument(
        "--allow-empty", action="store_true", help="record nothing instead of failing when a pattern matches no file"
    )
    rs.set_defaults(func=_cmd_record_screen)

    s = sub.add_parser("status", help="summarise the ledger")
    s.add_argument("--ledger", required=True)
    s.set_defaults(func=_cmd_status)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
