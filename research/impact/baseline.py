#!/usr/bin/env python3
r"""Print the impact baseline of ``research/impact/README.md`` as Markdown (issue #12007).

Read-only and aggregate-only. It reads three things and writes to stdout:

* the closed pull requests of this repository, over ``gh api`` (one listing, no
  search calls: about one request per 100 pull requests);
* the paths ``codes/`` gained and lost along main's first-parent chain, from a
  repository with full history. A clone without file contents is enough::

      git clone --bare --filter=blob:none --single-branch --branch main \
          https://github.com/unitaryfoundation/qldpc-challenge <history>

* the board as committed: ``codes/`` and ``certs/`` of this checkout.

Usage::

    uv run --frozen python research/impact/baseline.py --history <history> \
        > research/impact/baseline-<date>.md

Account names are used in memory, to tell accounts apart, and never printed.

**External** is decided per account: not a bot, not named in
``.github/CODEOWNERS``, and no pull request on which GitHub reports the account
as OWNER, MEMBER or COLLABORATOR of the repository. GitHub reports that
relation as it is today, not as it was at the merge, and shows a private
organization membership only to a token that may see it, so a run without such a
token counts more accounts as external.

What happened to an entry is read from its file name, ``<n>-<k>-<d>[-suffix]``.
A commit that removes one name and adds another with the same n and k moved one
entry; the move lowers a distance when d fell. Every other added name is a new
entry and every other removed name a removed one.
"""

import argparse
import collections
import datetime
import glob
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
REPO = "unitaryfoundation/qldpc-challenge"
CORE = {"OWNER", "MEMBER", "COLLABORATOR"}
SLUG = re.compile(r"codes/(\d+)-(\d+)-(\d+)(?:-.+)?\.json$")
PULL_FIELDS = (
    ".[] | select(.merged_at) | {sha: .merge_commit_sha, merged: .merged_at, account: .user.login,"
    " type: .user.type, association: .author_association} | @json"
)


def run(*cmd):
    """Return the stdout of a command, or stop with its error."""
    done = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if done.returncode:
        sys.exit(f"{' '.join(cmd[:4])} ... failed: {done.stderr.strip()}")
    return done.stdout


def fetch_pulls():
    """Return one row per merged pull request of the repository."""
    url = f"repos/{REPO}/pulls?state=closed&sort=created&direction=asc&per_page=100"
    return [json.loads(line) for line in run("gh", "api", "--paginate", url, "--jq", PULL_FIELDS).splitlines()]


def code_owners(text):
    """Return the lower-case account names a CODEOWNERS file gives."""
    lines = (line.split("#")[0] for line in text.splitlines())
    return {name.lower() for line in lines for name in re.findall(r"\s@([\w-]+)", line)}


def split_accounts(pulls, owners):
    """Return the sets (external, core) of account names; bots and deleted accounts are in neither."""
    people = {p["account"] for p in pulls if p["account"] and p["type"] != "Bot"}
    core = {p["account"] for p in pulls if p["association"] in CORE or (p["account"] or "").lower() in owners}
    return people - core, people & core


def utc_date(seconds):
    """Return a Unix time as a UTC date."""
    return datetime.datetime.fromtimestamp(int(seconds), datetime.timezone.utc).date()


def read_history(repo, rev):
    """Return (chain, changes): the first-parent shas, and (sha, day, added, removed) per ``codes/`` change."""
    if run("git", "-C", repo, "rev-parse", "--is-shallow-repository").strip() == "true":
        sys.exit(f"{repo} is a shallow clone; --history needs the full history (see --help)")
    chain = set(run("git", "-C", repo, "rev-list", "--first-parent", rev).split())
    log = ("log", "--first-parent", "-m", "--reverse", "--no-renames", "--name-status", "--diff-filter=AD")
    changes = []
    for line in run("git", "-C", repo, *log, "--format=@%H %ct", rev, "--", "codes").splitlines():
        if line.startswith("@"):
            sha, seconds = line[1:].split()
            changes.append((sha, utc_date(seconds).isoformat(), [], []))
        elif line:
            status, path = line.split("\t", 1)
            changes[-1][2 if status == "A" else 3].append(path)
    return chain, changes


def classify(added, removed):
    """Return (new, lowered, renamed, gone) for the paths one commit added and removed."""
    left = {p: SLUG.match(p) for p in sorted(removed)}
    new = lowered = renamed = 0
    for path in sorted(added):
        m = SLUG.match(path)
        same = [p for p, q in left.items() if m and q and q.group(1, 2) == m.group(1, 2)]
        if not same:
            new += 1
            continue
        old = min(same, key=lambda p: abs(int(left[p].group(3)) - int(m.group(3))))
        if int(m.group(3)) < int(left.pop(old).group(3)):
            lowered += 1
        else:
            renamed += 1
    return new, lowered, renamed, len(left)


