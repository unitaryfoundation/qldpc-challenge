"""Refuse a new entry that no axis of the board gains from (issue #13536).

The gate labels novelty and never refuses on it (validate_candidate.py,
section 4): `passed` certifies a valid code. The packaging tools refuse a code
its track cell dominates, but a PR assembled by hand does not go through them,
and an exact (n, k, d, w) tie was refused nowhere. Inequivalent codes at one
point are unlimited, so an equivalence check cannot bound them.

This applies one rule to the entries a PR adds:

    an entry is held when some entry of its track cell is at least as good on
    all of n, k, d and w.

Equality on all four is the tie; anything else is dominance. The cell is the
gate's: the same code type, and a weight class and a locality class each no
looser than the candidate's. So a tighter locality class is not a tie, and a
new trade-off that beats no entry passes.

It is a verdict of its own, apart from `passed`, and reads the claimed d. The
distance search can only lower d, and a code held at its claimed d is held at
any lower one, so this can run before the search.

What is not a new entry, and so is never held:

* an entry edited in place (a layout, circuits, a certificate, a lower d) with
  the same stabilizer group;
* a distance correction that renames its file: an added entry with the
  stabilizer group of one the same PR deletes. The group decides it, not the
  PR's title or git's rename detection. An entry replaced by a DIFFERENT code
  still holds its point.

Two exceptions:

* a code that advances the circuit tier's frontier (n, k, d_circ, w), when
  every entry holding it ships circuits as well. An entry without circuits
  needs circuits, not a second code at its point;
* a PR carrying the label `non-frontier-record`, which only an account with
  triage rights can set: a maintainer's decision to record the code. It is
  read live, so re-running the job after labeling is enough.

A tie with an entry of a lower-numbered open PR holds this one too, because
each passes alone and both could merge, but only once the earlier PR's latest
`verify` job has passed. Otherwise it is a warning: a PR that is refuted or
broken would hold its point for as long as it stays open. Two tied PRs whose
jobs overlap can therefore both pass; the later one fails on its next run.
Dominance by an open PR never holds: one PR with an inflated d would then hold
every later PR of its cell.

CI passes --enforce. Without it every finding is a warning and the exit status is 0.

Usage:
  python verify/check_frontier.py --root PATH --base origin/main [--repo OWNER/NAME --pr-number N] [--enforce]
"""

import argparse
import concurrent.futures
import json
import os
import re
import subprocess
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)  # trusted verify/ only
import check_pr_duplicates as prs_api  # noqa: E402
import qldpc_verify as Q  # noqa: E402
from validate_candidate import _LOCAL_ORDER, _WEIGHT_ORDER  # noqa: E402

LABEL = "non-frontier-record"
_SLUG = re.compile(r"^codes/(\d+)-(\d+)-(\d+)(?:-[^/]*)?\.json$")


def axes(doc):
    """Return the (n, k, d) a document claims and its code type: what is free to read."""
    return doc["n"], doc["k"], doc["distance"]["d"], doc.get("code_type", "CSS")


def row_of(doc, slug):
    """Return a document as a frontier row.

    The weight and the two classes are qldpc_verify.comparison_report's,
    without the identity keys it also computes; test_check_frontier.py pins
    the two together.
    """
    n, k, d, code_type = axes(doc)
    supports = Q.generator_supports(doc)
    w = max((len(s) for s in supports), default=0)
    locality = "unrestricted"
    loc = doc.get("locality")
    if loc is not None:
        coords = loc["coordinates"]
        dims = {len(c) for c in coords}
        if len(coords) == n and len(dims) == 1:
            radius, mult, spacing = Q.layout_measures(coords, supports)
            locality = Q.locality_class_for(next(iter(dims)), loc.get("layers", 1), radius, max(mult.values()), spacing)
    sides = ((doc.get("circuit") or {}).get("d_circ") or {}).values()
    return {
        "slug": slug,
        "n": n,
        "k": k,
        "d": d,
        "w": w,
        "code_type": code_type,
        "weight_class": Q.weight_class_of(w),
        "locality_class": locality,
        "d_circ": min((s["value"] for s in sides), default=None),
    }


