#!/usr/bin/env python3
"""CI arithmetic over distributed sweep coverage records (issue: whole-board sweep).

Read-only. Two jobs, both Tier 0 (this file and the records it reads live under
``research/``; the gate is called, never changed):

1. **Coverage arithmetic.** For every record under a campaign's ``runs/``
   directory (``runs/*.json``, and nothing deeper: staged candidate documents
   belong beside ``runs/`` so they are not mistaken for records), recompute the
   region universe from the record's pinned ``board_commit`` (never from the
   record's own numbering), check each covered index decodes within it, that the
   declared count and digest match, and that no region is claimed by two runs.
   Then report the union's coverage of the board's whole unscreened frontier.
2. **Winner re-verification.** For every winner a record cites, load the staged
   candidate from this tree and run the trusted gate,
   ``verify/validate_candidate.py``, on it. A winner the gate does not pass is a
   failure of the record, not a warning: the claim "this run produced this
   candidate" is only evidence if the candidate still passes.

    python research/audits/sweep_coverage_check.py \
        --campaign research/campaigns/cc-unscreened-sampler
    python research/audits/sweep_coverage_check.py --campaign <dir> --check
    python research/audits/sweep_coverage_check.py --campaign <dir> --json out.json

``--check`` exits 1 when the arithmetic fails or a winner does not re-verify.
The universe is built by reading each parent's ``codes/<slug>.json`` *at the
pinned board_commit* via git, so the check is against the board the run
actually saw, not the board of the day the check runs.
"""

import argparse
import glob
import json
import os
import subprocess
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(_HERE))
for _p in ("kit", "verify"):
    _abs = os.path.join(ROOT, "research" if _p == "kit" else "", _p)
    if os.path.isdir(_abs) and _abs not in sys.path:
        sys.path.insert(0, _abs)

import sweep_coverage as sc  # noqa: E402


def _git_bytes(root, *args):
    try:
        out = subprocess.run(["git", *args], cwd=root, capture_output=True, check=False)
    except (OSError, ValueError):
        return None
    return out.stdout if out.returncode == 0 else None


def board_at(commit, slugs=None, *, root=ROOT):
    """Return the board entries at ``commit``, as ``{slug: doc}``.

    Read with ``git cat-file --batch``, the same primitive
    ``research/kit/campaign.py`` uses for a parent snapshot, so a record is
    checked against the board it pinned and not the board of today. The read is
    batched because the board is ~6,000 files: one ``git show`` per parent would
    be minutes of process spawn per check, one batch is seconds. Raises when the
    commit is not in this checkout; the caller reports that rather than trusting
    a smaller board.
    """
    if _git_bytes(root, "cat-file", "-e", "%s^{commit}" % commit) is None:
        raise RuntimeError(
            "board_commit %s is not in this checkout's history "
            "(fetch it, or the check cannot be run here)" % (commit[:12],)
        )
    if slugs is None:
        tree = _git_bytes(root, "ls-tree", "-r", "--name-only", commit, "codes/")
        slugs = []
        for line in (tree or b"").decode().splitlines():
            if line.startswith("codes/") and line.endswith(".json"):
                slugs.append(line[len("codes/") : -len(".json")])
    slugs = sorted(set(slugs))
    if not slugs:
        return {}
    specs = b"".join(("%s:codes/%s.json\n" % (commit, slug)).encode() for slug in slugs)
    try:
        proc = subprocess.run(["git", "cat-file", "--batch"], cwd=root, input=specs, capture_output=True, check=False)
    except (OSError, ValueError):
        proc = None
    parents = {}
    if proc is not None and proc.returncode == 0:
        parents = _parse_batch(proc.stdout, slugs)
    if not parents:  # batch unavailable: fall back to one show per parent
        for slug in slugs:
            data = _git_bytes(root, "show", "%s:codes/%s.json" % (commit, slug))
            if data is not None:
                parents[slug] = json.loads(data)
    return parents