def cohorts(pulls, external):
    """Return {month: (active, new, returning)} external accounts, by UTC month of merge."""
    months = collections.defaultdict(set)
    for p in pulls:
        if p["account"] in external:
            months[p["merged"][:7]].add(p["account"])
    seen, out = set(), {}
    for month in sorted(months):
        active = months[month]
        out[month] = (len(active), len(active - seen), len(active & seen))
        seen |= active
    return out


def board_counts(root):
    """Return per board (CSS, stabilizer) the entries with d >= 2 and how many are certified exact.

    The site's own rule decides exactness: an exact certificate that agrees
    with the entry's current distance (``site_rules.cert_consistent``).
    """
    sys.path[:0] = [os.path.join(root, "site"), os.path.join(root, "verify")]
    from site_rules import cert_consistent

    entries, exact = collections.Counter(), collections.Counter()
    for path in glob.glob(os.path.join(root, "codes", "*.json")):
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        if doc["distance"]["d"] < 2:
            continue
        board = "CSS" if doc.get("code_type", "CSS") == "CSS" else "stabilizer"
        entries[board] += 1
        cert_path = os.path.join(root, "certs", os.path.basename(path))
        if os.path.exists(cert_path):
            with open(cert_path, encoding="utf-8") as f:
                cert = json.load(f)
            exact[board] += bool(cert.get("d_exact") and cert_consistent(cert, doc))
    return entries, exact


def percent(part, whole):
    """Return a share as text, or a dash when there is nothing to share."""
    return f"{100 * part / whole:.0f}%" if whole else "-"


def summarise(pulls, changes, external, core, since):
    """Return the period's figures: pull requests, contributors and entry events after ``since``."""
    who = {
        p["sha"]: "external" if p["account"] in external else "core" if p["account"] in core else "other" for p in pulls
    }
    recent = [p for p in pulls if p["merged"] >= since]
    per_account = collections.Counter(p["account"] for p in recent if p["account"] in external)
    months = collections.defaultdict(set)
    for p in recent:
        months[p["account"]].add(p["merged"][:7])
    events = {kind: collections.Counter() for kind in ("submissions", "new", "lowered", "renamed", "gone")}
    by_month = collections.defaultdict(collections.Counter)
    for sha, day, added, removed in changes:
        if day < since:
            continue
        side = who.get(sha, "other")
        new, lowered, renamed, gone = classify(added, removed)
        counts = {
            "submissions": int(new > 0 and sha in who),
            "new": new,
            "lowered": lowered,
            "renamed": renamed,
            "gone": gone,
        }
        for kind, count in counts.items():
            events[kind][side] += count
            by_month[day[:7]][kind] += count
    return {
        "merged": collections.Counter(who[p["sha"]] for p in recent),
        "active": len(per_account),
        "repeat": sum(len(months[a]) > 1 for a in per_account),
        "single": sum(n == 1 for n in per_account.values()),
        "top": [n for _, n in per_account.most_common(5)],
        "events": events,
        "by_month": by_month,
    }


