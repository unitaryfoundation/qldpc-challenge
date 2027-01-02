"""Write the literature watch's tracking-issue body from the ledger and a poll's JSON.

The weekly workflow (.github/workflows/arxiv-watch-weekly.yml) polls arXiv with
research/arxiv_watch.py, commits the ledger, and keeps one tracking issue
current with what the poll left for a reader: the screened-in papers nobody
has reviewed, the verdicts a new version made stale, and the relevant
papers whose mechanism nobody has tried here. That issue is the hand-off to
the ingestion agent (.agents/skills/literature-ingest/SKILL.md), which reads
it, records verdicts and attempts with the same script, and stages anything
that survives the gate for a human. Nothing here writes to codes/ or touches
verify/.

    python research/literature/watch_report.py --out body.md
    python research/literature/watch_report.py --poll poll.json --out body.md --github-output out.txt

`--github-output` appends `backlog=<n>` and `clean=true|false` in the
`$GITHUB_OUTPUT` form; `clean` is true when nothing awaits a reader, and the
workflow closes the tracking issue on it.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from urllib.parse import quote

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
sys.path.insert(0, os.path.dirname(_HERE))

import arxiv_watch as W  # noqa: E402

LIMIT = 40  # rows printed per section; the counts are always complete


def _verdict(row):
    """Return the standing verdict's status, or None for a row nobody has reviewed."""
    status = (row.get("review") or {}).get("status")
    return status if status in W.REVIEW_STATUSES else None


def stale_verdicts(rows):
    """Rows whose standing verdict was formed on an earlier version than the one seen."""
    out = []
    for r in rows:
        rev = r.get("review") or {}
        if _verdict(r) and int(rev.get("version") or 0) < int(r.get("version") or 1):
            out.append(r)
    return out


def awaiting_triage(rows):
    """Screened-in rows with no verdict: the triage backlog."""
    return [r for r in rows if r.get("tier") in ("strong", "candidate") and _verdict(r) is None]


def untried(rows):
    """Relevant rows naming a mechanism no tried record covers."""
    return [r for r in rows if _verdict(r) == "relevant" and W.untried_mechanisms(r)]


def _claims(row):
    claims = row.get("claimed_params") or []
    parts = []
    for c in claims[:3]:
        if isinstance(c, dict):
            n, k, d = c.get("n"), c.get("k"), c.get("d")
            parts.append(f"[[{n},{k}{',' + str(d) if d is not None else ''}]]")
        else:
            parts.append(str(c))
    return " ".join(parts)


_MD_PUNCT = re.compile(r"([\\`*_{}\[\]()<>#!|~:.])")
_MENTION = re.compile(r"@([A-Za-z0-9_-]+)")


def _paper_id(row):
    """Return the id as safe code-span text and URL segment.

    The id comes from the arXiv feed too, so it is stripped of backticks and
    percent-encoded outside the characters an arXiv id uses.
    """
    raw = " ".join(str(row.get("id") or "").split()).replace("`", "")
    return quote(raw, safe="._-/")


def _title_text(title):
    """Return an arXiv title safe to put in Markdown link text.

    The title is third-party text from the feed, and the tracking issue is
    edited with a write token and read by an ingestion agent. Escape the
    characters Markdown acts on (including `.` and `:`, so no address in the
    title can become an autolink), and put every @handle in a code span,
    where GitHub renders it as text rather than a mention.
    """
    escaped = _MD_PUNCT.sub(r"\\\1", " ".join(str(title or "").split()))
    return _MENTION.sub(r"`@\1`", escaped)


def _line(row, *, mechanisms=False):
    tier = row.get("tier", "")
    title = row.get("title") or ""
    paper_id = _paper_id(row)
    link = W.arxiv_link({**row, "id": paper_id})
    bits = [f"- `{paper_id}` v{row.get('version', 1)} ({tier}) [{_title_text(title)}]({link})"]
    claims = _claims(row)
    if claims:
        bits.append(f"claims {claims}")
    if mechanisms:
        bits.append("untried: " + "; ".join(W.untried_mechanisms(row)))
    return ", ".join(bits)