def _parse_batch(out, slugs):
    r"""Parse ``git cat-file --batch`` output into ``{slug: doc}``.

    Each record is ``<sha> <type> <size>\\n<size bytes>\\n``; a missing object
    comes back as ``<name> missing``. Records are matched to ``slugs`` **by
    order**, which is how ``--batch`` answers its input; the caller asks for the
    slugs in the same order it passes here, so position is the only key git
    gives. A header that is not one of those two shapes means the stream is not
    what this parser assumes, and ``None`` is returned so the caller falls back
    to one ``git show`` per parent rather than silently accepting a truncated
    board.
    """
    parents = {}
    i = 0
    pos = 0
    n = len(out)
    while pos < n and i < len(slugs):
        eol = out.find(b"\n", pos)
        if eol < 0:
            return None
        header = out[pos:eol].decode("utf-8", "replace")
        pos = eol + 1
        if header.endswith(" missing"):
            i += 1
            continue
        parts = header.split()
        if len(parts) != 3:
            return None
        try:
            size = int(parts[2])
        except ValueError:
            return None
        if size < 0 or pos + size > n:
            return None
        blob = out[pos : pos + size]
        pos += size + 1  # the trailing newline git writes after the payload
        slug = slugs[i]
        i += 1
        try:
            parents[slug] = json.loads(blob)
        except ValueError:
            continue
    return parents


def free_frontier(parents, families=sc.DEFAULT_FAMILIES, slugs=None):
    """Return the full region space of a parent set x family list, for this board."""
    keys, _ = sc.universe(parents, families=families, slugs=slugs)
    return set(keys)


def _gate_candidate(path, validator):
    """Run the trusted gate on the staged candidate at ``path``; returns the verdict.

    Imports the gate read-only, the way ``research/kit/coordination.py`` does:
    the verifier is called, never changed. A candidate the gate will not load is
    a record failure, so the exception is returned as a verdict-shaped refusal
    rather than raised into the arithmetic.
    """
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError) as e:
        return {"passed": False, "error": "candidate unreadable: %s" % (e,)}
    try:
        return validator(doc, refute=False)
    except Exception as e:  # the gate's own refusal of a malformed document
        return {"passed": False, "error": "gate raised: %s" % (e,)}


def _trusted_validator():
    vdir = os.path.join(ROOT, "verify")
    if vdir not in sys.path:
        sys.path.insert(0, vdir)
    import validate_candidate

    return validate_candidate.validate_candidate


