#!/usr/bin/env python3
r"""Cross-check the 2025--2026 high-rate qLDPC timeline against this repository.

The timeline at
https://kasai.ict.eng.isct.ac.jp/qldpc-timeline-en.html is a third-party
survey maintained by Kenta Kasai.  It is a useful index of papers and a
checklist for distance milestones, but it is not a board source: the page can
be stale, it mixes literature rows with QEC Challenge records, and its
``Exact`` label is the source's claim rather than this repository's
certificate.

This script turns the page's embedded data tables (``const [D,H,T,R,Q]=...``)
into a repeatable crosswalk against:

* ``refs.bib`` (the bibliography the site renders);
* ``research/literature/arxiv-ledger.jsonl`` (the weekly arXiv watch);
* ``codes/*.json`` (the board, through the read-only ``board_index`` summary).

It reports leads, not verdicts: missing bibliography entries, missing arXiv
leads, timeline rows with no matching board entry, and rows still carrying an
open interval or only an upper bound.  It never edits the board or verifies a
distance.

    uv run --frozen python research/audits/timeline_crosswalk.py --html /tmp/timeline.html
    uv run --frozen python research/audits/timeline_crosswalk.py \\
        --json-out research/audits/timeline_crosswalk.json \\
        --markdown-out research/audits/timeline_crosswalk.md
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))

DEFAULT_URL = "https://kasai.ict.eng.isct.ac.jp/qldpc-timeline-en.html"
TIMELINE_MARKER = "const [D,H,T,R,Q]="
ARXIV_RE = re.compile(r"(?:arxiv\.org/abs/|arXiv:)([0-9]{4}\.[0-9]{4,5}|[a-z-]+(?:\.[a-z]{2})?/[0-9]{7})", re.I)


def load_page_text(url=DEFAULT_URL, html_path=None, timeout=60):
    """Return the page HTML, from a file when given or over HTTP otherwise."""
    if html_path:
        return Path(html_path).read_text(encoding="utf-8")
    req = urllib.request.Request(url, headers={"User-Agent": "qldpc-challenge-timeline-crosswalk/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read().decode("utf-8", "replace")


def extract_timeline_data(html):
    """Extract the page's embedded [D,H,T,R,Q] JSON payload.

    The page embeds its tables as one JSON array assigned to a JavaScript
    const.  Keeping the extractor here means a formatting change on the page
    fails loudly with a useful message instead of silently reporting zero rows.
    """
    start = html.find(TIMELINE_MARKER)
    if start < 0:
        raise ValueError("timeline data marker not found in page HTML")
    start += len(TIMELINE_MARKER)
    end = html.find("\n", start)
    if end < 0:
        end = len(html)
    raw = html[start:end].strip().rstrip(";").strip()
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as err:
        raise ValueError(f"timeline data is not valid JSON: {err}") from err
    if not isinstance(payload, list) or len(payload) != 5:
        raise ValueError("timeline payload must be the five arrays [D,H,T,R,Q]")
    d, h, t, r, q = payload
    return {"D": d, "H": h, "T": t, "R": r, "Q": q}


def parse_bound(value):
    """Parse a timeline distance cell into ``{kind, lo, hi}``.

    Values are exact integers, ``≤N``, ``≥N``, or an interval ``A–B``.  An
    unknown value is preserved in ``raw`` and gets kind ``unknown``.
    """
    raw = str(value).strip()
    text = raw.replace("−", "-").replace("–", "-").replace("—", "-")
    if re.fullmatch(r"\d+", text):
        n = int(text)
        return {"kind": "exact", "lo": n, "hi": n}
    m = re.fullmatch(r"(?:≤|<=)\s*(\d+)", text)
    if m:
        return {"kind": "upper", "lo": None, "hi": int(m.group(1))}
    m = re.fullmatch(r"(?:≥|>=)\s*(\d+)", text)
    if m:
        return {"kind": "lower", "lo": int(m.group(1)), "hi": None}
    m = re.fullmatch(r"(\d+)\s*-\s*(\d+)", text)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        return {"kind": "interval", "lo": lo, "hi": hi}
    return {"kind": "unknown", "lo": None, "hi": None, "raw": raw}


def distance_matches(d, bound):
    """Whether a board distance ``d`` lies in a parsed timeline bound."""
    kind = bound.get("kind")
    if kind == "exact":
        return d == bound["lo"]
    if kind == "upper":
        return d <= bound["hi"]
    if kind == "lower":
        return d >= bound["lo"]
    if kind == "interval":
        return bound["lo"] <= d <= bound["hi"]
    return False


def arxiv_ids_in_text(text):
    """Return the normalized arXiv identifiers mentioned in a string."""
    if not isinstance(text, str):
        return set()
    return {m.group(1).lower() for m in ARXIV_RE.finditer(text)}


def timeline_arxiv_ids(timeline):
    """Every arXiv id the timeline cites, from its paper map and row sources."""
    ids = {str(k).lower() for k in (timeline.get("R") or {})}
    for row in timeline.get("D") or []:
        for event in row.get("e") or []:
            if len(event) > 2:
                ids |= arxiv_ids_in_text(event[2])
        ids |= arxiv_ids_in_text(row.get("url", ""))
    return ids


def load_bib_eprints(path):
    """Return the eprint values in a BibTeX file (enough for this crosswalk)."""
    text = Path(path).read_text(encoding="utf-8")
    return {m.group(1).strip().lower() for m in re.finditer(r"\beprint\s*=\s*\{([^}]+)\}", text)}


def load_ledger_ids(path):
    """Return the ids in the arXiv watch ledger, skipping unreadable lines."""
    out = set()
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict) and row.get("id"):
                out.add(str(row["id"]).lower())
    return out


def board_references(codes_dir, slugs):
    """Return {slug: [reference strings]} for the requested board entries."""
    refs = {}
    for slug in sorted(slugs):
        path = os.path.join(codes_dir, f"{slug}.json")
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError):
            continue
        refs[slug] = list((doc.get("provenance") or {}).get("references") or [])
    return refs


def load_board(codes_dir=None, certs_dir=None):
    """Load the board summary rows without running the verifier."""
    codes_dir = os.path.abspath(codes_dir or os.path.join(ROOT, "codes"))
    certs_dir = os.path.abspath(certs_dir or os.path.join(ROOT, "certs"))
    kit = os.path.join(ROOT, "research", "kit")
    if kit not in sys.path:
        sys.path.insert(0, kit)
    import board_index  # noqa: PLC0415

    return board_index.load(codes_dir, certs_dir)


def _row_arxiv_ids(row):
    ids = set()
    for event in row.get("e") or []:
        if len(event) > 2:
            ids |= arxiv_ids_in_text(event[2])
    ids |= arxiv_ids_in_text(row.get("url", ""))
    return ids


def build_crosswalk(timeline, board_rows, bib_eprints, ledger_ids, references=None):
    """Return the crosswalk report as a JSON-serialisable dict."""
    board = list(board_rows or [])
    by_nk = {}
    by_nkw = {}
    for entry in board:
        by_nk.setdefault((entry.get("n"), entry.get("k")), []).append(entry)
        by_nkw.setdefault((entry.get("n"), entry.get("k"), entry.get("w")), []).append(entry)

    timeline_rows = []
    missing_board_nk = []
    different_weight = []
    missing_board_d = []
    matched = []
    open_targets = []
    later_confirmations = []

    for row in timeline.get("D") or []:
        n, k, w = row.get("n"), row.get("k"), row.get("w")
        events = row.get("e") or []
        first_value = events[0][1] if events else ""
        latest_value = events[-1][1] if events else ""
        initial = parse_bound(first_value)
        latest = parse_bound(latest_value)
        nkw = by_nkw.get((n, k, w), [])
        nk = by_nk.get((n, k), [])
        if not nk:
            status = "missing_board_nk"
            candidates = []
        elif not nkw:
            status = "different_weight"
            candidates = []
        elif not any(distance_matches(e["d"], latest) for e in nkw):
            status = "missing_board_d"
            candidates = nkw
        else:
            status = "matched"
            candidates = [e for e in nkw if distance_matches(e["d"], latest)]

        source_ids = sorted(_row_arxiv_ids(row))
        out = {
            "id": row.get("id"),
            "family": row.get("f"),
            "n": n,
            "k": k,
            "w": w,
            "state": row.get("state"),
            "first": first_value,
            "latest": latest_value,
            "when": row.get("when"),
            "source_arxiv_ids": source_ids,
            "status": status,
            "board_slugs": [e["slug"] for e in candidates],
            "board_d": sorted({e["d"] for e in candidates}),
            "board_tier": sorted({e.get("tier", "") for e in candidates}),
            "candidate_slugs": [e["slug"] for e in nk],
            "candidate_d": sorted({e["d"] for e in nk}),
        }
        if references is not None:
            cited = []
            for slug in out["board_slugs"]:
                refs = references.get(slug, [])
                if not refs:
                    cited.append({"slug": slug, "status": "no_reference"})
                    continue
                ref_ids = set().union(*(arxiv_ids_in_text(r) for r in refs)) if refs else set()
                if source_ids and ref_ids & set(source_ids):
                    cited.append({"slug": slug, "status": "matching_reference"})
                else:
                    cited.append({"slug": slug, "status": "reference_without_source", "references": refs[:5]})
            out["citation_check"] = cited
        timeline_rows.append(out)

        if status == "missing_board_nk":
            missing_board_nk.append(out)
        elif status == "different_weight":
            different_weight.append(out)
        elif status == "missing_board_d":
            missing_board_d.append(out)
        else:
            matched.append(out)
        if row.get("state") in ("Bounded", "Upper only"):
            open_targets.append(out)
        if row.get("state") == "Exact" and initial.get("kind") != "exact":
            later_confirmations.append(out)

    ids = timeline_arxiv_ids(timeline)
    state_counts = {}
    for row in timeline.get("D") or []:
        state = row.get("state") or "unknown"
        state_counts[state] = state_counts.get(state, 0) + 1
    citation_counts = {}
    for row in matched:
        for check in row.get("citation_check", []):
            status = check.get("status", "unknown")
            citation_counts[status] = citation_counts.get(status, 0) + 1
    report = {
        "schema_version": 1,
        "source": {"url": DEFAULT_URL, "author": "Kenta Kasai"},
        "caveat": (
            "Third-party survey crosswalk, not a board authority. "
            "Rows are leads to check against primary sources; distances are the source's claims."
        ),
        "evidence": {
            "timeline_state_counts": dict(sorted(state_counts.items())),
            "matched_citation_status": dict(sorted(citation_counts.items())),
        },
        "counts": {
            "timeline_rows": len(timeline.get("D") or []),
            "timeline_papers": len(ids),
            "timeline_challenge_rows": len(timeline.get("Q") or []),
            "board_entries": len(board),
            "missing_refs": len(ids - set(bib_eprints or ())),
            "missing_ledger": len(ids - set(ledger_ids or ())),
            "missing_board_nk": len(missing_board_nk),
            "different_weight": len(different_weight),
            "missing_board_d": len(missing_board_d),
            "matched": len(matched),
            "open_targets": len(open_targets),
            "later_confirmations": len(later_confirmations),
        },
        "missing_refs": sorted(ids - set(bib_eprints or ())),
        "missing_ledger": sorted(ids - set(ledger_ids or ())),
        "missing_board_nk": missing_board_nk,
        "different_weight": different_weight,
        "missing_board_d": missing_board_d,
        "matched": matched,
        "open_targets": open_targets,
        "later_confirmations": later_confirmations,
    }
    return report


def _md_row(item):
    return (
        f"| {item['n']},{item['k']} | {item['w']} | {item['family']} | "
        f"{item['first']} → {item['latest']} | {item['state']} | "
        f"{', '.join(item['source_arxiv_ids']) or '—'} |"
    )


def render_markdown(report, limit=40):
    """Render a compact Markdown summary of a crosswalk report."""
    c = report["counts"]
    lines = [
        "# High-rate qLDPC timeline crosswalk",
        "",
        "Source: [High-rate quantum LDPC codes, 2025–2026]"
        f"({report['source']['url']}) by {report['source']['author']}.",
        "",
        "> " + report["caveat"],
        "",
        "## Summary",
        "",
        "| Check | Count |",
        "|---|---:|",
        f"| Timeline rows | {c['timeline_rows']} |",
        f"| Distinct timeline papers | {c['timeline_papers']} |",
        f"| Board entries | {c['board_entries']} |",
        f"| Missing from `refs.bib` | {c['missing_refs']} |",
        f"| Missing from arXiv ledger | {c['missing_ledger']} |",
        f"| Timeline rows with no board `(n,k)` | {c['missing_board_nk']} |",
        f"| Rows with different board weight | {c['different_weight']} |",
        f"| Rows with matching `(n,k,w)` but no matching `d` | {c['missing_board_d']} |",
        f"| Rows matching a board entry | {c['matched']} |",
        f"| Open / upper-only rows | {c['open_targets']} |",
        f"| Exact rows initially stated as a bound | {c['later_confirmations']} |",
        "",
        "Timeline source states: "
        + ", ".join(f"{k} {v}" for k, v in report["evidence"]["timeline_state_counts"].items())
        + ".",
        "Matched board citation check: "
        + (", ".join(f"{k} {v}" for k, v in report["evidence"]["matched_citation_status"].items()) or "not run")
        + ".",
        "",
        "## Missing from `refs.bib`",
        "",
    ]
    if report["missing_refs"]:
        lines += [f"- arXiv:{x}" for x in report["missing_refs"]]
    else:
        lines.append("None.")
    lines += ["", "## Missing from the arXiv ledger", ""]
    if report["missing_ledger"]:
        lines += [f"- arXiv:{x}" for x in report["missing_ledger"]]
    else:
        lines.append("None.")
    lines += ["", "## Open / upper-only targets", ""]
    if report["open_targets"]:
        lines += [
            "| n,k | w | family | first → latest | state | sources |",
            "|---:|---:|---|---|---|---|",
        ]
        lines += [_md_row(item) for item in report["open_targets"][:limit]]
        if len(report["open_targets"]) > limit:
            lines.append(f"\n_Showing {limit} of {len(report['open_targets'])}. The JSON has the rest._")
    else:
        lines.append("None.")
    lines += [
        "",
        "## Notes",
        "",
        "- `missing_board_nk` means no board entry has the same `(n, k)`; it is a lead,",
        "  not a claim that the literature code is absent or new.",
        "- `different_weight` and `missing_board_d` need a matrix check before treating",
        "  them as mismatches; the timeline itself warns that equal `(n, k)` can mean",
        "  different matrices.",
        "- The citation check is per matching `(n, k, w)` candidate and does not assert",
        "  code identity; review it as a list, not as a verdict on the entry.",
        "- The JSON's `missing_board_nk` rows are the seed/outreach queue; check the",
        "  admissibility rules and reconstruct a matrix before treating one as a submission.",
        "- The timeline's `Exact` label is the source's claim. Only the board's",
        "  certificate/witness pipeline can establish a challenge distance.",
    ]
    return "\n".join(lines) + "\n"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--url", default=DEFAULT_URL)
    p.add_argument("--html", default=None, help="read a saved page instead of fetching --url")
    p.add_argument("--codes", default=None, help="codes directory (default: repository codes/)")
    p.add_argument("--certs", default=None, help="certs directory (default: repository certs/)")
    p.add_argument("--refs", default=os.path.join(ROOT, "refs.bib"))
    p.add_argument("--ledger", default=os.path.join(ROOT, "research", "literature", "arxiv-ledger.jsonl"))
    p.add_argument("--json-out", default=None)
    p.add_argument("--markdown-out", default=None)
    p.add_argument("--limit", type=int, default=40, help="rows per section in the Markdown summary")
    p.add_argument("--no-references", action="store_true", help="skip reading board provenance.references")
    args = p.parse_args(argv)

    timeline = extract_timeline_data(load_page_text(args.url, args.html))
    board = load_board(args.codes, args.certs)
    references = None
    if not args.no_references:
        slugs = set()
        by_nk = {}
        for e in board:
            by_nk.setdefault((e.get("n"), e.get("k")), []).append(e)
        for row in timeline.get("D") or []:
            for e in by_nk.get((row.get("n"), row.get("k")), []):
                if e.get("w") == row.get("w"):
                    slugs.add(e["slug"])
        references = board_references(args.codes or os.path.join(ROOT, "codes"), slugs)

    report = build_crosswalk(
        timeline,
        board,
        load_bib_eprints(args.refs),
        load_ledger_ids(args.ledger),
        references=references,
    )
    report["generated"] = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    md = render_markdown(report, limit=args.limit)
    if args.markdown_out:
        Path(args.markdown_out).write_text(md, encoding="utf-8")
    if not args.json_out and not args.markdown_out:
        sys.stdout.write(md)
    else:
        print(
            f"timeline={report['counts']['timeline_rows']} board={report['counts']['board_entries']} "
            f"missing_refs={report['counts']['missing_refs']} missing_ledger={report['counts']['missing_ledger']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
