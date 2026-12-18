#!/usr/bin/env python3
"""Emit a committed sweep-coverage record from a run's own working output.

The sweep keeps its coverage in ``ledger.json`` and its survivors in
``sweep-state/``, both of which are gitignored working output and never the
audit trail. This turns one run's slice of them into a single
``research/campaigns/<id>/runs/<run-id>.json``: the pins that make the run
reproducible, the covered regions as index ranges, and the winners with the
path to the staged candidate each one is.

    # after a run, with the ledger and the aggregate survivors in hand
    python research/campaigns/cc-unscreened-sampler/emit_coverage.py \
        --campaign research/campaigns/cc-unscreened-sampler \
        --run-id run-20261218T030000-12345 \
        --board-commit <sha> --code-calculus-commit <sha> \
        --seed 20261218 --trials 200000 \
        --winners sweep-state/remeasure.jsonl \
        --out research/campaigns/cc-unscreened-sampler/runs/run-20261218T030000-12345.json

It reads the regions the run screened from the ledger, filtered to the run's own
campaign ids (``run_id`` and ``sweep-<run_id>-*``), so a later run's regions are
never folded into an earlier record. It writes the record and nothing else: it
never commits, and it never touches ``codes/`` or ``verify/``.
"""

import argparse
import json
import os
import subprocess
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))
for _p in (os.path.join(_ROOT, "research", "kit"), os.path.join(_ROOT, "research", "audits")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import sweep_coverage as sc  # noqa: E402
import sweep_coverage_check as scc  # noqa: E402


def regions_of_run(ledger, run_id):
    """Return the ``(family, slug)`` regions this run's campaign ids recorded.

    A run's slices fold under ``sweep-<run_id>-<n>`` (and, for a single-slice
    run, ``<run_id>``). Only completed regions are returned: a region a killed
    worker left partial is not coverage, and the next draw must still offer it.
    """
    prefixes = (run_id, "sweep-%s-" % run_id)
    out = set()
    for region in (ledger.get("regions") or {}).values():
        if not region.get("complete", True):
            continue
        family, slug = region.get("family"), region.get("parent")
        if not family or not slug:
            continue
        for entry in region.get("runs") or []:
            camp = entry.get("campaign") or ""
            if camp == run_id or camp.startswith(prefixes[1]):
                out.add("%s|%s" % (family, slug))
                break
    return out


def winners_from_remeasure(path, *, root):
    """Winner rows from a stage-2 ``remeasure.jsonl``.

    Every row whose status is ``survivor`` is a shape that survived the gate's
    own deep depth. Those are *hypotheses at gate depth*, not confirmed finds:
    ``candidate`` is absent until a candidate file exists, and the checker
    re-verifies any row that names one. A row with no staged candidate is
    carried as an observation (``verdict: not_run``) so the record says what was
    seen without claiming a code.
    """
    rows = []
    if not path or not os.path.exists(path):
        return rows
    seen = set()
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("status") != "survivor":
                continue
            key = (r.get("parent"), r.get("n"), r.get("k"), r.get("w"))
            if key in seen:
                continue
            seen.add(key)
            row = {"parent": r.get("parent"), "n": r.get("n"), "k": r.get("k"), "w": r.get("w"), "verdict": "not_run"}
            cand = r.get("candidate")
            if cand:
                row["candidate"] = cand if os.path.isabs(cand) else os.path.join(root, cand)
                row["verdict"] = r.get("verdict") or "passed"
            rows.append(row)
    return rows


def _rev(root, what):
    try:
        return subprocess.check_output(["git", "-C", root, "rev-parse", "HEAD"], text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        raise SystemExit("cannot resolve %s HEAD: not a git checkout" % (what,))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--campaign", required=True, help="research/campaigns/<id> directory")
    ap.add_argument("--run-id", required=True, help="the run id, e.g. run-20261218T030000-12345")
    ap.add_argument("--ledger", default=None, help="ledger.json (default: beside the campaign)")
    ap.add_argument("--board-commit", default=None, help="codes/ commit (default: HEAD of --repo)")
    ap.add_argument("--code-calculus-commit", default=None, help="code-calculus commit (default: its HEAD)")
    ap.add_argument(
        "--code-calculus", default=os.environ.get("CODE_CALCULUS"), help="code-calculus checkout, for its commit"
    )
    ap.add_argument("--repo", default=_ROOT, help="this repository's root")
    ap.add_argument("--families", default=",".join(sc.DEFAULT_FAMILIES))
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--trials", type=int, default=None)
    ap.add_argument("--max-weight", type=int, default=None)
    ap.add_argument("--max-n", type=int, default=None)
    ap.add_argument("--winners", default=None, help="a stage-2 remeasure.jsonl")
    ap.add_argument("--out", default=None, help="record path (default: <campaign>/runs/<run-id>.json)")
    args = ap.parse_args(argv)

    families = tuple(f for f in args.families.split(",") if f)
    ledger_path = args.ledger or os.path.join(args.campaign, "ledger.json")
    with open(ledger_path, encoding="utf-8") as fh:
        ledger = json.load(fh)

    covered = regions_of_run(ledger, args.run_id)
    slugs = sorted({k.split("|", 1)[1] for k in covered})
    board_commit = args.board_commit or _rev(args.repo, "the repository")
    parents = scc.board_at(board_commit, slugs=slugs, root=args.repo)
    missing = [s for s in slugs if s not in parents]
    if missing:
        raise SystemExit("regions name parents not on the board at %s: %s" % (board_commit[:12], missing[:5]))

    cc = args.code_calculus_commit
    if cc is None and args.code_calculus:
        cc = _rev(args.code_calculus, "code-calculus")
    if cc is None:
        raise SystemExit("no --code-calculus-commit and no --code-calculus checkout to read it from")

    doc = sc.build_record(
        args.run_id,
        parents=parents,
        board_commit=board_commit,
        code_calculus_commit=cc,
        families=families,
        covered=covered,
        winners=winners_from_remeasure(args.winners, root=args.repo),
        seed=args.seed,
        trials=args.trials,
        max_weight=args.max_weight,
        max_n=args.max_n,
    )
    out = args.out or os.path.join(args.campaign, "runs", "%s.json" % (args.run_id,))
    sc.save_record(doc, out)
    print(
        "wrote %s: %d regions over %d parents, %d winners"
        % (out, doc["covered_count"], doc["pins"]["parents_count"], len(doc["winners"]))
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