def describe(row):
    """Return a row as the gate's novelty block names an entry."""
    return f"[[{row['n']},{row['k']},{row['d']}]] w={row['w']} {row['slug']}.json"


def is_tie(a, b):
    """Report whether two rows sit at one (n, k, d, w) point."""
    return all(a[x] == b[x] for x in ("n", "k", "d", "w"))


def holds(entry, cand):
    """Report whether `entry` is in the candidate's cell and at least as good on n, k, d and w."""
    return (
        entry["code_type"] == cand["code_type"]
        and _WEIGHT_ORDER[entry["weight_class"]] <= _WEIGHT_ORDER[cand["weight_class"]]
        and _LOCAL_ORDER[entry["locality_class"]] <= _LOCAL_ORDER[cand["locality_class"]]
        and entry["n"] <= cand["n"]
        and entry["k"] >= cand["k"]
        and entry["d"] >= cand["d"]
        and entry["w"] <= cand["w"]
    )


def advances_circuit_frontier(cand, holders, board):
    """Report whether a held candidate is still a record of the circuit tier.

    The site ranks that tier on (n, k, d_circ, w) with no cells. Every holder
    must ship circuits, and no entry with circuits may be at least as good.
    """
    if cand["d_circ"] is None or any(h["d_circ"] is None for h in holders):
        return False
    return not any(
        b["d_circ"] is not None
        and b["code_type"] == cand["code_type"]
        and b["n"] <= cand["n"]
        and b["k"] >= cand["k"]
        and b["w"] <= cand["w"]
        and b["d_circ"] >= cand["d_circ"]
        for b in board
    )


def _git(root, *args):
    return prs_api._run(["git", *args], cwd=root)


def changes(root, base):
    """Return {path: status} (A, M or D) of the board entries the PR touches, renames split in two."""
    out = _git(root, "diff", "--name-status", "--no-renames", f"{base}...HEAD", "--", "codes")
    pairs = (line.split("\t", 1) for line in out.splitlines() if line.strip())
    return {path: status[0] for status, path in pairs if prs_api.is_entry(path)}


def split_new_and_revised(new, old):
    """Split the PR's documents into (candidates, revisions, replaced).

    `new` maps each added or modified path to its document, `old` each deleted
    or modified path to the base's. A new document is a revision when an old
    one has its stabilizer group: unchanged checks at the same path, or a
    shared fingerprint. `replaced` are the old paths no revision accounts for.
    """
    revisions, used, idents = set(), set(), {}

    def fingerprints(side, path, doc):
        if (side, path) not in idents:
            idents[side, path] = prs_api.identities(doc)[0]
        return idents[side, path]

    for path, doc in sorted(new.items()):
        prior = old.get(path)
        if prior is not None and all(prior.get(key) == doc.get(key) for key in ("n", "k", "checks", "code_type")):
            revisions.add(path)
            used.add(path)
    for path, doc in sorted(new.items()):
        if path in revisions:
            continue
        for old_path, prior in sorted(old.items()):
            if old_path in used or (prior["n"], prior["k"]) != (doc["n"], doc["k"]):
                continue
            if fingerprints("new", path, doc) & fingerprints("old", old_path, prior):
                revisions.add(path)
                used.add(old_path)
                break
    return sorted(set(new) - revisions), sorted(revisions), sorted(set(old) - used)


def board_rows(root, skip, cands):
    """Return the rows of root/codes that could hold or out-circuit one of `cands`, leaving out `skip`.

    An entry worse than every candidate on n or k can do neither, and most of
    the board is, so the weight and the layout are measured for the rest only.
    """
    rows = []
    codes = os.path.join(root, "codes")
    for name in sorted(os.listdir(codes)):
        if not name.endswith(".json") or f"codes/{name}" in skip:
            continue
        try:
            with open(os.path.join(codes, name), encoding="utf-8") as f:
                doc = json.load(f)
            n, k, _d, code_type = axes(doc)
            if any(n <= c["n"] and k >= c["k"] and code_type == c["code_type"] for c in cands):
                rows.append(row_of(doc, name[:-5]))
        except Exception as e:  # verify_all reports the entry's own defects
            print(f"note: codes/{name} is not comparable ({type(e).__name__}: {e})")
    return rows