def body(ledger, poll=None, *, limit=LIMIT):
    """Return (markdown, backlog) for the ledger's rows and an optional poll record."""
    rows = W._newest_first(list(ledger.values()))
    triage = awaiting_triage(rows)
    stale = stale_verdicts(rows)
    todo = untried(rows)
    backlog = len(triage) + len(stale) + len(todo)
    out = ["Kept current by the weekly literature watch; edited in place by each run, closed when nothing is left."]
    if poll:
        new, upd = poll.get("new") or [], poll.get("updated") or []
        picked = sum(1 for r in new + upd if (r.get("triage") or {}).get("screened_in"))
        scan = poll.get("scan") or {}
        out.append("")
        out.append(
            f"Last poll: window {poll.get('window', '?')}; {len(new)} new, {len(upd)} updated, {picked} screened in."
        )
        if scan and not scan.get("complete", True):
            out.append(
                f"The window was truncated ({scan.get('stopped')}); the oldest entry scanned was updated "
                f"{scan.get('oldest_updated')}. Rerun with a larger page cap to cover the rest."
            )
    out += [
        "",
        f"Ledger: {len(rows)} papers; {len(triage)} awaiting triage, {len(stale)} verdicts made stale by a "
        f"new version, {len(todo)} relevant papers with a mechanism untried here.",
    ]
    out += ["", f"## Awaiting triage ({len(triage)})", ""]
    out += [_line(r) for r in triage[:limit]] or ["none"]
    if len(triage) > limit:
        out.append(f"- and {len(triage) - limit} more: `python research/arxiv_watch.py --list unreviewed --full`")
    out += ["", f"## Verdicts made stale by a new version ({len(stale)})", ""]
    out += [
        _line(r) + f", verdict `{(r.get('review') or {}).get('status')}` on v{(r.get('review') or {}).get('version')}"
        for r in stale[:limit]
    ] or ["none"]
    out += ["", f"## Relevant, mechanism untried here ({len(todo)})", ""]
    out += [_line(r, mechanisms=True) for r in todo[:limit]] or ["none"]
    out += [
        "",
        "## Working the backlog",
        "",
        "Triage: `python research/arxiv_watch.py --review <id> --status relevant|not-relevant|uncertain "
        "--reason '...' --mechanism '...'`.",
        "Record an attempt: `python research/arxiv_watch.py --tried <id> --mechanism '...' "
        "--where <research path or campaign> --outcome '...'`.",
        "The ingestion loop, with its guardrails, is `.agents/skills/literature-ingest/SKILL.md`; "
        "the process is `research/literature/README.md`.",
        "",
        W.DISCLAIMER + ".",
    ]
    return "\n".join(out) + "\n", backlog


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--ledger", default=W.LEDGER)
    ap.add_argument("--poll", help="the poll's --json output, for the 'last poll' line")
    ap.add_argument("--out", help="write the issue body here (default: stdout)")
    ap.add_argument("--github-output", help="append backlog=<n> and clean=true|false to this file")
    a = ap.parse_args(argv)
    ledger = W.load_ledger(a.ledger)
    poll = None
    if a.poll and os.path.exists(a.poll) and os.path.getsize(a.poll):
        with open(a.poll, encoding="utf-8") as f:
            poll = json.load(f)
    text, backlog = body(ledger, poll)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text)
    else:
        sys.stdout.write(text)
    summary = text.split("\n## ", 1)[0]
    print(summary if a.out else "", end="" if not a.out else "\n")
    if a.github_output:
        with open(a.github_output, "a", encoding="utf-8") as f:
            f.write(f"backlog={backlog}\nclean={'true' if backlog == 0 else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