def check_campaign(campaign_dir, *, families=None, verify_winners=True, root=ROOT):
    """Check every record under ``<campaign_dir>/runs/``; return a report dict."""
    run_dir = os.path.join(campaign_dir, "runs")
    paths = sorted(glob.glob(os.path.join(run_dir, "*.json")))
    report = {
        "campaign": os.path.basename(os.path.normpath(campaign_dir)),
        "records": 0,
        "problems": [],
        "winners_checked": 0,
        "winners_failed": [],
        "coverage": {},
    }
    if not paths:
        report["problems"].append("no records found under %s" % (run_dir,))
        return report

    # Group by (board_commit, families): the universe is per-pinned-board and
    # per-family-list, and checking two different boards or family lists against
    # one universe would silently mis-index.
    board_cache = {}
    decoded = []
    for path in paths:
        rel = os.path.relpath(path, root)
        try:
            doc = sc.load_record(path)
        except (OSError, ValueError) as e:
            report["problems"].append("%s: not a coverage record: %s" % (rel, e))
            continue
        report["records"] += 1
        pins = doc.get("pins") or {}
        commit = pins.get("board_commit")
        if not commit:
            report["problems"].append("%s: no board_commit pinned" % (rel,))
            continue
        rec_families = pins.get("families") or families or list(sc.DEFAULT_FAMILIES)
        if families is not None and list(rec_families) != list(families):
            report["problems"].append(
                "%s: families %r do not match the checker's %r" % (rel, rec_families, list(families))
            )
            continue
        try:
            if commit not in board_cache:
                board_cache[commit] = board_at(commit, root=root)
            parents = board_cache[commit]
        except RuntimeError as e:
            report["problems"].append("%s: %s" % (rel, e))
            continue

        problems = sc.check_record(doc, parents=parents, board_commit=commit, families=rec_families)
        for p in problems:
            report["problems"].append("%s: %s" % (rel, p))
        if problems:
            continue
        parent_slugs = tuple(sc.pinned_parents(pins) or ())
        canon, _ = sc.universe(parents, families=rec_families, slugs=parent_slugs or None)
        covered = sc.decode_regions(doc.get("regions") or {}, canon)
        decoded.append((doc.get("run") or os.path.basename(path), covered, commit, tuple(rec_families), parent_slugs))

        if verify_winners and doc.get("winners"):
            validator = _trusted_validator() if verify_winners == "auto" else verify_winners
            for winner in doc["winners"]:
                report["winners_checked"] += 1
                cand = winner.get("candidate")
                if not cand:
                    report["winners_failed"].append({"record": rel, "reason": "winner with no candidate"})
                    continue
                cpath = cand if os.path.isabs(cand) else os.path.join(root, cand)
                if not os.path.exists(cpath):
                    report["winners_failed"].append(
                        {"record": rel, "candidate": cand, "reason": "candidate path does not resolve in this tree"}
                    )
                    continue
                verdict = _gate_candidate(cpath, validator)
                if not verdict.get("passed"):
                    report["winners_failed"].append(
                        {
                            "record": rel,
                            "candidate": cand,
                            "reason": verdict.get("error") or "gate did not return passed: true",
                        }
                    )

    # Cross-record arithmetic and coverage, grouped by (board_commit, families,
    # parent set): the universe is the parents x families of the pinned board,
    # so two records with different parent sets are different spaces and a union
    # across them would compare indices that do not mean the same thing.
    by_group = {}
    for run_id, covered, commit, rec_families, parent_slugs in decoded:
        by_group.setdefault((commit, rec_families, parent_slugs), []).append((run_id, covered))
    for _key, rows in sorted(by_group.items(), key=lambda kv: (kv[0][0] or "", kv[0][1])):
        report["problems"].extend(sc.check_union(rows))

    per_commit = {}
    for (commit, rec_families, parent_slugs), rows in by_group.items():
        try:
            parents = board_cache.get(commit) or board_at(commit, root=root)
        except RuntimeError:
            continue
        frontier = free_frontier(parents, families=rec_families, slugs=parent_slugs or None)
        union = set()
        for _run_id, covered in rows:
            union |= covered
        for key in sorted(union - frontier):
            report["problems"].append("region %s is outside the pinned parent set's frontier" % (key,))
        label = "%s|%s|%d parents" % (commit, "+".join(rec_families), len(parent_slugs))
        slot = per_commit.setdefault(
            label, {"runs": 0, "frontier": len(frontier), "union": 0, "fraction": 0.0, "_u": set()}
        )
        slot["runs"] += len(rows)
        slot["_u"] |= union
    for label, slot in per_commit.items():
        u = slot.pop("_u")
        slot["union"] = len(u)
        slot["fraction"] = (len(u) / slot["frontier"]) if slot["frontier"] else 0.0
    report["coverage"] = per_commit
    report["ok"] = not report["problems"] and not report["winners_failed"]
    return report


def _print_report(rep):
    print("campaign: %s" % (rep["campaign"],))
    print("records:  %d" % (rep["records"],))
    for group, cov in sorted((rep.get("coverage") or {}).items()):
        commit, _, fams = group.partition("|")
        print(
            "  board %s [%s]: %d runs cover %d/%d regions (%.2f%%)"
            % (commit[:12], fams, cov["runs"], cov["union"], cov["frontier"], 100.0 * cov["fraction"])
        )
    print("winners:  %d checked, %d failed" % (rep["winners_checked"], len(rep["winners_failed"])))
    for w in rep["winners_failed"]:
        print("  FAIL %s: %s: %s" % (w.get("candidate") or "?", w.get("record"), w.get("reason")))
    if rep["problems"]:
        print("problems: %d" % (len(rep["problems"]),))
        for p in rep["problems"][:50]:
            print("  %s" % (p,))
        if len(rep["problems"]) > 50:
            print("  ... and %d more" % (len(rep["problems"]) - 50,))
    print("RESULT: %s" % ("ok" if rep.get("ok") else "FAIL",))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--campaign", required=True, help="a research/campaigns/<id> directory")
    ap.add_argument("--families", default=None, help="comma-separated families; defaults to each record's own")
    ap.add_argument("--check", action="store_true", help="exit 1 unless the arithmetic holds and winners re-verify")
    ap.add_argument("--no-winners", action="store_true", help="skip winner re-verification (arithmetic only)")
    ap.add_argument("--json", dest="json_out", default=None, help="write the full report here")
    args = ap.parse_args(argv)

    families = [f for f in (args.families or "").split(",") if f] or None
    rep = check_campaign(args.campaign, families=families, verify_winners=False if args.no_winners else "auto")
    _print_report(rep)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump(rep, fh, indent=1, sort_keys=True)
            fh.write("\n")
    if args.check:
        return 0 if rep.get("ok") else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