def judge(cands, board):
    """Return [(candidate, holders, advances_circuits)] for every candidate something holds.

    The candidates are compared with each other as well: a dominated one is
    held, and of two at one point the first by name keeps it.
    """
    found = []
    for i, cand in enumerate(cands):
        siblings = [c for j, c in enumerate(cands) if j != i and not (is_tie(c, cand) and j > i)]
        holders = [b for b in board + siblings if holds(b, cand)]
        if holders:
            found.append((cand, holders, advances_circuit_frontier(cand, holders, board + siblings)))
    return found


def verify_passed(root, repo, number):
    """Report whether the latest `verify` job on the fetched head of PR `number` succeeded.

    A skipped job judged nothing, so the run before it is read. A job that is
    still running, or an answer that cannot be read, is not a pass.
    """
    try:
        sha = _git(root, "rev-parse", f"{prs_api._REF_PREFIX}{number}").strip()
        runs = f"repos/{repo}/actions/workflows/verify.yml/runs?head_sha={sha}&event=pull_request&per_page=20"
        ids = prs_api._run(["gh", "api", runs, "--jq", ".workflow_runs | sort_by(.created_at) | reverse | .[].id"])
        for run in ids.split():
            jobs = f"repos/{repo}/actions/runs/{run}/jobs?per_page=100"
            query = '.jobs[] | select(.name == "verify") | .conclusion // "pending"'
            conclusions = set(prs_api._run(["gh", "api", jobs, "--jq", query]).split()) - {"skipped"}
            if conclusions:
                return conclusions == {"success"}
    except (subprocess.CalledProcessError, OSError) as e:
        detail = str(getattr(e, "stderr", None) or e).strip()
        print(f"note: could not read the verify result of #{number} ({detail})")
    return False


def open_pr_ties(root, repo, pr_number, cands):
    """Return [(candidate, number, row, passed)] for ties with an entry of a lower-numbered open PR."""
    numbers = sorted(n for n in prs_api.open_prs(repo, pr_number) if n < pr_number)
    points = {(c["n"], c["k"], c["d"]) for c in cands}

    def paths_of(number):
        try:
            paths = prs_api.pr_entries(repo, number)
        except subprocess.CalledProcessError as e:
            print(f"note: could not list the files of #{number} ({e.stderr.strip()}); skipped")
            return []
        # a file named after another point is not at this one; a file named after none is read
        named = ((p, _SLUG.match(p)) for p in paths)
        return [p for p, m in named if m is None or tuple(map(int, m.groups())) in points]

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        files = {n: paths for n, paths in zip(numbers, pool.map(paths_of, numbers)) if paths}
    print(f"{len(numbers)} earlier open PR(s), {len(files)} with an entry that may share a point")
    ties = []
    if not files:
        return ties
    prs_api.fetch_heads(root, sorted(files))
    try:
        for number, paths in sorted(files.items()):
            for path in paths:
                try:
                    row = row_of(prs_api.pr_doc(root, number, path), os.path.basename(path)[:-5])
                except Exception as e:
                    print(f"note: #{number} {path} is not comparable ({type(e).__name__}: {e})")
                    continue
                tied = [
                    c
                    for c in cands
                    if is_tie(row, c) and holds(row, c) and not advances_circuit_frontier(c, [row], [row])
                ]
                if tied:
                    passed = verify_passed(root, repo, number)
                    ties += [(c, number, row, passed) for c in tied]
    finally:
        prs_api.drop_heads(root, sorted(files))
    return ties


