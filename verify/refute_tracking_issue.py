"""Tracking issue for the refutations the weekly sweep finds.

The weekly sweep (refute-weekly.yml, verify/refute_board.py) can find a logical
lighter than an entry's claimed distance. On 2026-12-14 it found one of weight
58 for 514-34-59, and the only sign was a red run that had failed in another job
too. This keeps one issue with every such entry: its slug, the weight, the side
and the witness. It is opened at the first refutation and assigned to the code
owners, edited in place, given a comment when an entry is added or a lighter
logical is found, and closed when no entry is left.

What the sweep cannot do (a shard that died, a table that was not published)
is not a refutation and is not listed; the run fails for it.

A clean sweep does not clear an entry, because each sweep draws a new seed and
may miss the same logical. The rows are read back from the open issue, and a
row goes only when the entry on main has a distance no larger than the weight
found, or is gone. A distance revision renames the entry, so for one that is
gone the witness is tried on the entries with the same n and k, and the row
moves to each one it still contradicts. Each witness is checked again here, on
the entry's own matrices, so the side comes from that check and neither a
report nor the issue is taken at its word. Only an issue opened by the
workflow's own account is read, and only values of the expected form are used
from it.

When the run had no other problem than its refutations, the body says so in a
hidden line naming the run, so that a report of failed runs need not repeat it.

Usage:
  python verify/refute_tracking_issue.py REPORT_GLOB... --repo OWNER/NAME
      --run-id ID [--expect K] [--other-jobs-ok] [--dry-run]
"""

import argparse
import datetime
import glob
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import heuristic_distance as H
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TITLE = "Weekly refutation: board entries with a logical lighter than the claimed distance"
AUTHOR = "github-actions[bot]"
SLUG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
SIZE = re.compile(r"(?:[a-z][a-z0-9]*-)?(\d+)-(\d+)-")  # n and k, as in 7-1-3, 10-2-3-b and e3-614-2-101-p307
OWNER = re.compile(r"\s@([A-Za-z0-9-]+)(?=\s|$)")  # an account; a team (@org/name) cannot be assigned
STATE = re.compile(r"^```json\n(.*?)\n```$", re.M | re.S)
MAX_BODY = 60000  # GitHub refuses a body over 65,536 characters


# -- rows ---------------------------------------------------------------------


def _support(v):
    return isinstance(v, list) and all(type(q) is int and q >= 0 for q in v) and len(set(v)) == len(v)