def render(date, rev, since, first, figures, months, entries, exact):
    """Return the baseline as Markdown."""
    merged, events = figures["merged"], figures["events"]
    ext, everyone = merged["external"], sum(merged.values())
    top, active = figures["top"], figures["active"]
    repeat, single = figures["repeat"], figures["single"]

    def row(name, kind):
        c = events[kind]
        return f"| {name} | {sum(c.values()):,} | {c['external']:,} | {c['core']:,} | {c['other']:,} |"

    lines = [
        f"# Impact baseline, {date}",
        "",
        f"Printed by `research/impact/baseline.py` at commit `{rev}` of main. The metrics, and what",
        "*external* means, are defined in `research/impact/README.md`. Period: merges from",
        f"{max(since, first)} to {date} (UTC), "
        + ("the last 12 months." if first < since else "the project's whole history, which is shorter than 12 months."),
        "",
        "## Adoption",
        "",
        "*Not measured* means that nobody has collected the evidence. It does not mean zero.",
        "",
        "| Metric | Value |",
        "|---|---|",
        "| 1. Independent external research teams, last 12 months (north star) | not measured: no evidence register |",
        "| 2. Repeat adopters | not measured: same reason |",
        "| 3. Research outputs that use the project | not measured: no literature check was made |",
        "| 4. Downstream integrations | not measured: other repositories were not read |",
        "",
        "## Contributor community",
        "",
        "Contributing is not adoption: these are GitHub accounts, not research teams.",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| 5. External contributors with a merged pull request | {active:,} |",
        f"| Of these, active in two or more calendar months | {repeat:,} ({percent(repeat, active)}) |",
        f"| Of these, with exactly one merged pull request | {single:,} ({percent(single, active)}) |",
        f"| 7. External share of merged pull requests | {ext:,} of {everyone:,} ({percent(ext, everyone)}) |",
        f"| Share of the external ones from the most active account | {percent(sum(top[:1]), ext)} |",
        f"| Share of the external ones from the five most active accounts | {percent(sum(top), ext)} |",
        "",
        "| 6. Month | External contributors | New | Returning |",
        "|---|---:|---:|---:|",
        *(f"| {m} | {a} | {n} | {r} |" for m, (a, n, r) in months.items() if m >= since[:7]),
        "",
        f"The month of the first merge ({first[:7]}) and the month of this report ({date[:7]}) can be partial.",
        "",
        "## Technical output",
        "",
        "These figures say what the project produced, not who uses it.",
        "",
        "| Board at this commit (entries with d >= 2) | Entries | 9. Distance certified exact |",
        "|---|---:|---:|",
        *(f"| {b} | {entries[b]:,} | {exact[b]:,} ({percent(exact[b], entries[b])}) |" for b in ("CSS", "stabilizer")),
        "",
        "| Events in the period | Total | External | Core | Neither |",
        "|---|---:|---:|---:|---:|",
        row("8. Submissions merged (pull requests that add an entry)", "submissions"),
        row("Entries added", "new"),
        row("10. Distances lowered", "lowered"),
        row("Entries renamed, distance not lowered", "renamed"),
        row("Entries removed", "gone"),
        "",
        "*Neither* is a bot, a deleted account, or a commit no merged pull request accounts for.",
        "",
        "| Month | Submissions merged | Entries added | Distances lowered |",
        "|---|---:|---:|---:|",
        *(
            f"| {m} | {c['submissions']:,} | {c['new']:,} | {c['lowered']:,} |"
            for m, c in sorted(figures["by_month"].items())
        ),
        "",
        "## Awareness",
        "",
        "| Metric | Value |",
        "|---|---|",
        "| 11. Repository traffic | not recorded here: GitHub shows it only with push access, for 14 days |",
        "| 12. Site traffic | not measured here: the site's Plausible account was not read |",
    ]
    return "\n".join(lines)


def main():
    """Collect the three sources, check that they agree, and print the report."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--history", default=ROOT, help="repository with main's full history (default: this checkout)")
    ap.add_argument("--rev", help="commit of main to report on (default: where this checkout left origin/main)")
    args = ap.parse_args()

    rev = args.rev or run("git", "-C", ROOT, "merge-base", "HEAD", "origin/main").strip()
    rev = run("git", "-C", ROOT, "rev-parse", rev + "^{commit}").strip()
    if run("git", "-C", ROOT, "status", "--porcelain", "--", "codes", "certs") or run(
        "git", "-C", ROOT, "diff", "--name-only", rev, "HEAD", "--", "codes", "certs"
    ):
        sys.exit(f"codes/ or certs/ in this checkout differ from {rev[:12]}; check that commit out first")

    chain, changes = read_history(args.history, rev)
    net = sum(len(added) - len(removed) for *_, added, removed in changes)
    held = len(glob.glob(os.path.join(ROOT, "codes", "*.json")))
    if net != held:
        sys.exit(f"the history nets {net} entries and codes/ holds {held}; one of the two is incomplete")

    listed = fetch_pulls()
    pulls = [p for p in listed if p["sha"] in chain]
    print(f"{len(listed) - len(pulls)} merged pull requests are not on main at {rev[:12]}; left out", file=sys.stderr)
    if not pulls:
        sys.exit("no merged pull request is on this commit's first-parent chain")
    external, core = split_accounts(pulls, code_owners(run("git", "-C", ROOT, "show", f"{rev}:.github/CODEOWNERS")))

    end = utc_date(run("git", "-C", ROOT, "show", "-s", "--format=%ct", rev))
    since = (end - datetime.timedelta(days=365)).isoformat()
    first = min(p["merged"] for p in pulls)[:10]
    figures = summarise(pulls, changes, external, core, since)
    print(render(end.isoformat(), rev, since, first, figures, cohorts(pulls, external), *board_counts(ROOT)))


if __name__ == "__main__":
    main()