def has_label(repo, pr_number):
    """Report whether the PR carries the maintainer's label now."""
    out = prs_api._run(["gh", "api", f"repos/{repo}/issues/{pr_number}/labels?per_page=100", "--jq", ".[].name"])
    return LABEL in out.splitlines()


def check(root, base, repo=None, pr_number=None):
    """Return the messages of the entries this PR may not add."""
    touched = changes(root, base)
    fork = _git(root, "merge-base", base, "HEAD").strip()
    new, old = {}, {}
    for path, status in touched.items():
        if status != "D":
            try:
                with open(os.path.join(root, path), encoding="utf-8") as f:
                    doc = json.load(f)
                row_of(doc, path)
                new[path] = doc
            except Exception as e:  # verify_all reports the entry's own defects
                print(f"note: {path} is not comparable ({type(e).__name__}: {e})")
        if status != "A":
            old[path] = json.loads(_git(root, "show", f"{fork}:{path}"))
    added, revised, replaced = split_new_and_revised(new, old)
    for path in revised:
        print(f"{path}: an edit or a correction of an existing entry, not a new one")
    if not added:
        print("no new board entry; nothing to compare")
        return []

    def rows(docs, paths):
        return [row_of(docs[p], os.path.basename(p)[:-5]) for p in paths]

    cands = rows(new, added)
    board = board_rows(root, set(touched), cands) + rows(new, revised) + rows(old, replaced)
    found, messages = judge(cands, board), []
    for cand, holders, advances in found:
        ties = [h for h in holders if is_tie(h, cand)]
        named = ", ".join(describe(h) for h in (ties or holders)[:3])
        more = len(ties or holders) - 3
        named += f" and {more} more" if more > 0 else ""
        if advances:
            print(f"{describe(cand)}: held by {named}, but it advances the circuit frontier")
            continue
        why = "its (n, k, d, w) point is already held by" if ties else "it is dominated by"
        messages.append(f"codes/{cand['slug']}.json does not advance its track cell: {why} {named}")
    if repo and pr_number:
        held = {cand["slug"] for cand, _, _ in found}
        free = [c for c in cands if c["slug"] not in held]
        try:
            for cand, number, row, passed in open_pr_ties(root, repo, pr_number, free) if free else ():
                shared = (
                    f"codes/{cand['slug']}.json shares its (n, k, d, w) point with {row['slug']}.json of the "
                    f"earlier open PR #{number}"
                )
                if passed:
                    messages.append(f"{shared}; re-run this check once #{number} is merged or closed")
                else:
                    print(f"::warning::{shared}, whose verify job has not passed; the first to merge takes the point")
        except (subprocess.CalledProcessError, OSError, ValueError) as e:
            detail = str(getattr(e, "stderr", None) or e).strip()
            print(f"::warning::could not compare with the open PRs ({detail}); that part is skipped")
        if messages and has_label(repo, pr_number):
            print(f"label {LABEL} is set: a maintainer records these as non-frontier entries")
            for m in messages:
                print(f"  {m}")
            return []
    if not messages:
        print(f"{len(cands)} new entr{'y' if len(cands) == 1 else 'ies'}: each holds a point of its own")
    return messages


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", default=os.path.dirname(_HERE), help="the submitted checkout (default: this repository)")
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--repo", default=None, help="OWNER/NAME; with --pr-number, also read the open PRs and the label")
    ap.add_argument("--pr-number", type=int, default=None)
    ap.add_argument("--enforce", action="store_true", help="fail on a finding instead of warning")
    args = ap.parse_args(argv)
    kind = "error" if args.enforce else "warning"
    try:
        messages = check(args.root, args.base, args.repo, args.pr_number)
    except (subprocess.CalledProcessError, OSError, ValueError) as e:
        detail = str(getattr(e, "stderr", None) or e).strip()
        messages = [f"the frontier check could not run: {detail}"]
    for m in messages:
        print(f"::{kind}::{m} (CONTRIBUTING.md, 'What makes a submission interesting')")
    return 1 if messages and args.enforce else 0


if __name__ == "__main__":
    sys.exit(main())