def clean_row(row):
    """Return ``row`` with only its known fields, or None when one is missing or malformed."""
    if not isinstance(row, dict):
        return None
    slug, weight, run, found, wit = (row.get(k) for k in ("slug", "weight", "run", "found", "witness"))
    if not (isinstance(slug, str) and SLUG.fullmatch(slug) and type(weight) is int and weight > 0):
        return None
    if not (type(run) is int and isinstance(found, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", found)):
        return None
    if isinstance(wit, dict):
        if set(wit) != {"X", "Z"} or not all(_support(v) for v in wit.values()):
            return None
        if len(set(wit["X"]) | set(wit["Z"])) != weight:
            return None
    elif not _support(wit) or len(wit) != weight:
        return None
    return {"slug": slug, "weight": weight, "witness": wit, "run": run, "found": found}


def read_reports(patterns, run, today):
    """Return ``(rows, clean, count)`` from the shard reports ``patterns`` match.

    ``clean`` is False when a report is unreadable, incomplete or has an
    errored entry, or a refutation in it cannot be read.
    """
    rows, clean = [], True
    files = sorted({f for p in patterns for f in glob.glob(p)})
    for path in files:
        try:
            with open(path, encoding="utf-8") as f:
                rep = json.load(f)
            refuted = [(rel, weight, wit) for rel, weight, _claimed, wit in rep["refuted"]]
            clean = clean and bool(rep["complete"]) and not rep["errored"]
        except (OSError, ValueError, KeyError, TypeError) as e:
            print(f"unreadable report {path}: {type(e).__name__}: {e}")
            clean = False
            continue
        for rel, weight, wit in refuted:
            slug = os.path.splitext(os.path.basename(str(rel)))[0]
            row = clean_row({"slug": slug, "weight": weight, "witness": wit, "run": run, "found": today})
            if row is None:
                print(f"unreadable refutation in {path}: {rel}")
                clean = False
            else:
                rows.append(row)
    return rows, clean, len(files)


def read_body(body):
    """Return the rows of an issue body this script wrote; anything else in it is ignored."""
    rows = []
    for block in STATE.findall((body or "").replace("\r\n", "\n")):
        for line in block.splitlines():
            try:
                row = clean_row(json.loads(line))
            except ValueError:
                row = None
            if row:
                rows.append(row)
    return rows


def merge(old, new):
    """Return one row per entry, the lightest logical, the earliest find among equals."""
    best = {}
    for row in [*old, *new]:
        have = best.get(row["slug"])
        if have is None or row["weight"] < have["weight"]:
            best[row["slug"]] = row
    return [best[slug] for slug in sorted(best)]


def witness_side(doc, wit):
    """Return the side on which ``wit`` is a nontrivial logical of ``doc`` (X, Z or Pauli), or None."""
    n = int(doc["n"])
    supports = [wit] if isinstance(wit, list) else list(wit.values())
    if any(q >= n for s in supports for q in s):
        return None
    if doc.get("code_type") == "stabilizer":
        if isinstance(wit, list):
            return None
        v = np.zeros(2 * n, dtype=np.int8)
        v[wit["X"]] = 1
        v[[n + q for q in wit["Z"]]] = 1
        return "Pauli" if H.valid_pauli_logical(v, *H.stabilizer_matrices(doc)) else None
    if isinstance(wit, dict):
        return None
    v = np.zeros(n, dtype=np.int8)
    v[wit] = 1
    HX, HZ = H._matrix(doc["checks"]["X"], n), H._matrix(doc["checks"]["Z"], n)
    if H._valid_logical(v, HZ, HX):
        return "X"
    return "Z" if H._valid_logical(v, HX, HZ) else None


def read_entry(root, slug):
    with open(os.path.join(root, "codes", slug + ".json"), encoding="utf-8") as f:
        return json.load(f)


def renamed(row, root):
    """Return ``row`` once for each entry of the same n and k that its witness contradicts.

    For a row whose entry is gone: a revision that lowers the claim, but not to
    the weight found, leaves the code refuted under another slug.
    """
    size = SIZE.match(row["slug"])
    if not size:
        return []
    n, k = map(int, size.groups())
    out = []
    for path in sorted(glob.glob(os.path.join(glob.escape(str(root)), "codes", f"*{n}-{k}-*.json"))):
        slug = os.path.splitext(os.path.basename(path))[0]
        doc = read_entry(root, slug)
        claimed = int(doc["distance"]["d"])
        if (doc["n"], doc["k"]) != (n, k) or claimed <= row["weight"]:
            continue
        side = witness_side(doc, row["witness"])
        if side:
            out.append({**row, "slug": slug, "claimed": claimed, "side": side, "was": row["slug"]})
    return out


def settle(rows, root=ROOT):
    """Split ``rows`` into those the board still contradicts and the reasons the others are settled.

    An open row gains ``claimed`` and ``side``, and ``was``, the old slug, when
    it moved to a renamed entry. A witness that does not check out on the entry
    as it is now keeps its row, with side None, for a person to look at.
    """
    still, settled = [], []
    for row in rows:
        if not os.path.exists(os.path.join(root, "codes", row["slug"] + ".json")):
            moved = renamed(row, root)
            still += moved
            if not moved:
                reason = "the entry is gone, and no entry with the same n and k is contradicted by this logical"
                settled.append((row["slug"], reason))
            continue
        doc = read_entry(root, row["slug"])
        claimed = int(doc["distance"]["d"])
        if claimed <= row["weight"]:
            settled.append((row["slug"], f"the entry now claims distance {claimed}"))
            continue
        still.append({**row, "claimed": claimed, "side": witness_side(doc, row["witness"])})
    # a moved row can meet the entry's own; one stays: confirmed, then lightest, then earliest
    best = {}
    for row in sorted(still, key=lambda r: (r["side"] is None, r["weight"], r["found"])):
        best.setdefault(row["slug"], row)
    return [best[slug] for slug in sorted(best)], settled


# -- the issue ------------------------------------------------------------------


def run_link(repo, run):
    return f"[{run}](https://github.com/{repo}/actions/runs/{run})"


def render(rows, repo, accounts_for=None):
    """Return the issue body."""
    head = [
        "The weekly sweep (`refute-weekly`, `verify/refute_board.py`) found a logical operator lighter than "
        "the claimed distance of each entry below, so the claimed distance is too high. The fix is a distance "
        "revision (`SUBMIT.md`); the witness is at the end.",
        "",
        "A row stays until the entry on `main` claims no more than the weight found, and follows an entry that "
        "a revision renames. A later sweep that does "
        "not find the logical again changes nothing, because every sweep searches with a new seed. Each witness "
        "was checked again on the entry's matrices when this was written (`verify/refute_tracking_issue.py`).",
        "",
        "| entry | claimed distance | weight found | side | found | run |",
        "|---|---|---|---|---|---|",
    ]
    tail = []
    if accounts_for is not None:
        tail = ["", f"<!-- accounts-for-run: {accounts_for} -->"]
    table, state, left = [], [], MAX_BODY - len("\n".join(head + tail)) - 1000
    for row in rows:
        line = (
            f"| `{row['slug']}` | {row['claimed']} | {row['weight']} | {row['side'] or '**not confirmed**'} "
            f"| {row['found']} | {run_link(repo, row['run'])} |"
        )
        data = json.dumps(clean_row(row), sort_keys=True)
        left -= len(line) + len(data) + 2
        if left < 0:
            break
        table.append(line)
        state.append(data)
    notes = []
    if any(row["side"] is None for row in rows):
        notes += [
            "",
            "Not confirmed: the witness is not a logical of the entry's present matrices. The entry may have "
            "changed since the sweep read it. No sweep clears such a row by itself. To clear it, check the entry, "
            "then edit this issue and delete the entry's line from the `json` block below; the next run drops "
            "the row from the table, and closes the issue if it was the last. It comes back only if a sweep "
            "finds a logical again.",
        ]
    if len(table) < len(rows):
        notes += ["", f"{len(rows) - len(table)} more do not fit here; their witnesses are in the shard logs."]
    data = ["", "Witnesses, as qubit indices. The next sweep reads this block back.", "", "```json", *state, "```"]
    return "\n".join([*head, *table, *notes, *data, *tail]) + "\n"


def gh_api(method, path, fields=None):
    """Call the GitHub REST API with the job's token and return the parsed answer."""
    cmd = ["gh", "api", "--method", method, path]
    text = None
    if fields is not None:
        cmd += ["--input", "-"]
        text = json.dumps(fields)
    out = subprocess.run(cmd, input=text, capture_output=True, text=True, check=False)
    if out.returncode != 0:
        raise RuntimeError(f"gh api {method} {path}: {out.stderr.strip()[:500]}")
    return json.loads(out.stdout) if out.stdout.strip() else None


def find_issue(api, repo):
    """Return the open issue with this title that the workflow's own account opened, or None."""
    page = 1
    while True:
        got = api("GET", f"repos/{repo}/issues?state=open&creator=github-actions%5Bbot%5D&per_page=100&page={page}")
        for issue in got:
            if issue["title"] == TITLE and issue["user"]["login"] == AUTHOR and "pull_request" not in issue:
                return issue
        if len(got) < 100:
            return None
        page += 1


def assign_owners(api, repo, number, root):
    """Assign the issue to the accounts .github/CODEOWNERS names, one call each.

    The issue exists by now, and a failure here is only printed: an owner who
    cannot be assigned must not cost the others, or the refutation.
    """
    try:
        with open(os.path.join(root, ".github", "CODEOWNERS"), encoding="utf-8") as f:
            lines = [line.split("#")[0] for line in f]
    except (OSError, ValueError) as e:
        print(f"::warning::#{number} is assigned to nobody: {type(e).__name__} reading CODEOWNERS")
        return
    for login in sorted({name for line in lines for name in OWNER.findall(line)}):
        try:
            made = api("POST", f"repos/{repo}/issues/{number}/assignees", {"assignees": [login]})
            # GitHub ignores an account it cannot assign, without an error
            if login.lower() not in {a["login"].lower() for a in made["assignees"]}:
                raise RuntimeError("not assignable")
        except (RuntimeError, OSError, ValueError, KeyError, TypeError) as e:
            print(f"::warning::#{number} could not be assigned to {login}: {type(e).__name__}")


def update_issue(api, repo, new, run, only_refutations, root=ROOT):
    """Open, edit or close the issue; return a line saying what was done."""
    issue = find_issue(api, repo)
    old = read_body(issue["body"]) if issue else []
    rows, settled = settle(merge(old, new), root)
    before = {row["slug"]: row["weight"] for row in old}
    fresh = [r for r in rows if r["slug"] not in before or r["weight"] < before[r["slug"]]]
    if not rows:
        if not issue:
            return "no refuted entry and no open issue"
        number = issue["number"]
        why = "".join(f"\n- `{slug}`: {reason}" for slug, reason in settled)
        say = f"No listed entry is contradicted any more (run {run_link(repo, run)}); closing.{why}"
        api("POST", f"repos/{repo}/issues/{number}/comments", {"body": say})
        api("PATCH", f"repos/{repo}/issues/{number}", {"state": "closed"})
        return f"closed #{number}"
    body = render(rows, repo, run if only_refutations and new else None)
    if not issue:
        made = api("POST", f"repos/{repo}/issues", {"title": TITLE, "body": body})
        assign_owners(api, repo, made["number"], root)
        return f"opened #{made['number']} with {len(rows)} entries"
    number = issue["number"]
    api("PATCH", f"repos/{repo}/issues/{number}", {"body": body})
    if fresh:
        # an edit notifies nobody
        say = "".join(
            f"\n- `{r['slug']}`: weight {r['weight']} ({r['side'] or 'not confirmed'}), claimed {r['claimed']}"
            + (f", listed before as `{r['was']}`" if "was" in r else "")
            for r in fresh[:50]
        )
        api("POST", f"repos/{repo}/issues/{number}/comments", {"body": f"New in run {run_link(repo, run)}:{say}"})
    return f"updated #{number}: {len(rows)} entries, {len(fresh)} new"


def main(argv=None, api=gh_api, root=ROOT):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("reports", nargs="+", metavar="REPORT_GLOB")
    ap.add_argument("--repo", required=True)
    ap.add_argument("--run-id", type=int, required=True)
    ap.add_argument("--expect", type=int, help="the number of shard reports there must be")
    ap.add_argument("--other-jobs-ok", action="store_true", help="publication and audit succeeded in this run")
    ap.add_argument("--dry-run", action="store_true", help="read the issue, print each change and make none")
    a = ap.parse_args(argv)
    if a.dry_run:
        real = api

        def api(method, path, fields=None):
            if method == "GET":
                return real(method, path)
            print(f"DRY RUN {method} {path}\n{json.dumps(fields, indent=1)}")
            return {"number": 0, "assignees": [{"login": a} for a in (fields or {}).get("assignees", [])]}

    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    new, clean, count = read_reports(a.reports, a.run_id, today)
    if a.expect is not None and count != a.expect:
        print(f"{a.expect} shard reports expected, {count} found")
        clean = False
    print(f"{count} report(s), {len(new)} refutation(s)")
    print(update_issue(api, a.repo, new, a.run_id, clean and a.other_jobs_ok, root))
    return 0


if __name__ == "__main__":
    sys.exit(main())
